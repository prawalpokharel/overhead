"""The data side of the app: where we are, what time it is, and what is up there."""

from __future__ import annotations

import time
from typing import Optional

from overhead import geo
from overhead.places import Place
from overhead.satellites import CREDIT, find_iss, load_group, next_iss_pass, parse_omm_csv
from overhead.scene import MAX_COAST_SECONDS, STALE_SECONDS, Scene, above_horizon, build_scene
from overhead.sources import DemoSource, Pacer, PlaneSource, Snapshot, SourceError
from overhead.sources.base import Note


CLOCK_TOLERANCE = 60.0  # seconds of disagreement with the plane service before saying anything


class Session:
    def __init__(
        self,
        place: Place,
        source: PlaneSource,
        interval: Optional[float] = None,
        satellites: bool = True,
        elevation_m: float = 0.0,
        starlink: bool = False,
    ):
        self.want_starlink = starlink and satellites  # a 1.7 MB list: only fetched when asked for
        self.clock_offset = 0.0  # seconds to add to this computer's clock, learned from the plane service
        self.clock_note = ""
        self.stale_seconds: Optional[float] = STALE_SECONDS
        self.place = place
        self.observer = geo.Observer(place.lat, place.lon, elevation_m / 1000.0)
        self.iss_status = "loading" if satellites else "off"
        self.source = source
        self.pacer = Pacer(max(source.min_interval, interval or source.default_interval))
        self.want_satellites = satellites
        self.aircraft: list = []
        self.snapshot: Optional[Snapshot] = None
        self.fetched_radius_km = 0.0
        self.last_fetch_wall = 0.0
        self.plane_note = "waiting for the first plane update…" if source.live else ""
        self.plane_failed = False
        self.sat_note = ""
        self.named_sats: list = []
        self.starlinks: list = []
        self.starlink_dots: list = []
        self.starlink_count: Optional[int] = None
        self.passes = (None, None)
        self.coast_seconds = MAX_COAST_SECONDS
        self._t0 = time.monotonic()
        self.clock_start: Optional[float] = None  # set in demo mode
        self.speed = 1.0
        self.loop_seconds = 0.0

    # -- time ---------------------------------------------------------------
    def now(self) -> float:
        if self.clock_start is None:
            return time.time() + self.clock_offset
        elapsed = (time.monotonic() - self._t0) * self.speed
        if self.loop_seconds:
            elapsed %= self.loop_seconds
        return self.clock_start + elapsed

    def freeze_at_peak(self) -> None:
        """Demo snapshots: stop the clock in the middle of the recorded satellite pass."""
        if self.clock_start is not None:
            self.clock_start += self.loop_seconds * 0.5
            self.speed = 0.0
            self.update_starlink()

    # -- planes -------------------------------------------------------------
    def poll_planes(self, radius_km: float, retrying: bool = True) -> float:
        """Fetch planes once. Returns how many seconds to wait before the next fetch. Never raises."""
        radius = min(self.source.max_radius_km, radius_km)
        self.last_fetch_wall = time.monotonic()
        try:
            snap = self.source.fetch(self.observer.lat, self.observer.lon, radius)
            if not isinstance(snap, Snapshot) or not isinstance(snap.aircraft, list):
                raise SourceError(f"{self.source.title} sent data in a shape this version of overhead doesn't understand.")
        except SourceError as err:
            failure = err
        except Exception as err:  # a source must never be able to stop the updates
            failure = SourceError(f"Reading plane data from {self.source.title} went wrong ({type(err).__name__}).")
        else:
            self.snapshot, self.aircraft, self.fetched_radius_km = snap, snap.aircraft, radius
            self.plane_note, self.plane_failed = "", False
            self._check_clock(snap)
            return self.pacer.after_success(snap)
        delay = self.pacer.after_failure(failure)
        self.plane_failed = True
        self.plane_note = f"{failure.message} Next try in {_duration(delay)}." if retrying else failure.message
        return delay

    def _check_clock(self, snap: Snapshot) -> None:
        """Notice when this computer's clock disagrees with the plane service, and work around it."""
        if not self.source.live or not snap.time or snap.time < 1_000_000_000:
            return
        skew = time.time() - snap.time  # positive: this computer is ahead
        if abs(skew) < CLOCK_TOLERANCE:
            self.clock_offset, self.clock_note = 0.0, ""
            return
        self.clock_offset = -skew
        size = f"{abs(skew) / 60:.0f} min" if abs(skew) < 5400 else f"{abs(skew) / 3600:.0f} hours"
        way = "fast" if skew > 0 else "slow"
        self.clock_note = Note(
            f"Your computer's clock is about {size} {way}. "
            f"Using {self.source.title}'s time, but please fix the clock: wrong time hides planes and misplaces satellites.",
            f"Your clock is about {size} {way}: please fix it",
            action=True,
        )

    # -- satellites ---------------------------------------------------------
    def load_satellites(self) -> None:
        if not self.want_satellites:
            return
        notes = []
        named, seen = [], set()
        for group in ("stations", "visual"):
            sats, note = load_group(group)
            if note:
                notes.append(note)
            for s in sats:
                if s.norad_id not in seen:
                    seen.add(s.norad_id)
                    named.append(s)
        self.named_sats = named
        self.update_passes()
        if self.want_starlink:
            self.starlinks, note = load_group("starlink")
            if note:
                notes.append(note)
        notes.sort(key=lambda n: not getattr(n, "action", False))  # what the person must act on comes first
        self.sat_note = notes[0] if notes else ""
        self.update_starlink()

    def update_passes(self) -> None:
        iss = find_iss(self.named_sats)
        if iss is None:
            self.iss_status = "no_data"
            return
        self.passes = next_iss_pass(iss, self.observer, self.now())
        self.iss_status = "ok" if self.passes[1] is not None else "never"

    def update_starlink(self) -> None:
        if self.starlinks:
            dots = [(az, el) for _, az, el in above_horizon(self.starlinks, self.observer, self.now())]
            self.starlink_dots, self.starlink_count = dots, len(dots)

    # -- everything together --------------------------------------------------
    def scene(self, range_km: float) -> Scene:
        now = self.now()
        scene = build_scene(
            self.aircraft, self.named_sats, [], self.observer, now, range_km,
            coast_seconds=self.coast_seconds, stale_seconds=self.stale_seconds,
        )
        scene.starlink_dots, scene.starlink_count = self.starlink_dots, self.starlink_count
        scene.iss_visible_pass, scene.iss_any_pass = self.passes
        scene.iss_status = self.iss_status
        return scene

    def notes(self) -> str:
        """One line about data freshness and anything the person should know."""
        parts = []
        if self.clock_note:
            parts.append(self.clock_note)
        if self.plane_note:
            parts.append(self.plane_note)
        elif self.snapshot is not None and self.source.live:
            age = max(0, self.now() - self.snapshot.time)
            text = f"planes updated {age:.0f}s ago"
            if self.snapshot.requests_left is not None:
                text += f", {self.snapshot.requests_left} free requests left today"
            parts.append(text)
        if self.sat_note:
            parts.append(self.sat_note)
        return " · ".join(parts)

    def brief_notes(self) -> list:
        """The same notes in short form for the live screen, most important first.

        Anything the person has to act on leads, so it is never the part that gets cut off.
        """
        urgent, rest = [], []
        for note in (self.sat_note, self.clock_note):
            if note:
                (urgent if getattr(note, "action", False) else rest).append(getattr(note, "brief", note))
        if self.plane_note:
            rest.insert(0, self.plane_note)
        elif self.snapshot is not None and self.source.live:
            text = f"planes updated {max(0, self.now() - self.snapshot.time):.0f}s ago"
            if self.snapshot.requests_left is not None:
                text += f", {self.snapshot.requests_left} requests left today"
            rest.append(text)
        return urgent + rest

    def credits(self) -> str:
        """Who the data belongs to. Always shown, whatever else is going on."""
        parts = [self.source.credit]
        if self.want_satellites:
            parts.append(CREDIT)
        return " · ".join(parts)

    def status(self) -> str:
        return " · ".join(p for p in (self.notes(), self.credits()) if p)


def _duration(seconds: float) -> str:
    return f"{seconds:.0f}s" if seconds < 90 else f"{seconds / 60:.0f} min"


def demo_session() -> Session:
    """A session that replays the bundled recording. Uses no network at all."""
    source = DemoSource()
    rec = source.recording
    place = Place(rec["place"]["name"], rec["place"]["lat"], rec["place"]["lon"])
    session = Session(place, source)
    session.iss_status = "ok"
    session.want_starlink = True  # the recording carries its own Starlink elements
    session.stale_seconds = None  # recorded positions are replayed, so they are never "stale"
    session.clock_start = rec["clock_start"]
    session.speed = rec.get("speed", 1.0)
    session.loop_seconds = rec.get("loop_seconds", 0.0)
    session.coast_seconds = session.loop_seconds or MAX_COAST_SECONDS
    # the recording's planes are replayed against the recorded satellite pass
    shift = rec["clock_start"] - rec["planes"]["now"] / 1000.0
    snap = source.fetch(place.lat, place.lon, 0)
    for ac in snap.aircraft:
        ac.pos_time += shift
    session.aircraft, session.snapshot = snap.aircraft, snap
    session.named_sats = parse_omm_csv(rec["satellites_csv"], "stations")
    for s in session.named_sats:
        s.group = rec["groups"].get(str(s.norad_id), "visual")
    session.starlinks = parse_omm_csv(rec["starlink_csv"], "starlink")
    session.update_passes()
    session.update_starlink()
    return session
