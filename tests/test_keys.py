"""Keyboard paths of the live view, driven through Textual's pilot and a real pseudo-terminal."""

import asyncio
import os
import select
import subprocess
import sys
import time
from pathlib import Path

import pytest

from overhead.app import OverheadApp
from overhead.engine import demo_session
from overhead.render import FILTERS, ViewState
from overhead.units import DEFAULT_ZOOM, UNITS

SRC = str(Path(__file__).resolve().parents[1] / "src")


def drive(steps, size=(120, 36), **state):
    """Open the demo app, run `steps(app, pilot)`, and return the app after it closes."""

    async def run():
        session = demo_session()
        session.speed = 0.0  # stop the demo clock so "nearest" cannot change mid-test
        app = OverheadApp(session, ViewState(units=UNITS["aviation"], **state))
        async with app.run_test(size=size) as pilot:
            await pilot.pause(0.1)
            await steps(app, pilot)
        return app

    return asyncio.run(run())


def test_zoom_in_and_out_stops_at_both_ends():
    async def steps(app, pilot):
        last = len(app.state.units.zoom_steps) - 1
        assert app.state.zoom == DEFAULT_ZOOM
        shown = len(app.objects)
        await pilot.press("minus")
        assert app.state.zoom == DEFAULT_ZOOM + 1 and len(app.objects) >= shown
        await pilot.press(*["minus"] * (last - DEFAULT_ZOOM + 1))
        assert app.state.zoom == last  # widest: stays put
        widest = len([o for o in app.objects if o.is_plane])
        await pilot.press(*["plus"] * (last + 2))
        assert app.state.zoom == 0  # closest: stays put
        assert len([o for o in app.objects if o.is_plane]) < widest
        await pilot.press("equals_sign")  # the unshifted + key zooms in too
        assert app.state.zoom == 0
        await pilot.press("underscore")
        assert app.state.zoom == 1

    drive(steps)


def test_filter_cycles_through_all_three():
    async def steps(app, pilot):
        seen = []
        for _ in range(len(FILTERS)):
            await pilot.press("f")
            seen.append(app.state.filter)
            kinds = {o.is_plane for o in app.objects}
            if app.state.filter == "planes":
                assert kinds == {True}
            elif app.state.filter == "satellites":
                assert kinds == {False}
            else:
                assert kinds == {True, False}
        assert seen == ["planes", "satellites", "all"]

    drive(steps, zoom=5)


def test_select_moves_through_the_list_and_escape_returns_to_nearest():
    async def steps(app, pilot):
        ids = [o.id for o in app.objects]
        assert app.follow_nearest and app.state.selected == ids[0]
        await pilot.press("down")
        assert not app.follow_nearest and app.state.selected == ids[1]
        await pilot.press("down", "j")
        assert app.state.selected == ids[3]
        await pilot.press("up", "k")
        assert app.state.selected == ids[1]
        await pilot.press("up", "up", "up")
        assert app.state.selected == ids[0]  # top of the list: stays put
        await pilot.press("escape")
        assert app.follow_nearest and app.is_running  # first Esc only lets go of the selection

    drive(steps)


def test_selection_survives_a_refresh_and_is_dropped_when_filtered_out():
    async def steps(app, pilot):
        await pilot.press("down", "down")
        picked = app.state.selected
        assert picked.startswith("plane:")
        app.tick()
        assert app.state.selected == picked
        await pilot.press("f", "f")  # satellites only: the plane is no longer shown
        assert app.state.selected != picked and app.state.selected.startswith("sat:")
        assert app.follow_nearest

    drive(steps)


def test_view_labels_starlink_ground_and_sweep_toggles():
    async def steps(app, pilot):
        await pilot.press("v")
        assert app.state.view == "dome"
        await pilot.press("v")
        assert app.state.view == "radar"
        await pilot.press("n", "n", "n")
        assert app.state.labels == 1
        await pilot.press("l")
        assert app.state.starlink
        flying = len(app.objects)
        await pilot.press("g")
        assert app.show_ground and len(app.objects) > flying
        await pilot.pause(0.3)
        assert app.sweep_on and app.state.sweep is not None
        await pilot.press("s")
        await pilot.pause(0.3)
        assert not app.sweep_on and app.state.sweep is None

    drive(steps)


def test_escape_never_quits():
    async def steps(app, pilot):
        await pilot.press("escape", "escape", "down", "escape", "escape")
        assert app.is_running and app.follow_nearest

    drive(steps)


@pytest.mark.parametrize("key", ["q", "ctrl+c"])
def test_quit_keys_close_the_app(key):
    async def steps(app, pilot):
        await pilot.press(key)
        await pilot.pause(0.1)

    app = drive(steps)
    assert not app.is_running and app.return_code == 0


def test_unknown_keys_are_ignored():
    async def steps(app, pilot):
        before = (app.state.zoom, app.state.filter, app.state.view, app.state.selected)
        await pilot.press("x", "z", "1", "space")
        assert before == (app.state.zoom, app.state.filter, app.state.view, app.state.selected)
        assert app.is_running

    drive(steps)


def test_small_window_still_draws():
    async def steps(app, pilot):
        await pilot.press("minus", "down", "f")
        assert app.scene is not None

    drive(steps, size=(70, 20))


@pytest.mark.skipif(sys.platform == "win32", reason="needs a Unix pseudo-terminal")
def test_runs_in_a_real_terminal_and_quits_cleanly():
    """Start `overhead --demo` on a pseudo-terminal, type keys, and check it leaves the screen tidy."""
    import fcntl
    import pty
    import struct
    import termios

    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 36, 120, 0, 0))
    env = dict(os.environ, PYTHONPATH=SRC, TERM="xterm-256color", COLORTERM="truecolor", COLUMNS="120", LINES="36")
    proc = subprocess.Popen(
        [sys.executable, "-m", "overhead", "--demo"], stdin=slave, stdout=slave, stderr=slave, env=env, start_new_session=True
    )
    os.close(slave)
    seen = b""

    def read_for(seconds, until=None):
        nonlocal seen
        end = time.time() + seconds
        while time.time() < end:
            if select.select([master], [], [], 0.1)[0]:
                try:
                    chunk = os.read(master, 65536)
                except OSError:
                    return
                if not chunk:
                    return
                seen += chunk
                if until and until in seen:
                    return

    try:
        read_for(15, until=b"London")
        assert b"\x1b[?1049h" in seen, "the app should switch to the full-screen buffer"
        assert b"London" in seen and b"DEMO" in seen
        for key in (b"-", b"\x1b[B", b"f", b"+"):  # zoom out, arrow down, filter, zoom in
            os.write(master, key)
            read_for(0.4)
        assert proc.poll() is None, "the app should still be running after ordinary keys"
        os.write(master, b"q")
        read_for(10, until=b"\x1b[?1049l")
        assert proc.wait(timeout=10) == 0
        assert b"\x1b[?1049l" in seen, "the app should hand the normal screen back on exit"
        assert b"Traceback" not in seen
    finally:
        if proc.poll() is None:
            proc.kill()
        os.close(master)
