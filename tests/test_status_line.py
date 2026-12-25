"""The live status area, help on a plain terminal, and test isolation."""

import asyncio
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from overhead import satellites
from overhead.render import ViewState, status_lines
from overhead.satellites import _pause_note, load_group
from overhead.sources import SourceError
from overhead.units import UNITS

SRC = str(Path(__file__).resolve().parents[1] / "src")
ACTION = "overhead --resume-satellites"


# -- packing short notes into two lines ----------------------------------------------------
def test_notes_that_fit_share_one_line():
    assert status_lines(["one", "two", ""], 80) == ["one · two"]
    assert status_lines([], 80) == []


def test_first_note_keeps_its_place_and_the_rest_take_turns():
    notes = ["A" * 70, "B" * 70, "C" * 70, "D" * 70]
    seen = {tuple(status_lines(notes, 80, turn=t)) for t in range(6)}
    assert all(len(rows) == 2 and rows[0] == "A" * 70 for rows in seen)
    assert {rows[1] for rows in seen} == {"B" * 70, "C" * 70, "D" * 70}
    assert all(len(line) <= 80 for rows in seen for line in rows)


def test_a_note_wider_than_the_screen_is_cut_with_an_ellipsis():
    (line,) = status_lines(["x" * 300], 80)
    assert len(line) == 80 and line.endswith("…")


# -- the action the person must take always fits -------------------------------------------
@pytest.mark.parametrize(
    "pause",
    [
        {"status": 403, "group": "starlink", "time": 1796795496.2, "message": "refused"},
        {"status": 500, "time": time.time(), "detail": "nope " * 60},
        {"status": "weird", "time": "never", "detail": "\x1b[2J"},
        {},
    ],
)
def test_pause_note_has_a_short_form_that_fits_80_columns(pause):
    note = _pause_note(pause, 3 * 86400.0)
    assert ACTION in note and "celestrak.org" in note  # the full text, as --once prints it
    assert note.action and len(note.brief) <= 80 and note.brief.endswith("Run: " + ACTION)
    assert "nope" not in note.brief and "\x1b" not in note.brief


def test_unwritable_cache_note_has_a_short_form(tmp_path, monkeypatch):
    monkeypatch.setattr(satellites, "_can_save", lambda: False)
    _, note = load_group("stations", fetch=lambda *a, **k: pytest.fail("must not download"))
    assert note.action and len(note.brief) <= 80 and "OVERHEAD_CACHE_DIR" in note.brief
    assert str(satellites.cache_dir()) in note  # the full text names the folder


def test_offline_note_is_short_and_not_an_action():
    def offline(*args, **kwargs):
        raise SourceError("Couldn't reach celestrak.org. Check your connection.", offline=True)

    _, note = load_group("stations", fetch=offline)
    assert not note.action and len(note.brief) <= 80 and "none saved" in note.brief


def _busy_session():
    """A session with every kind of note at once: paused satellites, a wrong clock, failing planes."""
    from overhead.engine import demo_session
    from overhead.sources import Snapshot

    session = demo_session()
    session.speed = 0.0
    session.sat_note = _pause_note({"status": 500, "time": time.time(), "detail": "nope"}, 86400.0)
    session.source.live = True
    session._check_clock(Snapshot(time=time.time() - 600, aircraft=[]))
    session.source.live = False
    session.plane_note = "adsb.lol is not answering right now. " * 3 + "Next try in 60s."
    return session


def test_urgent_notes_lead_and_every_brief_note_is_short():
    session = _busy_session()
    notes = session.brief_notes()
    assert notes[0].endswith("Run: " + ACTION) and "clock" in notes[1] and "fix it" in notes[1]
    assert all(len(n) <= 80 for n in notes[:2])
    for width in (80, 100, 140):
        for turn in range(4):
            rows = status_lines(notes, width, turn)
            assert len(rows) <= 2 and ACTION in rows[0] and all(len(r) <= width for r in rows)


@pytest.mark.parametrize("cols", [80, 100])
def test_live_screen_always_shows_what_to_run(cols):
    from textual.widgets import Static

    from overhead.app import OverheadApp

    async def run():
        session = _busy_session()
        app = OverheadApp(session, ViewState(units=UNITS["aviation"]))
        async with app.run_test(size=(cols, 24)) as pilot:
            await pilot.pause(0.2)
            session.sat_note = _busy_session().sat_note  # loading the demo's satellites clears it
            app.tick()
            await pilot.pause(0.2)
            status = app.query_one("#status", Static)
            shot = app.export_screenshot().replace("&#160;", " ")
            assert status.size.height == 2 and status.region.bottom <= 24
            assert ACTION in shot and "Satellites paused (HTTP 500)" in shot
            assert "adsb.lol contributors" in shot  # the credits line is still there
            assert app.query_one("#keys", Static).region.bottom == 24

    asyncio.run(run())


def test_quiet_screen_uses_a_single_status_line():
    from textual.widgets import Static

    from overhead.app import OverheadApp
    from overhead.engine import demo_session

    async def run():
        app = OverheadApp(demo_session(), ViewState(units=UNITS["aviation"]))
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause(0.3)
            assert app.query_one("#status", Static).size.height == 1

    asyncio.run(run())


# -- help on a terminal that only has ASCII -------------------------------------------------
@pytest.mark.parametrize("args", [["--help"], ["--zoom", "9", "--demo"], ["Xyzzyville", "--once"]])
def test_help_and_errors_work_on_an_ascii_only_output(args):
    env = dict(os.environ, PYTHONPATH=SRC, PYTHONIOENCODING="ascii", OVERHEAD_CACHE_DIR=os.environ["OVERHEAD_CACHE_DIR"])
    done = subprocess.run([sys.executable, "-m", "overhead", *args], env=env, capture_output=True, timeout=120)
    out = (done.stdout + done.stderr).decode("ascii")  # would raise on anything else
    assert "Traceback" not in out and "UnicodeEncodeError" not in out
    if args == ["--help"]:
        assert done.returncode == 0 and "pick a plane or satellite" in out and "^ / v" in out


# -- tests never touch the real cache --------------------------------------------------------
def test_tests_use_a_private_cache_folder(tmp_path):
    real = Path.home() / "Library" / "Caches" / "overhead"
    folder = satellites.cache_dir()
    assert tmp_path in folder.parents and real not in (folder, *folder.parents)
    assert not satellites.stopped()  # the real folder's stop marker is not visible from here
