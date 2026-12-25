"""Draws the sky: a round radar scope, a list, and a detail panel.

Everything here returns plain lists of rich Text lines, so the live app and
the one-shot `--once` snapshot share the same drawing code.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Optional

from rich.text import Text

from overhead import geo
from overhead.aircraft_types import describe
from overhead.scene import ISS, PLANE, SAT, STATION, Scene, SkyObject
from overhead.units import DEFAULT_ZOOM, Units

ARROWS = "↑↗→↘↓↙←↖"
GLYPHS = {ISS: "◉", STATION: "◈", SAT: "✦"}
FILTERS = ("all", "planes", "satellites")
FILTER_TITLES = {"all": "everything", "planes": "planes only", "satellites": "satellites only"}

RING, CROSS, SWEEP, TRAIL = "#1f7a4a", "#17553a", "#5dffa0", "#2aa866"
C_GROUND, C_LOW, C_MID, C_HIGH = "#8a8f98", "#ff9f43", "#ffd166", "#4cc9f0"
C_ISS, C_STATION, C_SAT, C_SAT_DIM, C_STARLINK = "bold #ffffff", "#f78fb3", "#ffe66d", "#9c8f4a", "#5c6b8a"
C_STALE = "#5a6068"  # a plane whose last report is old: its place is a guess
C_DIM, C_LABEL, C_HEAD = "#7d8590", "#c9d1d9", "bold #5dffa0"

_BRAILLE = ((0x01, 0x08), (0x02, 0x10), (0x04, 0x20), (0x40, 0x80))


@dataclass
class ViewState:
    units: Units
    zoom: int = DEFAULT_ZOOM
    view: str = "radar"  # "radar": planes by ground distance. "dome": everything by angle above the horizon
    filter: str = "all"
    labels: int = 1  # 0 none, 1 callsign, 2 callsign and altitude
    starlink: bool = False
    selected: Optional[str] = None
    sweep: Optional[float] = None  # sweep bearing in degrees, or None for a still picture

    @property
    def range_km(self) -> float:
        return self.units.range_km(self.zoom)


def plane_style(obj: SkyObject) -> str:
    if obj.info.get("emergency"):
        return "bold #ff4d4d"
    if obj.info.get("stale"):
        return C_STALE
    if obj.info.get("on_ground"):
        return C_GROUND
    alt = obj.alt_km
    if alt is None:
        return C_LABEL
    return C_LOW if alt < 3 else C_MID if alt < 8 else C_HIGH


def glyph(obj: SkyObject) -> tuple[str, str]:
    """(character, colour) for an object."""
    if obj.kind == PLANE:
        if obj.track is None:
            return "•", plane_style(obj)
        return ARROWS[int((obj.track % 360) / 45 + 0.5) % 8], plane_style(obj)
    if obj.kind == ISS:
        return GLYPHS[ISS], C_ISS
    if obj.kind == STATION:
        return GLYPHS[STATION], C_STATION
    return GLYPHS[SAT], C_SAT if obj.info.get("naked_eye") else C_SAT_DIM


def shown_objects(scene: Scene, state: ViewState) -> list:
    """Objects that pass the current filter and fit in the current range, nearest first."""
    out = []
    for o in scene.objects:
        if o.kind == PLANE:
            if state.filter == "satellites" or o.ground_km > state.range_km:
                continue
        elif state.filter == "planes":
            continue
        out.append(o)
    return out


class Canvas:
    """A character grid with a braille layer underneath for fine lines."""

    def __init__(self, width: int, height: int):
        self.w, self.h = width, height
        self.dots: dict = {}
        self.dot_style: dict = {}
        self.chars: dict = {}

    def dot(self, px: float, py: float, style: str, force: bool = False) -> None:
        col, row = int(px) >> 1, int(py) >> 2
        if not (0 <= col < self.w and 0 <= row < self.h):
            return
        key = (col, row)
        self.dots[key] = self.dots.get(key, 0) | _BRAILLE[int(py) & 3][int(px) & 1]
        if force or key not in self.dot_style:
            self.dot_style[key] = style

    def free(self, col: int, row: int, n: int = 1) -> bool:
        if row < 0 or row >= self.h or col < 0 or col + n > self.w:
            return False
        return all((c, row) not in self.chars for c in range(col, col + n))

    def put(self, col: int, row: int, text: str, style: str) -> None:
        for i, ch in enumerate(text):
            if 0 <= col + i < self.w and 0 <= row < self.h:
                self.chars[(col + i, row)] = (ch, style)

    def lines(self) -> list:
        """Rows as rich Text. Neighbouring cells that share a style become one span, which keeps redraws cheap."""
        out = []
        for row in range(self.h):
            line = Text(no_wrap=True, overflow="crop")
            run, run_style = [], None
            for col in range(self.w):
                key = (col, row)
                if key in self.chars:
                    ch, style = self.chars[key]
                elif key in self.dots:
                    ch, style = chr(0x2800 + self.dots[key]), self.dot_style[key]
                else:
                    ch, style = " ", run_style  # blanks ride along with whatever came before
                if style != run_style and run:
                    line.append("".join(run), run_style)
                    run = []
                run.append(ch)
                run_style = style
            if run:
                line.append("".join(run), run_style)
            out.append(line)
        return out


def sky_fraction(obj: SkyObject, state: ViewState) -> float:
    """How far from the centre of the scope to draw something (0 centre, 1 edge)."""
    if obj.kind == PLANE and state.view == "radar":
        return obj.ground_km / state.range_km
    return (90.0 - max(0.0, obj.el)) / 90.0


def render_sky(scene: Scene, state: ViewState, width: int, height: int) -> list:
    """The round scope. North is up, you are in the middle."""
    width, height = max(20, width), max(8, height)
    cv = Canvas(width, height)
    cxd, cyd = width, height * 2  # centre, in braille dots (2 per column, 4 per row)
    radius = max(8.0, min(height * 2 - 5, width - 9))

    def spot(az: float, frac: float) -> tuple[float, float]:
        a = math.radians(az)
        return cxd + math.sin(a) * frac * radius, cyd - math.cos(a) * frac * radius

    rings = (0.25, 0.5, 0.75, 1.0) if state.view == "radar" else (1 / 3, 2 / 3, 1.0)
    for frac in rings:
        n = max(24, int(2 * math.pi * frac * radius * (1.0 if frac == 1.0 else 0.5)))
        for i in range(n):
            cv.dot(*spot(360.0 * i / n, frac), RING)
    for az in (0, 90, 180, 270):
        for r in range(3, int(radius), 3):
            cv.dot(*spot(az, r / radius), CROSS)

    if state.sweep is not None:
        for back, style in ((9, TRAIL), (6, TRAIL), (3, TRAIL), (0, SWEEP)):
            for r in range(2, int(radius)):
                cv.dot(*spot(state.sweep - back, r / radius), style, force=True)

    # compass points just outside the rim
    for az, name in ((0, "N"), (90, "E"), (180, "S"), (270, "W")):
        x, y = spot(az, 1.0)
        col, row = int(x) >> 1, int(y) >> 2
        if az == 0:
            row -= 1
        elif az == 180:
            row += 1
        elif az == 90:
            col += 2
        else:
            col -= 2
        cv.put(col, row, name, "bold #5dffa0")
    for az, name in ((45, "NE"), (135, "SE"), (225, "SW"), (315, "NW")):
        x, y = spot(az, 1.0)
        col = (int(x) >> 1) + (2 if az < 180 else -3)
        row = (int(y) >> 2) + (-1 if az in (45, 315) else 1)
        cv.put(col, row, name, RING)

    # ring labels, read along the line running south-east
    for frac in rings:
        if state.view == "radar":
            if frac not in (0.5, 1.0):
                continue
            text = f"{state.units.zoom_steps[state.zoom] * frac:g} {state.units.dist_unit}"
        else:
            deg = round(90 - frac * 90)
            text = "horizon" if deg == 0 else f"{deg}° up"
        x, y = spot(135, frac)
        col, row = (int(x) >> 1) + 1, (int(y) >> 2)
        if frac == 1.0:
            row += 1
            col -= len(text) // 2
        cv.put(col, row, text, C_DIM)

    cv.put(int(cxd) >> 1, int(cyd) >> 2, "⌂", "bold #ffffff")

    if state.starlink and state.filter != "planes":
        for az, el in scene.starlink_dots:
            x, y = spot(az, (90.0 - el) / 90.0)
            col, row = int(x) >> 1, int(y) >> 2
            if cv.free(col, row):
                cv.put(col, row, "·", C_STARLINK)

    objects = shown_objects(scene, state)
    placed = []
    # draw far things first so the nearest win any overlap; the selection goes last
    for obj in sorted(objects, key=lambda o: (o.id == state.selected, o.kind == ISS, -o.slant_km)):
        frac = sky_fraction(obj, state)
        if frac > 1.0:
            continue
        x, y = spot(obj.az, frac)
        col, row = int(x) >> 1, int(y) >> 2
        ch, style = glyph(obj)
        if obj.id == state.selected:
            style = "bold reverse " + style.replace("bold ", "")
        cv.put(col, row, ch, style)
        placed.append((obj, col, row, style))

    for obj, col, row, style in reversed(placed):  # nearest and selected get first pick of label space
        selected = obj.id == state.selected
        if obj.kind == PLANE:
            if state.labels == 0 and not selected:
                continue
            text = obj.name
            if (state.labels == 2 or selected) and shown_alt(obj) is not None and not obj.info.get("on_ground"):
                text += " " + _short_alt(shown_alt(obj), state.units, obj.info.get("alt_kind") == "barometric")
            label_style = plane_style(obj) if selected else C_DIM
        else:
            if obj.kind == SAT and not selected and state.labels < 2:
                continue
            text = obj.name
            label_style = style.replace("reverse ", "") if obj.kind != SAT or selected else C_DIM
        text = text[:14]
        for c, r in ((col + 2, row), (col - len(text) - 1, row), (col + 1, row - 1), (col + 1, row + 1)):
            if cv.free(c - 1, r, len(text) + 2) or (selected and 0 <= c and c + len(text) <= cv.w):
                cv.put(c, r, text, ("bold " if selected else "") + label_style.replace("bold ", ""))
                break
    return cv.lines()


def shown_alt(obj: SkyObject) -> Optional[float]:
    """The altitude to print for a plane: pressure altitude when the plane reports it, else GPS height."""
    if obj.kind == PLANE and "shown_alt_km" in obj.info:
        return obj.info["shown_alt_km"]
    return obj.alt_km


def _short_alt(alt_km: float, units: Units, barometric: bool = True) -> str:
    if units.alt_unit == "ft":
        ft = alt_km * 1000 / geo.M_PER_FT
        # a flight level is a pressure altitude by definition, so never build one from GPS height
        return f"FL{round(ft / 100):03d}" if ft >= 18000 and barometric else f"{round(ft / 100) * 100:,}ft"
    return f"{alt_km * 1000:,.0f}m"


def _kind_text(obj: SkyObject) -> str:
    if obj.kind == PLANE:
        return obj.info.get("type") or "plane"
    return {ISS: "station", STATION: "station", SAT: "sat"}[obj.kind]


def render_list(objects: list, state: ViewState, width: int, height: int) -> list:
    """Everything shown, nearest first. Scrolls to keep the selection in view."""
    units = state.units
    head = Text(no_wrap=True, overflow="crop")
    head.append(f"  {'NAME':<9}{'TYPE':<8}{'ALT':>10}{'DIST ' + units.dist_unit:>8} {'DIR':<3}", C_DIM)
    lines = [head]
    rows = max(1, height - 1)
    index = next((i for i, o in enumerate(objects) if o.id == state.selected), 0)
    top = max(0, min(index - rows // 2, len(objects) - rows))
    for obj in objects[top : top + rows]:
        ch, style = glyph(obj)
        selected = obj.id == state.selected
        line = Text(no_wrap=True, overflow="crop")
        line.append(ch + " ", style)
        alt = units.alt(shown_alt(obj), obj.info.get("on_ground", False))
        if obj.info.get("stale"):
            alt = "~" + alt  # estimated: no fresh report
        body = f"{obj.name[:8]:<9}{_kind_text(obj)[:7]:<8}{alt:>10}{units.dist_short(obj.slant_km):>8} {geo.compass(obj.az):<3}"
        line.append(body, "bold " + C_LABEL if selected else C_STALE if obj.info.get("stale") else C_LABEL)
        if selected:
            line.stylize("on #1c3a2b")
            line.pad_right(max(0, width - line.cell_len))
        lines.append(line)
    if not objects:
        lines.append(Text("  nothing in range right now", C_DIM))
    elif len(objects) > rows:
        lines[-1] = Text(f"  … {len(objects) - top - rows + 1} more (↓)", C_DIM) if top + rows < len(objects) else lines[-1]
    return lines[:height]


def _row(label: str, value: str, style: str = C_LABEL) -> Text:
    line = Text(no_wrap=True, overflow="ellipsis")
    line.append(f"{label:<10}", C_DIM)
    line.append(value, style)
    return line


def _look(obj: SkyObject) -> str:
    if obj.el < 1:
        return f"{geo.compass(obj.az)}, on the horizon"
    if obj.el > 80:
        return "almost straight up"
    return f"{geo.compass(obj.az)}, {obj.el:.0f}° above the horizon"


def render_detail(obj: Optional[SkyObject], state: ViewState) -> list:
    """A few plain-English lines about the selected object."""
    units = state.units
    if obj is None:
        return [Text("Press ↓ to pick something", C_DIM)]
    ch, style = glyph(obj)
    title = Text(no_wrap=True, overflow="ellipsis")
    title.append(f"{ch} {obj.name}", "bold " + style.replace("bold ", ""))
    lines = [title]
    info = obj.info
    if obj.kind == PLANE:
        what = describe(info.get("type", ""), info.get("category", ""))
        if what:
            lines.append(_row("Aircraft", what))
        if info.get("registration"):
            lines.append(_row("Tail no.", info["registration"]))
        alt = units.alt(shown_alt(obj), info.get("on_ground", False))
        if not info.get("on_ground") and info.get("vrate_ms") is not None:
            alt += "  " + units.vrate(info["vrate_ms"])
        lines.append(_row("Altitude", alt))
        if info.get("alt_kind") == "barometric" and not info.get("on_ground"):
            gps = info.get("gps_alt_km")
            lines.append(_row("", "by air pressure" + (f" (GPS: {units.alt(gps)})" if gps is not None else ""), C_DIM))
        elif info.get("alt_kind") == "GPS" and not info.get("on_ground"):
            lines.append(_row("", "GPS height", C_DIM))
        lines.append(_row("Speed", units.speed(obj.speed_kmh)))
        if obj.track is not None:
            lines.append(_row("Heading", f"{geo.compass(obj.track)} ({obj.track:.0f}°)"))
        lines.append(_row("Distance", units.dist(obj.slant_km)))
        lines.append(_row("Look", _look(obj)))
        if info.get("age") is not None:
            age = info["age"]
            seen = f"{age:.0f} s ago" if age < 90 else f"{age / 60:.0f} min ago"
            if info.get("stale"):
                lines.append(_row("Last seen", f"{seen}: position is a guess", "#ff9f43"))
            else:
                lines.append(_row("Last seen", seen))
        if info.get("emergency"):
            lines.append(_row("Squawk", f"{info.get('squawk', '')} EMERGENCY", "bold #ff4d4d"))
        elif info.get("squawk"):
            lines.append(_row("Squawk", info["squawk"]))
    else:
        kind = {ISS: "International Space Station", STATION: "space station", SAT: info.get("what", "satellite")}[obj.kind]
        lines.append(_row("What", kind))
        lines.append(_row("Height", units.dist(obj.alt_km or 0)))
        lines.append(_row("Speed", units.speed(obj.speed_kmh)))
        lines.append(_row("Distance", units.dist(obj.slant_km)))
        lines.append(_row("Look", _look(obj)))
        ns = "N" if obj.lat >= 0 else "S"
        ew = "E" if obj.lon >= 0 else "W"
        lines.append(_row("Over", f"{abs(obj.lat):.1f}°{ns} {abs(obj.lon):.1f}°{ew}"))
        if info.get("naked_eye"):
            lines.append(_row("Visible", "yes, look up now!", "bold " + C_SAT))
        elif info.get("sunlit"):
            lines.append(_row("Visible", "no, the sky is too bright"))
        else:
            lines.append(_row("Visible", "no, it is in Earth's shadow"))
        lines.append(_row("Catalog", f"NORAD {info.get('norad')}"))
    return lines


def _clock(ts: float) -> str:
    lt = time.localtime(ts)
    hour = lt.tm_hour % 12 or 12
    return f"{hour}:{lt.tm_min:02d} {'am' if lt.tm_hour < 12 else 'pm'}"


def _when(ts: float, now: float) -> str:
    day = time.localtime(ts)
    today = time.localtime(now)
    days = (time.mktime((day.tm_year, day.tm_mon, day.tm_mday, 12, 0, 0, 0, 0, -1)) -
            time.mktime((today.tm_year, today.tm_mon, today.tm_mday, 12, 0, 0, 0, 0, -1))) / 86400.0
    days = round(days)
    name = "today" if days == 0 else "tomorrow" if days == 1 else time.strftime("%a %b ", day) + str(day.tm_mday)
    return f"{name} {_clock(ts)}"


def pass_lines(scene: Scene) -> list:
    """One or two lines about the next ISS pass, in local time."""
    title = Text("Next ISS pass you can see", C_DIM)
    p = scene.iss_visible_pass
    now = scene.time
    if scene.iss_status == "off":
        return [title, Text("  satellites are switched off", C_DIM)]
    if scene.iss_status == "loading":
        return [title, Text("  working it out…", C_DIM)]
    if scene.iss_status == "no_data":
        return [title, Text("  unknown: no orbit data yet", C_DIM)]
    if p is None:
        q = scene.iss_any_pass
        if q is None:
            return [title, Text("  none: from here the ISS stays", C_LABEL), Text("  below 10° for the next 10 days", C_LABEL)]
        return [
            title,
            Text("  none in the next 10 days", C_LABEL),
            Text(f"  (it flies over {_when(q.rise, now)}, but unlit or in daylight)", C_DIM),
        ]
    line = Text(no_wrap=True, overflow="ellipsis")
    if p.rise <= now <= p.set:
        line.append("  happening now! ", "bold " + C_SAT)
    else:
        line.append(f"  {_when(p.rise, now)}", "bold #ffffff")
        mins = (p.rise - now) / 60
        if mins < 90:
            line.append(f" (in {mins:.0f} min)", C_LABEL)
    more = Text(f"  rises {geo.compass(p.az_rise)}, peaks {p.max_el:.0f}° up in the {geo.compass(p.az_peak)}", C_LABEL)
    last = Text(f"  sets {geo.compass(p.az_set)}, lasts {max(1, round((p.set - p.rise) / 60))} min", C_LABEL)
    return [title, line, more, last]


def render_header(scene: Scene, state: ViewState, place: str, tag: str = "") -> Text:
    line = Text(no_wrap=True, overflow="ellipsis")
    line.append(" overhead ", "bold #0d1117 on #5dffa0")
    if tag:
        line.append(f" {tag} ", "bold #0d1117 on #ffd166")
    line.append(f" {place} ", "bold #ffffff")
    line.append(time.strftime("%H:%M:%S", time.localtime(scene.time)) + "  ", C_DIM)
    planes = [o for o in scene.planes() if o.ground_km <= state.range_km]
    line.append(f"↑ {len(planes)} planes", C_HIGH)
    line.append(f" within {state.units.dist(state.range_km).replace('.0 ', ' ')}  ", C_DIM)
    line.append(f"✦ {len(scene.satellites())} satellites  ", C_SAT)
    if scene.starlink_count is not None:
        line.append(f"· {scene.starlink_count} Starlinks up  ", "#8fa3c8")
    return line


def status_lines(notes: list, width: int, turn: int = 0, max_lines: int = 2) -> list:
    """Fit short notes into the status area: at most ``max_lines`` lines of ``width`` columns.

    Notes are packed in order, so the first one (the most important) always leads the
    first line. When they do not all fit, the first line stays and the others take turns
    on the last line; ``turn`` picks whose turn it is. A single note wider than the
    screen is cut with an ellipsis.
    """
    width = max(20, width)
    rows: list = []
    for note in (n for n in notes if n):
        if len(note) > width:
            note = note[: width - 1].rstrip() + "…"
        if rows and len(rows[-1]) + 3 + len(note) <= width:
            rows[-1] += " · " + note
        else:
            rows.append(note)
    if len(rows) <= max_lines:
        return rows
    spare = rows[max_lines - 1 :]
    return rows[: max_lines - 1] + [spare[turn % len(spare)]]


def render_legend(state: ViewState) -> Text:
    line = Text(no_wrap=True, overflow="ellipsis")
    line.append("↑ plane ", C_HIGH)
    line.append("low ", C_LOW)
    line.append("mid ", C_MID)
    line.append("high  ", C_HIGH)
    line.append("◉ ISS  ", C_ISS)
    line.append("◈ station  ", C_STATION)
    line.append("✦ satellite  ", C_SAT)
    if state.view == "radar":
        line.append("planes by distance · satellites by height in the sky", C_DIM)
    else:
        line.append("sky dome: centre = straight up, edge = horizon", C_DIM)
    return line


def render_snapshot(
    scene: Scene, state: ViewState, place: str, width: int, height: int, status: str = "", tag: str = "", credits: str = ""
) -> list:
    """A complete still frame for `--once`: header, scope beside the list, detail, credits."""
    side = 41 if width >= 90 else 0
    sky_w = width - side - (2 if side else 0)
    body_h = max(12, height - 5)
    objects = shown_objects(scene, state)
    sky = render_sky(scene, state, sky_w, body_h)
    lines = [render_header(scene, state, place, tag), Text("")]
    if side:
        selected = next((o for o in objects if o.id == state.selected), objects[0] if objects else None)
        detail = render_detail(selected, state) + [Text("")] + pass_lines(scene)
        list_h = max(3, body_h - len(detail) - 1)
        panel = render_list(objects, state, side, list_h)
        panel += [Text("")] * (list_h - len(panel) + 1) + detail
        for i in range(body_h):
            row = sky[i].copy()
            row.pad_right(max(0, sky_w - row.cell_len))
            row.append("  ")
            if i < len(panel):
                cell = panel[i].copy()
                cell.truncate(side, overflow="ellipsis")
                row.append_text(cell)
            lines.append(row)
    else:
        lines += sky + pass_lines(scene)
    lines.append(render_legend(state))
    if status:
        lines.append(Text(status, C_DIM, no_wrap=True, overflow="ellipsis"))
    if credits:
        lines.append(Text(credits, C_DIM, no_wrap=True, overflow="ellipsis"))
    return lines
