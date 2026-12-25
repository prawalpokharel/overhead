"""Hostile input, failures that must not kill the app, and manners."""

import gzip
import http.client
import io
import json
import math
import os
import signal
import ssl
import subprocess
import sys
import time
import unicodedata
import urllib.error
from pathlib import Path

import pytest

from overhead import cli, geo, satellites
from overhead.engine import Session
from overhead.places import Place
from overhead.render import ViewState, render_detail, render_list, render_snapshot
from overhead.satellites import load_group, parse_omm_csv
from overhead.scene import Scene, plane_objects
from overhead.sources import Pacer, Snapshot, SourceError
from overhead.sources import base
from overhead.sources.adsblol import AdsbLol, parse_readsb
from overhead.sources.base import Aircraft, clean, finite
from overhead.sources.opensky import OpenSky, parse_states
from overhead.units import UNITS

ROOT = Path(__file__).resolve().parents[1]
SRC = str(ROOT / "src")
README = (ROOT / "README.md").read_text(encoding="utf-8")

ESC_TITLE = "\x1b]2;PWNED\x1b\\"
LEAVE_SCREEN = "\x1b[?1049lOUT"
NASTY = [ESC_TITLE, LEAVE_SCREEN, "A\x07B\x08C", "\x9b31mRED", "safe‮evil", "a​b⁦c⁩", "x\x00y\r\nz\tq", "\ud800", "\U000e0001tag"]


def _has_controls(text: str) -> bool:
    return any(unicodedata.category(ch)[0] == "C" for ch in text)


# -- nothing from the network can drive the terminal -----------------------------------
@pytest.mark.parametrize("raw", NASTY)
def test_clean_removes_every_control_character(raw):
    out = clean(raw, 40)
    assert not _has_controls(out) and "\x1b" not in out and len(out) <= 40


def test_clean_keeps_ordinary_text_and_caps_length():
    assert clean("  BAW 123  ") == "BAW 123"
    assert clean("München Köln ✈") == "München Köln ✈"
    assert clean("x" * 500, 10) == "x" * 10
    assert clean(None) == "" and clean(42) == "" and clean(["a"]) == ""


def hostile_payload():
    return {
        "now": 1_700_000_000_000,
        "ac": [
            {"hex": "abc123", "lat": 51.5, "lon": -0.1, "alt_baro": 30000, "gs": 400, "track": 90,
             "flight": ESC_TITLE + "BAW1", "r": LEAVE_SCREEN, "t": "\x1b[2JB738", "squawk": "\x1b[5m",
             "category": "\x9bA3", "emergency": "\x1b]0;x\x07"},
            {"hex": "abc124", "lat": 51.6, "lon": -0.2, "flight": "safe‮evil" + "Z" * 300, "r": "G-" + "A" * 400},
            {"hex": "\x1b[31mabc", "lat": 51.6, "lon": -0.2, "flight": "BADHEX"},
        ],
    }


def test_hostile_strings_are_scrubbed_at_the_parsing_boundary():
    first, second = parse_readsb(hostile_payload())  # the third has a malformed id and is dropped
    for plane in (first, second):
        for value in (plane.hex, plane.callsign, plane.registration, plane.type_code, plane.squawk, plane.category):
            assert not _has_controls(value)
    assert first.callsign == "]2;PWNED\\B" or "\x1b" not in first.callsign
    assert first.squawk == "" and len(second.callsign) <= 10 and len(second.registration) <= 12
    row = ["abc123", ESC_TITLE, "X", 5, 5, 2.0, 1.0, 1000.0, False, 100.0, 90.0, 0.0, None, 1100.0, "\x1b[5m", False, 0]
    (plane,) = parse_states({"time": 5, "states": [row]})
    assert not _has_controls(plane.callsign) and plane.squawk == ""


def test_hostile_strings_never_reach_the_screen(monkeypatch, capsys):
    monkeypatch.setattr("overhead.sources.adsblol.get_json", lambda url: (hostile_payload(), {}))
    monkeypatch.setattr("time.time", lambda: 1_700_000_005.0)
    assert cli.main(["51.5,-0.1", "--once", "--no-satellites", "--size", "120x34"]) == 0
    out = capsys.readouterr()
    assert "\x1b" not in out.out + out.err and "\x07" not in out.out and "\x9b" not in out.out and "‮" not in out.out
    session = Session(Place("x", 51.5, -0.1), AdsbLol(), satellites=False)
    session.poll_planes(100)
    state = ViewState(units=UNITS["aviation"], labels=2)
    scene = session.scene(state.range_km)
    assert len(scene.planes()) == 2
    drawn = "\n".join(line.plain for line in render_snapshot(scene, state, "x", 120, 34))
    for obj in scene.planes():
        drawn += "\n".join(line.plain for line in render_detail(obj, state) + render_list([obj], state, 44, 3))
    assert not any(unicodedata.category(ch)[0] == "C" and ch != "\n" for ch in drawn)


def test_server_error_text_and_satellite_names_are_scrubbed(monkeypatch, fixture_text):
    def refuse(self, req, data=None, timeout=0):
        raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, io.BytesIO(("<p>Blocked " + ESC_TITLE + LEAVE_SCREEN + "</p>").encode()))

    monkeypatch.setattr("urllib.request.OpenerDirector.open", refuse)
    sats, note = load_group("stations")
    assert sats == [] and "HTTP 403" in note and "Blocked" in note and not _has_controls(note)
    assert not _has_controls(json.dumps(satellites.stopped(), ensure_ascii=False))
    text = fixture_text("stations.csv").replace("ISS (ZARYA)", "ISS\x1b[2J (ZARYA)‮")
    names = [s.name for s in parse_omm_csv(text, "stations")]
    assert not any(_has_controls(n) for n in names) and "ISS[2J (ZARYA)" in names


# -- CelesTrak manners ------------------------------------------------------------------
def test_starlink_is_only_downloaded_when_asked_for(monkeypatch):
    asked = []
    monkeypatch.setattr("overhead.engine.load_group", lambda group: (asked.append(group) or ([], "")))
    Session(Place("x", 1, 2), AdsbLol()).load_satellites()
    assert asked == ["stations", "visual"]
    asked.clear()
    Session(Place("x", 1, 2), AdsbLol(), starlink=True).load_satellites()
    assert asked == ["stations", "visual", "starlink"]
    asked.clear()
    Session(Place("x", 1, 2), AdsbLol(), satellites=False, starlink=True).load_satellites()
    assert asked == []
    assert "--starlink" in README and "only when you pass `--starlink`" in README


def test_nothing_is_downloaded_when_the_cache_cannot_be_written(tmp_path, monkeypatch, fixture_text):
    blocker = tmp_path / "not-a-folder"
    blocker.write_text("a file where the cache folder should go")
    monkeypatch.setenv("OVERHEAD_CACHE_DIR", str(blocker / "cache"))
    calls = []

    def fetch(url, **kw):
        calls.append(url)
        return fixture_text("stations.csv").encode(), {}

    for _ in range(3):
        sats, note = load_group("stations", fetch=fetch)
        assert sats == [] and "not downloaded" in note and "OVERHEAD_CACHE_DIR" in note
    assert calls == []


@pytest.mark.skipif(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0), reason="needs Unix permissions and a non-root user")
def test_read_only_cache_folder_means_no_download(tmp_path, monkeypatch, fixture_text):
    folder = tmp_path / "ro"
    folder.mkdir()
    monkeypatch.setenv("OVERHEAD_CACHE_DIR", str(folder))
    folder.chmod(0o500)
    calls = []
    try:
        for _ in range(3):
            assert "not downloaded" in load_group("stations", fetch=lambda url, **kw: calls.append(url))[1]
    finally:
        folder.chmod(0o700)
    assert calls == []


def test_cache_does_not_follow_symlinks_and_writes_are_atomic(tmp_path, fixture_text):
    folder = satellites.cache_dir()
    folder.mkdir(parents=True)
    secret = tmp_path / "secret.txt"
    secret.write_text(fixture_text("stations.csv"))
    (folder / "stations.csv").symlink_to(secret)
    calls = []

    def fetch(url, **kw):
        calls.append(url)
        return fixture_text("stations.csv").replace("ISS (ZARYA)", "ISS (FRESH)").encode(), {}

    sats, note = load_group("stations", fetch=fetch)
    assert len(calls) == 1 and any(s.name == "ISS (FRESH)" for s in sats)  # the link was not trusted as a cache
    assert not (folder / "stations.csv").is_symlink()  # it was replaced, not written through
    assert "FRESH" not in secret.read_text()
    assert [p.name for p in folder.iterdir() if p.name.startswith(".tmp-")] == []


def test_a_stop_marker_that_is_a_symlink_or_garbage_still_stops(tmp_path, fixture_text):
    folder = satellites.cache_dir()
    folder.mkdir(parents=True)
    stop = folder / "celestrak-stopped.json"
    for make in (lambda: stop.write_text("{not json"), lambda: stop.symlink_to(tmp_path / "nowhere")):
        make()
        calls = []
        sats, note = load_group("stations", fetch=lambda url, **kw: calls.append(url))
        assert calls == [] and "paused" in note and "--resume-satellites" in note
        assert satellites.resume_downloads() is True


def test_cache_dated_in_the_future_is_refreshed(fixture_text):
    folder = satellites.cache_dir()
    folder.mkdir(parents=True)
    path = folder / "stations.csv"
    path.write_text(fixture_text("stations.csv"))
    future = time.time() + 400 * 86400
    os.utime(path, (future, future))
    calls = []

    def fetch(url, **kw):
        calls.append(url)
        return fixture_text("stations.csv").encode(), {}

    assert len(load_group("stations", fetch=fetch)[0]) == 18 and len(calls) == 1
    assert abs(path.stat().st_mtime - time.time()) < 60


# -- one bad record must not take the others down ------------------------------------------
BAD_NUMBERS = [float("inf"), float("-inf"), float("nan"), 1e999, 400.0, -400.0, True, "12", None, [1], {}]


@pytest.mark.parametrize("bad", BAD_NUMBERS)
def test_bad_positions_drop_only_that_record(bad):
    good = {"hex": "abc123", "lat": 51.5, "lon": -0.1, "alt_baro": 30000, "gs": 400, "track": 90}
    payload = {"now": 1_700_000_000_000, "ac": [dict(good, hex="bad001", lat=bad), dict(good, hex="bad002", lon=bad), good]}
    assert [p.hex for p in parse_readsb(payload)] == ["abc123"]
    row = ["abc123", "T", "X", 5, 5, -0.1, 51.5, 1000.0, False, 100.0, 90.0, 0.0, None, 1100.0, "1200", False, 0]
    states = [row[:5] + [bad] + row[6:], row[:6] + [bad] + row[7:], row]
    assert len(parse_states({"time": 5, "states": states})) == 1


@pytest.mark.parametrize("bad", [float("inf"), float("-inf"), float("nan"), 1e999, "fast", True, 1e12, -1e12])
def test_bad_speed_heading_and_altitude_become_unknown(bad):
    payload = {"now": 1_700_000_000_000, "ac": [{"hex": "abc123", "lat": 51.5, "lon": -0.1, "alt_baro": bad, "alt_geom": bad,
                                                 "gs": bad, "track": bad, "baro_rate": bad, "seen_pos": bad}]}
    (plane,) = parse_readsb(payload)
    assert plane.speed_kmh is None and plane.track is None and plane.alt_km is None and plane.vrate_ms is None
    assert math.isfinite(plane.pos_time)
    (obj,) = plane_objects([plane], geo.Observer(51.5, -0.2), plane.pos_time, 500)
    assert all(math.isfinite(v) for v in (obj.az, obj.el, obj.ground_km, obj.slant_km))


def test_json_with_infinity_literals_is_survived(monkeypatch):
    body = b'{"now": 1700000000000, "ac": [{"hex":"bad001","lat":1e999,"lon":2},{"hex":"bad002","lat":1,"lon":2,"track":Infinity,"gs":NaN},{"hex":"abc123","lat":1,"lon":2}]}'
    monkeypatch.setattr(base, "http_get", lambda url, **kw: (body, {}))
    snap = AdsbLol().fetch(1, 2, 50)
    assert [p.hex for p in snap.aircraft] == ["bad002", "abc123"] and snap.aircraft[0].track is None
    session = Session(Place("x", 1, 2), AdsbLol(), satellites=False)
    session.aircraft = snap.aircraft
    session.clock_start = 1_700_000_000.0
    assert len(session.scene(500).planes()) == 2


def test_scene_skips_a_record_the_maths_rejects():
    ok = Aircraft(hex="abc123", lat=51.5, lon=-0.1, pos_time=1000.0)
    broken = [
        Aircraft(hex="bad001", lat=float("inf"), lon=0.0, pos_time=1000.0),
        Aircraft(hex="bad002", lat=51.5, lon=-0.1, pos_time=990.0, speed_kmh=float("inf"), track=float("inf")),
        Aircraft(hex="bad003", lat=float("nan"), lon=float("nan"), pos_time=1000.0, alt_km=float("nan")),
        Aircraft(hex="bad004", lat=51.5, lon=-0.1, pos_time=float("nan")),
    ]
    objs = plane_objects(broken + [ok], geo.Observer(51.5, -0.2), 1000.0, 500.0)
    assert "plane:abc123" in [o.id for o in objs]
    assert all(math.isfinite(v) for o in objs for v in (o.az, o.el, o.ground_km, o.slant_km))


def test_a_crash_exits_non_zero(monkeypatch):
    from overhead.app import OverheadApp
    from overhead.engine import demo_session

    class Broken(OverheadApp):
        def _tick(self):
            raise RuntimeError("boom")

    app = Broken(demo_session(), ViewState(units=UNITS["aviation"]))
    app.run(headless=True)
    assert app.return_code not in (0, None)

    monkeypatch.setattr("overhead.app.OverheadApp", Broken)
    monkeypatch.setattr("sys.stdout.isatty", lambda: True, raising=False)
    monkeypatch.setattr("shutil.get_terminal_size", lambda *a: os.terminal_size((120, 36)))
    monkeypatch.setattr(Broken, "run", lambda self, **kw: OverheadApp.run(self, headless=True))
    assert cli.main(["--demo"]) != 0


# -- plane updates cannot die quietly ----------------------------------------------------------
class Flaky(AdsbLol):
    def __init__(self, failure):
        self.failure = failure

    def fetch(self, lat, lon, radius_km):
        if isinstance(self.failure, BaseException):
            raise self.failure
        return self.failure


@pytest.mark.parametrize(
    "failure",
    [http.client.IncompleteRead(b"half"), ValueError("bad"), RecursionError(), KeyError("x"), EOFError(), OSError("disk"),
     MemoryError(), gzip.BadGzipFile("x"), None, [], "text", Snapshot(aircraft=None, time=0)],
)
def test_poll_planes_survives_anything_a_source_does(failure):
    session = Session(Place("x", 1, 2), Flaky(failure), satellites=False)
    delays = [session.poll_planes(50) for _ in range(3)]
    assert all(math.isfinite(d) and d >= 30 for d in delays) and delays[1] > delays[0] * 1.2
    assert session.plane_failed and "Next try in" in session.plane_note and "adsb.lol" in session.plane_note
    session.source.failure = Snapshot(aircraft=[], time=time.time())
    assert session.poll_planes(50) == 30 and not session.plane_failed and session.plane_note == ""


class FakeResponse(io.BytesIO):
    def __init__(self, body, headers=None):
        super().__init__(body)
        self.headers = headers or {}


def _serve(monkeypatch, body, headers=None):
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout=0: FakeResponse(body, headers))


def test_broken_transfers_become_plain_messages(monkeypatch):
    def cut_off(req, timeout=0):
        raise http.client.IncompleteRead(b"half")

    monkeypatch.setattr("urllib.request.urlopen", cut_off)
    with pytest.raises(SourceError) as err:
        base.http_get("https://example.org/x")
    assert "cut off" in err.value.message and err.value.status is None

    whole = gzip.compress(b'{"now": 1, "ac": []}')
    _serve(monkeypatch, whole[:-6], {"Content-Encoding": "gzip"})
    with pytest.raises(SourceError) as err:
        base.http_get("https://example.org/x")
    assert "cut off" in err.value.message
    _serve(monkeypatch, b"this is not gzip at all", {"Content-Encoding": "gzip"})
    with pytest.raises(SourceError) as err:
        base.http_get("https://example.org/x")
    assert "could not be unpacked" in err.value.message
    _serve(monkeypatch, whole, {"Content-Encoding": "gzip"})
    assert base.get_json("https://example.org/x")[0] == {"now": 1, "ac": []}


def test_a_small_download_cannot_unpack_into_a_huge_one(monkeypatch):
    bomb = gzip.compress(b"\0" * (base.MAX_BODY_BYTES + 5_000_000))
    assert len(bomb) < 200_000
    _serve(monkeypatch, bomb, {"Content-Encoding": "gzip"})
    with pytest.raises(SourceError) as err:
        base.http_get("https://example.org/x")
    assert "far more data than expected" in err.value.message
    monkeypatch.setattr(base, "MAX_DOWNLOAD_BYTES", 1000)
    _serve(monkeypatch, b"x" * 5000)
    with pytest.raises(SourceError):
        base.http_get("https://example.org/x")


def test_deeply_nested_or_invalid_json_is_a_plain_message(monkeypatch):
    for body in (b"[" * 200_000 + b"]" * 200_000, b"{not json", b"", b"\xff\xfe"):
        _serve(monkeypatch, body)
        with pytest.raises(SourceError) as err:
            base.get_json("https://example.org/x")
        assert "isn't valid data" in err.value.message


@pytest.mark.parametrize("header", ["nan", "inf", "-inf", "-5", "soon", "", "1e999"])
def test_nonsense_retry_after_is_ignored(header, monkeypatch):
    def limited(req, timeout=0):
        raise urllib.error.HTTPError(req.full_url, 429, "Too Many", {"Retry-After": header}, io.BytesIO(b""))

    monkeypatch.setattr("urllib.request.urlopen", limited)
    with pytest.raises(SourceError) as err:
        base.http_get("https://example.org/x")
    assert err.value.retry_after == 900.0
    delay = Pacer(30).after_failure(err.value)
    assert math.isfinite(delay) and 30 <= delay <= 86400


@pytest.mark.parametrize("retry", [float("nan"), float("inf"), -1.0, 1e12])
def test_pacer_never_returns_a_wait_it_cannot_sleep(retry):
    delay = Pacer(30).after_failure(SourceError("x", retry_after=retry), jitter=False)
    assert math.isfinite(delay) and 30 <= delay <= 86400


def test_certificate_errors_get_their_own_message(monkeypatch):
    def bad_cert(req, timeout=0):
        raise urllib.error.URLError(ssl.SSLCertVerificationError("certificate has expired"))

    monkeypatch.setattr("urllib.request.urlopen", bad_cert)
    with pytest.raises(SourceError) as err:
        base.http_get("https://example.org/x")
    assert "security certificate" in err.value.message and "date is right" in err.value.message


# -- the terminal is put back however the app is stopped ----------------------------------------
@pytest.mark.skipif(sys.platform == "win32", reason="needs Unix signals and a pseudo-terminal")
@pytest.mark.parametrize("sig", ["SIGTERM", "SIGHUP", "SIGINT"])
def test_signals_restore_the_terminal(sig):
    import fcntl
    import pty
    import select
    import struct
    import termios

    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 100, 0, 0))
    env = dict(os.environ, PYTHONPATH=SRC, TERM="xterm-256color", COLUMNS="100", LINES="30")
    proc = subprocess.Popen([sys.executable, "-m", "overhead", "--demo"], stdin=slave, stdout=slave, stderr=slave, env=env, start_new_session=True)
    os.close(slave)
    seen = b""

    def read_until(marker, seconds):
        nonlocal seen
        end = time.time() + seconds
        while time.time() < end and marker not in seen:
            if select.select([master], [], [], 0.1)[0]:
                try:
                    chunk = os.read(master, 65536)
                except OSError:
                    return
                if not chunk:
                    return
                seen += chunk

    try:
        read_until(b"London", 30)
        assert b"\x1b[?1049h" in seen and b"London" in seen
        time.sleep(0.5)
        entered = len(seen)
        proc.send_signal(getattr(signal, sig))
        read_until(b"\x1b[?1049l", 20)
        code = proc.wait(timeout=20)
        after = seen[entered:]
        assert b"\x1b[?1049l" in after, "left the full-screen buffer"
        assert b"\x1b[?25h" in after, "cursor shown again"
        assert b"\x1b[?1000l" in after or b"\x1b[?1003l" in after, "mouse reporting switched off"
        assert code == 128 + getattr(signal, sig)
    finally:
        if proc.poll() is None:
            proc.kill()
        os.close(master)


# -- plain terminals --------------------------------------------------------------------------------
def test_snapshot_works_on_an_ascii_only_output():
    env = dict(os.environ, PYTHONPATH=SRC, PYTHONIOENCODING="ascii", OVERHEAD_CACHE_DIR=os.environ["OVERHEAD_CACHE_DIR"])
    done = subprocess.run([sys.executable, "-m", "overhead", "--demo", "--once", "--size", "100x30"], env=env, capture_output=True, timeout=120)
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    text = done.stdout.decode("ascii")  # would raise if anything else slipped through
    assert "London" in text and "ISS" in text and "@" in text and "adsb.lol" in text and "N" in text.splitlines()[2]
    assert cli.asciify("↑↗→↘↓↙←↖ ◉◈✦⌂ 39° ⠿⠀ © é") == "^/>\\v/<\\ @#*H 39deg .  (c) ?"


# -- a wrong clock is noticed ---------------------------------------------------------------------------
@pytest.mark.parametrize("ahead, word", [(600, "10 min fast"), (-900, "15 min slow"), (4 * 3600, "4 hours fast")])
def test_wrong_computer_clock_is_reported_and_worked_around(ahead, word):
    true_now = time.time() - ahead  # what the plane service says the time is
    plane = Aircraft(hex="abc123", lat=1.0, lon=2.0, pos_time=true_now - 3, callsign="TEST1")
    session = Session(Place("x", 1, 2), Flaky(Snapshot(aircraft=[plane], time=true_now)), satellites=False)
    session.poll_planes(50)
    assert word in session.clock_note and word in session.notes() and "adsb.lol's time" in session.notes()
    assert session.now() == pytest.approx(true_now, abs=2)
    planes = session.scene(500).planes()
    assert len(planes) == 1 and planes[0].info["age"] == pytest.approx(3, abs=2)  # without the fix: none shown
    session.source.failure = Snapshot(aircraft=[plane], time=time.time() - 5)
    session.poll_planes(50)
    assert session.clock_note == "" and session.clock_offset == 0.0


# -- old positions are marked ------------------------------------------------------------------------------
@pytest.mark.parametrize("age, shown, stale", [(5, True, False), (45, True, False), (75, True, True), (89, True, True), (125, False, None)])
def test_stale_positions_are_marked_then_dropped(age, shown, stale):
    plane = Aircraft(hex="abc123", lat=51.5, lon=-0.1, pos_time=1000.0 - age, callsign="TEST1", speed_kmh=800.0, track=90.0, alt_km=10.0, baro_km=10.0)
    objs = plane_objects([plane], geo.Observer(51.5, -0.2), 1000.0, 500.0)
    assert bool(objs) is shown
    if not shown:
        return
    (obj,) = objs
    state = ViewState(units=UNITS["aviation"])
    detail = "\n".join(line.plain for line in render_detail(obj, state))
    row = render_list([obj], state, 44, 3)[1].plain
    assert obj.info["stale"] is stale and f"{age} s ago" in detail
    assert ("position is a guess" in detail) is stale and ("~32,808 ft" in row) is stale


def test_planes_stop_gliding_after_a_minute():
    plane = Aircraft(hex="abc123", lat=0.0, lon=0.0, pos_time=0.0, speed_kmh=900.0, track=90.0)
    here = geo.Observer(0.0, 0.0)
    at = {t: plane_objects([plane], here, float(t), 500.0)[0].ground_km for t in (30, 60, 90)}
    assert at[30] == pytest.approx(7.5, abs=0.05) and at[60] == pytest.approx(15.0, abs=0.05) and at[90] == at[60]


# -- credits are always on screen -----------------------------------------------------------------------------
@pytest.mark.parametrize("source", [AdsbLol(), OpenSky()])
def test_credits_fit_in_80_columns_and_survive_long_notes(source):
    session = Session(Place("x", 1, 2), source)
    session.plane_note = "A very long note about something that went wrong. " * 6
    session.sat_note = "Another long note. " * 8
    credits = session.credits()
    assert len(credits) <= 78 and "CelesTrak" in credits
    if isinstance(source, AdsbLol):
        assert "adsb.lol" in credits and "ODbL" in credits
    lines = render_snapshot(Scene(0.0, [], [], None, True), ViewState(units=UNITS["aviation"]), "x", 80, 30, session.notes(), "", credits)
    assert lines[-1].plain == credits and all(line.cell_len <= 80 or line.no_wrap for line in lines)


def test_live_view_keeps_a_credits_line_at_80_columns():
    import asyncio

    from textual.widgets import Static

    from overhead.app import OverheadApp
    from overhead.engine import demo_session

    async def run():
        session = demo_session()
        session.plane_note = "A very long note about something that went wrong. " * 6
        app = OverheadApp(session, ViewState(units=UNITS["aviation"]))
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause(0.2)
            widget = app.query_one("#credits", Static)
            shot = app.export_screenshot()
            assert widget.size.height == 1 and widget.region.y < 24
            assert "adsb.lol" in shot and "ODbL" in shot and "CelesTrak" in shot

    asyncio.run(run())


# -- claims, identity, fixtures ---------------------------------------------------------------------------
def test_readme_claims_match_the_program():
    assert "Every plane" not in README and "every plane" not in README.lower().split("## ")[0]
    assert "<!--" not in README and "Name check" not in README
    assert "not everything" in README and "about 150" in README
    assert "up to ten minutes apart" in README and "no such stretching" in README
    assert "pip install --upgrade pip" in README
    assert "Terms not confirmed" in README and "No OpenSky data is included" in README
    pyproject = (ROOT / "pyproject.toml").read_text()
    assert "Every plane" not in pyproject


def test_user_agent_names_the_project():
    assert base.USER_AGENT.startswith("overhead/") and "+https://github.com/prawalpokharel/overhead" in base.USER_AGENT


def test_non_icao_ids_stay_distinct():
    payload = {"now": 1_700_000_000_000, "ac": [{"hex": "abc123", "lat": 1, "lon": 2}, {"hex": "~abc123", "lat": 1.1, "lon": 2}]}
    planes = parse_readsb(payload)
    assert [p.hex for p in planes] == ["abc123", "~abc123"]
    objs = plane_objects(planes, geo.Observer(1, 2), 1_700_000_000.0, 500)
    assert len({o.id for o in objs}) == 2


def test_opensky_fixture_is_made_up(fixture_json):
    payload = fixture_json("opensky_states.json")
    assert all(row[0].startswith("abc0") and row[2] == "Nowhere" for row in payload["states"])
    assert all(row[1].strip() == "" or row[1].startswith("TEST") for row in payload["states"])
