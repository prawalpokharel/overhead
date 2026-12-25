"""Rebuild the bundled demo recording (src/overhead/data/demo.json.gz).

Inputs are files recorded from the live services:
    python tools/build_demo.py PLANES.json STATIONS.csv VISUAL.csv STARLINK.csv "London" 51.5074 -0.1278

PLANES.json is an adsb.lol /v2/point response. The CSV files are CelesTrak
GP groups in OMM CSV format. The demo clock is set to the next ISS pass that
is visible from the place, so the recording always has the station in view.
"""

import csv
import gzip
import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from overhead.astro import sun_altitude_deg  # noqa: E402
from overhead.geo import Observer  # noqa: E402
from overhead.satellites import above_horizon, find_iss, next_passes, parse_omm_csv  # noqa: E402

KEEP = ("hex", "flight", "r", "t", "category", "lat", "lon", "alt_baro", "alt_geom", "gs", "track",
        "baro_rate", "squawk", "emergency", "seen_pos")
LOOP_SECONDS = 180.0
SPEED = 3.0


def main() -> None:
    planes_path, stations_path, visual_path, starlink_path, name, lat, lon = sys.argv[1:8]
    lat, lon = float(lat), float(lon)
    observer = Observer(lat, lon)
    planes = json.loads(Path(planes_path).read_text())
    planes = {"now": planes["now"], "ac": [{k: ac[k] for k in KEEP if k in ac} for ac in planes["ac"]]}
    recorded = planes["now"] / 1000.0

    stations_text, visual_text = Path(stations_path).read_text(), Path(visual_path).read_text()
    stations = parse_omm_csv(stations_text, "stations")
    station_ids = {s.norad_id for s in stations}
    visual_rows = [r for r in csv.DictReader(io.StringIO(visual_text)) if int(r["NORAD_CAT_ID"]) not in station_ids]
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=list(csv.DictReader(io.StringIO(stations_text)).fieldnames), lineterminator="\n")
    writer.writeheader()
    writer.writerows(csv.DictReader(io.StringIO(stations_text)))
    writer.writerows(visual_rows)

    passes = [
        p
        for p in next_passes(find_iss(stations), observer, recorded, days=14, limit=500)
        if p.visible and p.max_el > 35 and sun_altitude_deg(observer, p.peak) < -10
    ]
    if not passes:
        raise SystemExit("No good visible ISS pass in the next 14 days for this place.")
    best = passes[0]
    clock_start = best.peak - LOOP_SECONDS * 0.55

    starlink_text = Path(starlink_path).read_text()
    starlinks = parse_omm_csv(starlink_text, "starlink")
    wanted = set()
    for step in range(0, int(LOOP_SECONDS) + 1, 20):
        wanted |= {s.norad_id for s, _, _ in above_horizon(starlinks, observer, clock_start + step)}
    rows = [r for r in csv.DictReader(io.StringIO(starlink_text)) if int(r["NORAD_CAT_ID"]) in wanted]
    sl = io.StringIO()
    w2 = csv.DictWriter(sl, fieldnames=list(rows[0].keys()), lineterminator="\n")
    w2.writeheader()
    w2.writerows(rows)

    demo = {
        "place": {"name": name, "lat": lat, "lon": lon},
        "recorded": recorded,
        "clock_start": clock_start,
        "loop_seconds": LOOP_SECONDS,
        "speed": SPEED,
        "planes": planes,
        "satellites_csv": out.getvalue(),
        "groups": {str(i): "stations" for i in station_ids},
        "starlink_csv": sl.getvalue(),
    }
    target = Path(__file__).resolve().parents[1] / "src" / "overhead" / "data" / "demo.json.gz"
    target.write_bytes(gzip.compress(json.dumps(demo, separators=(",", ":")).encode(), mtime=0))
    print(f"{len(planes['ac'])} planes, {len(stations) + len(visual_rows)} satellites, {len(rows)} Starlinks, "
          f"ISS peak {best.max_el:.0f} deg, {target.stat().st_size:,} bytes")


if __name__ == "__main__":
    main()
