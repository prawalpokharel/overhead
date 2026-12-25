"""Record docs/demo.gif from the bundled demo, without a screen recorder.

The app is driven by Textual's test pilot and every frame is exported as an
SVG. macOS Quick Look turns the SVGs into PNGs and ffmpeg joins them, so this
script needs macOS and ffmpeg on the PATH:

    python tools/record_demo.py
"""

import asyncio
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from rich.console import Console  # noqa: E402
from rich.terminal_theme import TerminalTheme  # noqa: E402
from rich.text import Text  # noqa: E402

from overhead.app import SWEEP_SECONDS, OverheadApp  # noqa: E402
from overhead.engine import demo_session  # noqa: E402
from overhead.render import ViewState  # noqa: E402
from overhead.units import UNITS  # noqa: E402

COLS, ROWS = 112, 33
FPS = 10
PIXELS = 1800  # Quick Look render size; the GIF is scaled down from this
GIF_WIDTH = 960
COMMAND = "overhead --demo"
# frame number (after the app opens) -> key to press
SCRIPT = {26: "down", 34: "down", 42: "down", 58: "l", 84: "plus"}
APP_FRAMES = 108

THEME = TerminalTheme(
    (11, 15, 20),
    (201, 209, 217),
    [(11, 15, 20), (255, 77, 77), (93, 255, 160), (255, 209, 102), (76, 201, 240), (247, 143, 179), (76, 201, 240), (201, 209, 217)],
)


class RecordedApp(OverheadApp):
    """The sweep and the clock are stepped by the recorder so every run gives the same frames."""

    def sweep(self) -> None:
        pass


def intro_frame(typed: str, cursor: bool) -> str:
    console = Console(record=True, width=COLS, height=ROWS, file=open("/dev/null", "w"), force_terminal=True, color_system="truecolor")
    line = Text()
    line.append("~ ", "#7d8590")
    line.append("$ ", "bold #5dffa0")
    line.append(typed, "#ffffff")
    line.append("█" if cursor else " ", "#c9d1d9")
    console.print(line)
    for _ in range(ROWS - 2):
        console.print("")
    return console.export_svg(title="overhead", theme=THEME)


async def app_frames() -> list:
    session = demo_session()
    session.speed = 0.0  # frozen: the recorder moves the clock itself
    start = session.clock_start
    app = RecordedApp(session, ViewState(units=UNITS["aviation"]))
    frames = []
    async with app.run_test(size=(COLS, ROWS)) as pilot:
        for i in range(APP_FRAMES):
            session.clock_start = start + 40 + i * 3.0 / FPS  # the demo's own 3x speed
            if i % 15 == 0:
                session.update_starlink()
            if i in SCRIPT:
                await pilot.press(SCRIPT[i])
            app.state.sweep = (i / FPS % SWEEP_SECONDS) / SWEEP_SECONDS * 360.0
            app.tick()
            await pilot.pause(0.02)
            frames.append(app.export_screenshot(title="overhead"))
    return frames


def main() -> None:
    frames = []
    for n in range(len(COMMAND) + 1):
        frames += [intro_frame(COMMAND[:n], True)] * (2 if n else 6)
    frames += [intro_frame(COMMAND, True)] * 4 + [intro_frame(COMMAND, False)] * 2
    frames += asyncio.run(app_frames())
    work = Path(tempfile.mkdtemp(prefix="overhead-demo-"))
    names = []
    for i, svg in enumerate(frames):
        path = work / f"f{i:04d}.svg"
        path.write_text(svg, encoding="utf-8")
        names.append(str(path))
    for i in range(0, len(names), 40):
        subprocess.run(["qlmanage", "-t", "-s", str(PIXELS), "-o", str(work), *names[i : i + 40]],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    # Quick Look pads each picture to a square: cut the padding off again
    w, h = (float(v) for v in re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', frames[-1]).groups())
    band = int(PIXELS * h / w) // 2 * 2
    crop = f"crop={PIXELS}:{band}:0:{(PIXELS - band) // 2}"
    target = ROOT / "docs" / "demo.gif"
    target.parent.mkdir(exist_ok=True)
    chain = f"{crop},scale={GIF_WIDTH}:-2:flags=lanczos,split[a][b];[a]palettegen=max_colors=48:stats_mode=diff[p];[b][p]paletteuse=dither=none:diff_mode=rectangle"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", str(work / "f%04d.svg.png"),
                    "-filter_complex", chain, str(target)], check=True)
    print(f"{len(frames)} frames, {len(frames) / FPS:.1f} s, {target.stat().st_size:,} bytes")
    if "--keep" not in sys.argv:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
