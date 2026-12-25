"""Satellites from CelesTrak orbital elements, propagated locally with SGP4.

CelesTrak's usage policy (https://celestrak.org/usage-policy.php, read
2026-12-09) asks for one download per data update, compressed, in CSV, and
says automated clients must stop on any answer other than HTTP 200 and tell a
human. overhead downloads each group at most once a day, keeps it in a local
cache, does not follow redirects, and after any non-200 answer stops
downloading until a person runs `overhead --resume-satellites`.
"""

from __future__ import annotations

import io
import json
import math
import os
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from sgp4 import omm
from sgp4.api import Satrec

from overhead.astro import is_sunlit, julian_date, sun_altitude_deg, sun_eci_km, teme_to_ecef
from overhead.geo import Observer, ecef_to_geodetic
from overhead.sources.base import Note, SourceError, clean, http_get

CELESTRAK_URL = "https://celestrak.org/NORAD/elements/gp.php?GROUP={group}&FORMAT=csv"
GROUPS = ("stations", "visual", "starlink")
CACHE_SECONDS = 24 * 3600
ISS_ID = 25544
ATTRIBUTION = "Satellite orbits: CelesTrak (celestrak.org)"
CREDIT = "Orbits: CelesTrak"


@dataclass
class Satellite:
    name: str
    norad_id: int
    group: str
    rec: Satrec


@dataclass
class SatPosition:
    az: float
    el: float
    range_km: float
    lat: float
    lon: float
    alt_km: float
    speed_kmh: float
    sunlit: bool


@dataclass
class Pass:
    rise: float
    peak: float
    set: float
    max_el: float
    az_rise: float
    az_peak: float
    az_set: float
    visible: bool  # sunlit satellite in a dark sky: you can see it with your eyes


def cache_dir() -> Path:
    override = os.environ.get("OVERHEAD_CACHE_DIR")
    if override:
        return Path(override)
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "overhead"
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "overhead" / "Cache"
    return Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "overhead"


def parse_omm_csv(text: str, group: str) -> list:
    """Parse CelesTrak OMM CSV into Satellite objects. Bad rows are skipped."""
    sats = []
    for fields in omm.parse_csv(io.StringIO(text)):
        try:
            rec = Satrec()
            omm.initialize(rec, fields)
            name = clean(fields["OBJECT_NAME"], 24)
            if name:
                sats.append(Satellite(name, int(fields["NORAD_CAT_ID"]), group, rec))
        except (KeyError, ValueError, TypeError, OverflowError):
            continue
    return sats


def _stop_file() -> Path:
    return cache_dir() / "celestrak-stopped.json"


def _read(path: Path) -> Optional[str]:
    """A cache file's text. Symbolic links are never followed: the cache holds plain files only."""
    try:
        if path.is_symlink() or not path.is_file():
            return None
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None


def _write(path: Path, text: str) -> None:
    """Write a cache file in one step, so a crash never leaves half a file. Raises OSError."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)  # replaces a symlink itself, never what it points at
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _can_save() -> bool:
    """True when the cache folder accepts files. Without it nothing may be downloaded."""
    try:
        folder = cache_dir()
        folder.mkdir(parents=True, exist_ok=True)
        if folder.is_symlink():
            return False
        fd, tmp = tempfile.mkstemp(dir=str(folder), prefix=".tmp-")
        os.close(fd)
        os.unlink(tmp)
        return True
    except OSError:
        return False


def stopped() -> Optional[dict]:
    """Details of the CelesTrak answer that paused downloads, or None when downloads are allowed."""
    path = _stop_file()
    text = _read(path)
    if text is None:
        # something is there that is not a readable plain file: stay stopped, to be safe
        return {"status": None, "time": 0, "detail": ""} if (path.exists() or path.is_symlink()) else None
    try:
        data = json.loads(text)
        return data if isinstance(data, dict) else {"status": None, "time": 0, "detail": ""}
    except ValueError:
        return {"status": None, "time": 0, "detail": ""}


def resume_downloads() -> bool:
    """Clear the pause. Only a person should ask for this, after checking what went wrong."""
    path = _stop_file()
    if path.exists() or path.is_symlink():
        path.unlink()
        return True
    return False


def _saved(age: Optional[float]) -> str:
    if age is None:
        return "There are no saved orbits yet, so satellites are not shown."
    days = age / 86400.0
    return f"Showing saved orbits from {days:.0f} day{'' if round(days) == 1 else 's'} ago."


def _saved_brief(age: Optional[float]) -> str:
    return "none saved" if age is None else f"showing saved ones, {age / 86400.0:.0f} d old"


def load_group(group: str, now: Optional[float] = None, fetch=http_get) -> tuple[list, str]:
    """Satellites for a CelesTrak group, from the day-long cache when it is fresh.

    Returns (satellites, note). `note` is empty, or a plain-English remark for
    the person at the keyboard.

    CelesTrak asks automated clients to stop on any answer other than HTTP 200
    and to tell a human. So the first such answer pauses every download until
    someone runs `overhead --resume-satellites`. Having no internet connection
    is different: nothing reached CelesTrak, so the next run simply tries again.
    """
    now = time.time() if now is None else now
    path = cache_dir() / f"{group}.csv"
    text = _read(path)
    age = None
    if text is not None:
        age = now - path.stat().st_mtime
        if age < 0:  # dated in the future (a clock was wrong once): treat as old, so it gets replaced
            age = float(CACHE_SECONDS)
    if text is not None and age < CACHE_SECONDS:
        return parse_omm_csv(text, group), ""
    saved = parse_omm_csv(text, group) if text is not None else []
    pause = stopped()
    if pause:
        return saved, _pause_note(pause, age)
    if not _can_save():
        # one download per update is the rule, and that needs somewhere to keep the download
        return saved, Note(
            f"Satellite orbits were not downloaded, because nothing can be saved in {cache_dir()}. "
            f"Make that folder writable, or set OVERHEAD_CACHE_DIR to one that is. {_saved(age)}",
            "No satellite download: cache folder not writable. Set OVERHEAD_CACHE_DIR",
            action=True,
        )
    try:
        body, _ = fetch(CELESTRAK_URL.format(group=group), timeout=30.0, follow_redirects=False)
    except SourceError as err:
        if err.offline:
            return saved, Note(
                f"{err.message.split('. Check')[0]}, so satellite orbits could not be updated. {_saved(age)}",
                f"Satellite orbits not updated (no connection): {_saved_brief(age)}",
            )
        pause = {"status": err.status, "group": group, "time": now, "message": err.message, "detail": clean(err.detail, 240)}
        try:
            _write(_stop_file(), json.dumps(pause))
        except OSError:
            pass
        return saved, _pause_note(pause, age)
    fresh = body.decode("utf-8", "replace")
    sats = parse_omm_csv(fresh, group) if fresh.lstrip().startswith("OBJECT_NAME") else []
    if not sats:
        return saved, Note(
            f"CelesTrak sent no usable orbit data for its {group} list. {_saved(age)}",
            f"CelesTrak sent no usable orbits: {_saved_brief(age)}",
        )
    try:
        _write(path, fresh)
    except OSError:
        pass
    return sats, ""


def _pause_note(pause: dict, age: Optional[float]) -> str:
    status = f"HTTP {pause.get('status')}" if isinstance(pause.get("status"), int) else "with an error"
    when = pause.get("time") if isinstance(pause.get("time"), (int, float)) else 0
    day = time.strftime("%b ", time.localtime(when)) + str(time.localtime(when).tm_mday) if when else "an earlier run"
    said = f' ("{clean(pause.get("detail"), 140)}")' if pause.get("detail") else ""
    return Note(
        f"CelesTrak answered {status}{said} on {day}, so satellite downloads are paused. {_saved(age)} "
        "Check celestrak.org, then run: overhead --resume-satellites",
        f"Satellites paused ({status.replace('with an error', 'error')}). Run: overhead --resume-satellites",
        action=True,
    )


def propagate(sat: Satellite, unix_time: float) -> Optional[tuple]:
    """(position_km, velocity_km_s) in SGP4's TEME axes, or None if the orbit has decayed."""
    jd, fr = julian_date(unix_time)
    err, pos, vel = sat.rec.sgp4(jd, fr)
    if err != 0 or any(math.isnan(v) for v in pos):
        return None
    return pos, vel


def locate(sat: Satellite, observer: Observer, unix_time: float, sun: Optional[tuple] = None) -> Optional[SatPosition]:
    """Where a satellite is in the observer's sky at a moment in time."""
    state = propagate(sat, unix_time)
    if state is None:
        return None
    pos, vel = state
    ecef = teme_to_ecef(pos, unix_time)
    az, el, rng = observer.look(*ecef)
    lat, lon, alt = ecef_to_geodetic(*ecef)
    speed = math.sqrt(vel[0] ** 2 + vel[1] ** 2 + vel[2] ** 2) * 3600.0
    return SatPosition(az, el, rng, lat, lon, alt, speed, is_sunlit(pos, sun or sun_eci_km(unix_time)))


def elevation(sat: Satellite, observer: Observer, unix_time: float) -> float:
    state = propagate(sat, unix_time)
    if state is None:
        return -90.0
    return observer.look(*teme_to_ecef(state[0], unix_time))[1]


def above_horizon(sats: list, observer: Observer, unix_time: float, min_el: float = 0.0) -> list:
    """(satellite, azimuth, elevation) for each satellite above min_el. Built for big groups."""
    out = []
    jd, fr = julian_date(unix_time)
    ox, oy, oz = observer.ecef
    ux, uy, uz = observer.up
    from overhead.astro import gmst_rad

    g = gmst_rad(unix_time)
    c, s = math.cos(g), math.sin(g)
    for sat in sats:
        err, pos, _ = sat.rec.sgp4(jd, fr)
        if err != 0:
            continue
        x, y, z = c * pos[0] + s * pos[1], -s * pos[0] + c * pos[1], pos[2]
        dx, dy, dz = x - ox, y - oy, z - oz
        up = dx * ux + dy * uy + dz * uz
        if up <= 0 or up != up:
            continue
        az, el, _ = observer.look(x, y, z)
        if el >= min_el:
            out.append((sat, az, el))
    return out


def next_passes(
    sat: Satellite,
    observer: Observer,
    start: float,
    days: float = 10.0,
    min_peak_el: float = 10.0,
    limit: int = 200,
) -> list:
    """Upcoming passes that climb above min_peak_el, earliest first."""
    passes = []
    step = 60.0
    t, end = start, start + days * 86400.0
    prev = elevation(sat, observer, t)
    if prev > 0:  # already up: walk back to the start of this pass
        while prev > 0 and t > start - 1800:
            t -= step
            prev = elevation(sat, observer, t)
    while t < end and len(passes) < limit:
        t += step
        el = elevation(sat, observer, t)
        if prev <= 0 < el:
            rise = _crossing(sat, observer, t - step, t)
            peak_t, peak_el = rise, 0.0
            u = rise
            while True:
                u += 10.0
                e = elevation(sat, observer, u)
                if e > peak_el:
                    peak_t, peak_el = u, e
                if e <= 0 or u > rise + 3600:
                    break
            lo, hi = max(rise, peak_t - 10.0), peak_t + 10.0  # the scan is 10 s coarse: close in on the top
            for _ in range(14):
                m1, m2 = lo + (hi - lo) / 3, hi - (hi - lo) / 3
                if elevation(sat, observer, m1) < elevation(sat, observer, m2):
                    lo = m1
                else:
                    hi = m2
            peak_t = (lo + hi) / 2
            peak_el = elevation(sat, observer, peak_t)
            set_t = _crossing(sat, observer, u, u - 10.0)
            if peak_el >= min_peak_el:
                at_rise = locate(sat, observer, rise + 1)
                at_peak = locate(sat, observer, peak_t)
                at_set = locate(sat, observer, set_t - 1)
                if at_rise and at_peak and at_set:
                    dark = sun_altitude_deg(observer, peak_t) < -6.0
                    passes.append(
                        Pass(rise, peak_t, set_t, peak_el, at_rise.az, at_peak.az, at_set.az, visible=dark and at_peak.sunlit)
                    )
            t, el = u, min(e, 0.0)
        prev = el
    return passes


def _crossing(sat: Satellite, observer: Observer, below: float, above: float) -> float:
    """Time between `below` (elevation <= 0) and `above` (> 0) where the satellite meets the horizon."""
    for _ in range(12):
        mid = (below + above) / 2
        if elevation(sat, observer, mid) > 0:
            above = mid
        else:
            below = mid
    return (below + above) / 2


def next_iss_pass(iss: Satellite, observer: Observer, start: float) -> tuple[Optional[Pass], Optional[Pass]]:
    """(next pass you can see with your eyes, next pass of any kind). Either may be None."""
    passes = [p for p in next_passes(iss, observer, start) if p.set > start]
    visible = next((p for p in passes if p.visible), None)
    return visible, (passes[0] if passes else None)


def find_iss(sats: list) -> Optional[Satellite]:
    return next((s for s in sats if s.norad_id == ISS_ID), None)
