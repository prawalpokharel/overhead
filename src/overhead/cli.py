"""Command line entry point."""

from __future__ import annotations

import argparse
import re
import shutil
import sys

from overhead import __version__
from overhead.places import PlaceError, resolve
from overhead.render import FILTERS, ViewState, render_snapshot
from overhead.sources import DEFAULT_SOURCE, SOURCES, SourceError, get_source
from overhead.units import DEFAULT_ZOOM, UNITS

EXAMPLES = """\
examples:
  overhead "Austin, TX"        planes and satellites above Austin, live
  overhead 30.27,-97.74        same, from latitude,longitude (always works)
  overhead -33.87,151.21       south and west are negative...
  overhead 33.87S 151.21E      ...or use the letters N S E W
  overhead --demo              replay a recorded sky, no internet needed
  overhead London --once       print one snapshot and exit

keys while it runs:
  + / -   zoom in / out          ↑ / ↓   pick a plane or satellite
  f       planes / satellites    v       radar view / sky dome
  n       labels                 l       show Starlink
  q       quit
"""


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="overhead",
        description="The planes and satellites above your house, in your terminal. No radio hardware, no account.",
        epilog=EXAMPLES if _can_print(EXAMPLES) else asciify(EXAMPLES),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("place", nargs="*", help='a city ("Austin, TX") or latitude,longitude (30.27,-97.74)')
    p.add_argument("--demo", action="store_true", help="replay a bundled recording (works offline)")
    p.add_argument("--once", action="store_true", help="print a single snapshot and exit")
    p.add_argument("--units", choices=sorted(UNITS), default="aviation", help="aviation: ft, kt, nm (default). metric: m, km/h, km. imperial: ft, mph, mi")
    p.add_argument("--zoom", type=int, default=DEFAULT_ZOOM, metavar="0-6", help="starting radar range, 0 (closest) to 6 (widest)")
    p.add_argument("--filter", choices=FILTERS, default="all", help="what to show")
    p.add_argument("--view", choices=("radar", "dome"), default="radar", help="radar: planes by distance. dome: everything by height in the sky")
    p.add_argument("--starlink", action="store_true", help="also download the Starlink list: count them and draw each as a dot")
    p.add_argument("--source", choices=sorted(SOURCES), default=DEFAULT_SOURCE, help="where plane positions come from")
    p.add_argument("--interval", type=float, metavar="SECONDS", help="seconds between plane updates (the source's safe default if not given)")
    p.add_argument("--ground", action="store_true", help="also show planes parked or taxiing on the ground")
    p.add_argument("--elevation", metavar="HEIGHT", default="0", help="how high you are above sea level, such as 1600m or 5280ft (default 0)")
    p.add_argument("--resume-satellites", action="store_true", help="allow satellite downloads again after CelesTrak refused one")
    p.add_argument("--no-satellites", action="store_true", help="planes only, and no download from CelesTrak")
    p.add_argument("--no-sweep", action="store_true", help="turn off the rotating radar sweep")
    p.add_argument("--size", metavar="COLSxROWS", help="snapshot size for --once, for example 120x36")
    p.add_argument("--version", action="version", version=f"overhead {__version__}")
    return p


def _fail(message: str) -> int:
    print(f"\n{message}\n", file=sys.stderr)
    return 2


_NEGATIVE = re.compile(r"^-\d*\.?\d+°?[NSEWnsew]?(,.*)?$")


def split_place(argv: list, parser: argparse.ArgumentParser) -> tuple[list, list]:
    """Pull negative coordinates such as -33.87,151.21 out of argv before argparse sees them.

    argparse would read the leading minus as an unknown option. A negative
    number that directly follows an option taking a value (--zoom, --interval,
    ...) is left alone, so that option still gets to complain about it.
    Returns (arguments for argparse, place words in the order they were typed).
    """
    takes_value = {flag for action in parser._actions if action.nargs != 0 for flag in action.option_strings}
    rest, place, previous = [], [], ""
    for arg in argv:
        if _NEGATIVE.match(arg) and previous not in takes_value:
            place.append(arg)
        elif not arg.startswith("-") and previous not in takes_value:
            place.append(arg)
        else:
            rest.append(arg)
        previous = arg
    return rest, place


def parse_elevation(text: str) -> float:
    """Metres from "1600", "1600m" or "5280ft"."""
    m = re.fullmatch(r"\s*(-?\d+(?:\.\d+)?)\s*(m|ft|feet|meters|metres)?\s*", text.lower())
    if not m:
        raise ValueError("--elevation should look like 1600m or 5280ft (your height above sea level).")
    metres = float(m.group(1)) * (0.3048 if m.group(2) in ("ft", "feet") else 1.0)
    if not -500 <= metres <= 9000:
        raise ValueError("--elevation must be between -500 m and 9000 m. Did you mean feet? Write it like 5280ft.")
    return metres


def _plain_output() -> None:
    """On a terminal that cannot show every character, swap in '?' so a message never crashes the program."""
    for stream in (sys.stdout, sys.stderr):
        try:
            "↑…°©".encode(getattr(stream, "encoding", None) or "ascii")
        except (UnicodeError, LookupError):
            try:
                stream.reconfigure(errors="replace")
            except (AttributeError, ValueError, OSError):
                pass


def main(argv=None) -> int:
    _plain_output()
    parser = build_parser()
    rest, place_words = split_place(list(sys.argv[1:] if argv is None else argv), parser)
    args = parser.parse_args(rest)
    args.place = place_words
    if not 0 <= args.zoom <= 6:
        return _fail("--zoom must be a number from 0 (closest) to 6 (widest).")
    try:
        elevation_m = parse_elevation(args.elevation)
    except ValueError as err:
        return _fail(str(err))
    if args.resume_satellites:
        from overhead.satellites import resume_downloads

        print("Satellite downloads are allowed again." if resume_downloads() else "Satellite downloads were not paused.")
        if not args.place and not args.demo:
            return 0
    state = ViewState(units=UNITS[args.units], zoom=args.zoom, view=args.view, filter=args.filter, starlink=args.starlink)

    from overhead.engine import Session, demo_session

    try:
        if args.demo:
            session = demo_session()
        else:
            text = " ".join(args.place).strip()
            if not text:
                parser.print_usage(sys.stderr)
                return _fail(
                    "Tell me where to look. For example:\n"
                    '  overhead "Austin, TX"\n'
                    "  overhead 30.27,-97.74\n"
                    "  overhead --demo          (no internet needed)"
                )
            session = Session(
                resolve(text),
                get_source(args.source),
                args.interval,
                satellites=not args.no_satellites,
                elevation_m=elevation_m,
                starlink=args.starlink,
            )
    except (PlaceError, SourceError) as err:
        return _fail(str(err))

    if args.once:
        return _once(session, state, args)

    if not sys.stdout.isatty():
        return _fail("The live view needs a real terminal window. To print a single snapshot instead, add --once.")
    cols, rows = shutil.get_terminal_size()
    if cols < 70 or rows < 20:
        return _fail(f"This window is {cols}x{rows} characters, which is too small. Make it at least 70x20 and run again.")
    from overhead.app import OverheadApp

    app = OverheadApp(session, state, sweep=not args.no_sweep)
    app.show_ground = args.ground
    app.run()
    if app.return_code is None:
        return 1  # the app stopped without choosing to: something crashed
    return app.return_code


_ASCII = {
    "↑": "^", "↗": "/", "→": ">", "↘": "\\", "↓": "v", "↙": "/", "←": "<", "↖": "\\",
    "◉": "@", "◈": "#", "✦": "*", "⌂": "H", "·": ".", "•": "o", "…": "...", "°": "deg", "©": "(c)", "▲": "+", "▼": "-",
}


def asciify(text: str) -> str:
    """The same picture using only characters every terminal has."""
    out = []
    for ch in text:
        if ch in _ASCII:
            out.append(_ASCII[ch])
        elif "\u2800" <= ch <= "\u28ff":
            out.append(" " if ch == "\u2800" else ".")
        else:
            out.append(ch if ord(ch) < 127 else "?")
    return "".join(out)


def _can_print(sample: str) -> bool:
    try:
        sample.encode(getattr(sys.stdout, "encoding", None) or "ascii")
        return True
    except (UnicodeError, LookupError):
        return False


def _once(session, state: ViewState, args) -> int:
    from rich.console import Console

    cols, rows = shutil.get_terminal_size((110, 34))
    if args.size:
        try:
            cols, rows = (int(v) for v in args.size.lower().split("x"))
        except ValueError:
            return _fail("--size should look like 120x36 (columns x rows).")
    cols, rows = max(60, min(cols, 200)), max(20, min(rows, 60))
    tag = "DEMO" if not session.source.live else ""
    if session.source.live:
        session.poll_planes(state.range_km * 1.05, retrying=False)
        session.load_satellites()
    else:
        session.freeze_at_peak()
    scene = session.scene(state.range_km)
    if not args.ground:
        scene.objects = [o for o in scene.objects if not o.info.get("on_ground")]
    lines = render_snapshot(scene, state, session.place.name, cols, rows - 1, session.notes(), tag, session.credits())
    if _can_print("⌂↑⠿◉✦°"):
        console = Console(width=cols, highlight=False)
        for line in lines:
            console.print(line, no_wrap=True, overflow="ellipsis", crop=True)
    else:  # an output that cannot show these characters (an old Windows console, a pipe set to ASCII)
        for line in lines:
            print(asciify(line.plain)[:cols].rstrip())
    if session.sat_note:
        print(f"\nSatellites: {session.sat_note}", file=sys.stderr)
    if session.plane_failed:
        print(f"\nNo planes shown: {session.plane_note}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
