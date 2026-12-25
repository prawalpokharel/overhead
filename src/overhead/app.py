"""The live full-screen view."""

from __future__ import annotations

import asyncio
import signal
import threading
import time
from typing import Optional

from rich.text import Text
from textual import events
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical
from textual.css.query import NoMatches
from textual.widget import Widget
from textual.widgets import Static

from overhead.engine import Session
from overhead.render import (
    C_DIM,
    FILTER_TITLES,
    FILTERS,
    ViewState,
    pass_lines,
    render_detail,
    render_header,
    render_legend,
    render_list,
    render_sky,
    shown_objects,
    status_lines,
)
from overhead.scene import Scene

SWEEP_SECONDS = 6.0
KEYS = "[b]+/-[/b] zoom  [b]↑/↓[/b] pick  [b]f[/b] filter  [b]v[/b] view  [b]n[/b] labels  [b]l[/b] Starlink  [b]g[/b] ground  [b]s[/b] sweep  [b]q[/b] quit"


def _join(lines: list) -> Text:
    return Text("\n").join(lines)


class SkyView(Widget):
    """The radar scope. Redraws itself from the app's latest scene."""

    def render(self) -> Text:
        app = self.app
        if app.scene is None:
            return Text("\n  looking up…", C_DIM)
        return _join(render_sky(app.scene, app.state, self.size.width, self.size.height))


class ListView(Widget):
    def render(self) -> Text:
        app = self.app
        if app.scene is None:
            return Text("")
        return _join(render_list(app.objects, app.state, self.size.width, self.size.height))


class OverheadApp(App):
    CSS = """
    Screen { background: #0b0f14; color: #c9d1d9; }
    #header { height: 1; }
    #body { height: 1fr; }
    SkyView { width: 1fr; height: 1fr; }
    #side { width: 44; padding: 0 1; border-left: solid #1f7a4a; }
    ListView { height: 1fr; }
    #detail { height: auto; margin-top: 1; }
    #legend { height: 1; }
    #status { height: auto; max-height: 2; color: #7d8590; }
    #credits { height: 1; color: #7d8590; }
    #keys { height: 1; color: #7d8590; background: #111820; }
    """
    ENABLE_COMMAND_PALETTE = False

    def __init__(self, session: Session, state: ViewState, sweep: bool = True):
        super().__init__()
        self.session = session
        self.state = state
        self.sweep_on = sweep
        self.scene: Optional[Scene] = None
        self.objects: list = []
        self.follow_nearest = True
        self._stop = threading.Event()
        self._wake = threading.Event()

    def compose(self) -> ComposeResult:
        yield Static(id="header")
        with Horizontal(id="body"):
            yield SkyView()
            with Vertical(id="side"):
                yield ListView()
                yield Static(id="detail")
        yield Static(id="legend")
        yield Static(id="status")
        yield Static(id="credits")
        yield Static(KEYS, id="keys")

    # -- lifecycle ------------------------------------------------------------
    def on_mount(self) -> None:
        self.title = "overhead"
        self.query_one("#credits", Static).update(Text(self.session.credits(), no_wrap=True, overflow="ellipsis"))
        self._catch_signals()
        live = self.session.source.live
        if live:
            threading.Thread(target=self._plane_loop, daemon=True).start()
            threading.Thread(target=self._load_satellites, daemon=True).start()
        threading.Thread(target=self._slow_loop, daemon=True).start()
        self.tick()
        self.set_interval(1.0 if live else 0.5, self.tick)
        self.set_interval(0.1, self.sweep)

    def _catch_signals(self) -> None:
        """Leave the terminal tidy when the window is closed or the process is told to stop."""
        try:
            loop = asyncio.get_running_loop()
            for name in ("SIGTERM", "SIGHUP", "SIGINT"):
                number = getattr(signal, name, None)
                if number is not None:
                    loop.add_signal_handler(number, self._stop_for_signal, int(number))
        except (NotImplementedError, RuntimeError, ValueError):
            pass  # Windows, or not on the main thread: Textual's own handling applies

    def _stop_for_signal(self, number: int) -> None:
        self.exit(return_code=128 + number)

    def on_unmount(self) -> None:
        self._stop.set()
        self._wake.set()

    # -- background work (plain threads: they only swap whole attributes) -----
    def _plane_loop(self) -> None:
        session = self.session
        while not self._stop.is_set():
            try:
                delay = session.poll_planes(max(self.state.range_km * 1.05, 100.0))
            except Exception as err:  # poll_planes does not raise, but this thread must outlive anything
                delay = 60.0
                session.plane_failed = True
                session.plane_note = f"Plane updates hit a problem ({type(err).__name__}). Next try in 60s."
            self._wake.clear()
            if self._wake.wait(delay) and not self._stop.is_set():
                # a zoom-out asked for a wider fetch: still honour the source's minimum spacing
                spacing = session.source.min_interval - (time.monotonic() - session.last_fetch_wall)
                if spacing > 0:
                    self._stop.wait(spacing)

    def _load_satellites(self) -> None:
        if self.session.want_satellites:
            self.session.sat_note = "loading satellite orbits…"
            try:
                self.session.load_satellites()
            except Exception as err:
                self.session.sat_note = f"Satellites could not be loaded ({type(err).__name__})."
                self.session.iss_status = "no_data"

    def _slow_loop(self) -> None:
        """Starlink positions every few seconds, ISS pass prediction every ten minutes."""
        session = self.session
        live = session.source.live
        ticks = 0
        while not self._stop.wait(8.0 if live else 2.0):
            try:
                session.update_starlink()
                ticks += 1
                if live and ticks % 75 == 0 and session.named_sats:
                    session.update_passes()
            except Exception:
                continue

    # -- drawing --------------------------------------------------------------
    def tick(self) -> None:
        try:
            self._tick()
        except NoMatches:
            pass  # a timer fired while the screen was being put away

    def _tick(self) -> None:
        session, state = self.session, self.state
        scene = session.scene(state.range_km)
        if not self.show_ground:
            scene.objects = [o for o in scene.objects if not o.info.get("on_ground")]
        self.scene = scene
        self.objects = shown_objects(scene, state)
        ids = {o.id for o in self.objects}
        if state.selected not in ids:
            self.follow_nearest = True
        if self.follow_nearest:
            state.selected = self.objects[0].id if self.objects else None
        selected = next((o for o in self.objects if o.id == state.selected), None)
        tag = "" if session.source.live else "DEMO"
        self.query_one("#header", Static).update(render_header(scene, state, session.place.name, tag))
        detail = render_detail(selected, state) + [Text("")] + pass_lines(scene)
        self.query_one("#detail", Static).update(_join(detail))
        self.query_one("#legend", Static).update(render_legend(state))
        notes = session.brief_notes()
        if state.starlink and not session.want_starlink:
            notes.append("Starlink is off: restart with --starlink to show it")
        if state.filter != "all":
            notes.append(f"showing {FILTER_TITLES[state.filter]}")
        lines = status_lines(notes, self.size.width, turn=int(time.monotonic() // 4))
        self.query_one("#status", Static).update(Text("\n".join(lines) or " ", no_wrap=True, overflow="ellipsis"))
        self.query_one(SkyView).refresh()
        self.query_one(ListView).refresh()

    show_ground = False

    def sweep(self) -> None:
        try:
            if self.sweep_on:
                self.state.sweep = (time.monotonic() % SWEEP_SECONDS) / SWEEP_SECONDS * 360.0
                self.query_one(SkyView).refresh()
            elif self.state.sweep is not None:
                self.state.sweep = None
                self.query_one(SkyView).refresh()
        except NoMatches:
            pass

    # -- keys -----------------------------------------------------------------
    def on_key(self, event: events.Key) -> None:
        key, char, state = event.key, event.character or "", self.state
        steps = len(state.units.zoom_steps)
        if key in ("q", "ctrl+c"):
            self.exit()
            return
        if char in ("+", "=") or key == "plus":
            state.zoom = max(0, state.zoom - 1)
        elif char in ("-", "_") or key == "minus":
            state.zoom = min(steps - 1, state.zoom + 1)
            if state.range_km > self.session.fetched_radius_km:
                self._wake.set()
        elif key in ("down", "j", "tab"):
            self._move(1)
        elif key in ("up", "k", "shift+tab"):
            self._move(-1)
        elif key == "escape":
            self.follow_nearest = True
        elif key == "f":
            state.filter = FILTERS[(FILTERS.index(state.filter) + 1) % len(FILTERS)]
        elif key == "v":
            state.view = "dome" if state.view == "radar" else "radar"
        elif key == "n":
            state.labels = (state.labels + 1) % 3
        elif key == "l":
            state.starlink = not state.starlink
        elif key == "g":
            self.show_ground = not self.show_ground
        elif key == "s":
            self.sweep_on = not self.sweep_on
        else:
            return
        event.stop()
        self.tick()

    def _move(self, step: int) -> None:
        if not self.objects:
            return
        ids = [o.id for o in self.objects]
        if self.follow_nearest or self.state.selected not in ids:
            index = 0 if step > 0 or self.state.selected not in ids else ids.index(self.state.selected)
            if self.follow_nearest and step > 0 and len(ids) > 1:
                index = 1
        else:
            index = max(0, min(len(ids) - 1, ids.index(self.state.selected) + step))
        self.follow_nearest = False
        self.state.selected = ids[index]
