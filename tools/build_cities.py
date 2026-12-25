"""Rebuild src/overhead/data/cities.csv.gz and countries.csv from GeoNames.

Needs `pip install geonamescache` (a packaged copy of the GeoNames cities15000
dump, CC BY 4.0). Run from the repository root:

    python tools/build_cities.py
"""

import csv
import gzip
import io
import re
import sys
from pathlib import Path

import geonamescache

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from overhead.places import _norm  # noqa: E402

OUT = ROOT / "src" / "overhead" / "data"
ALT_NAMES_FROM = 100_000  # cities this big also get their other spellings (Cologne, Muenchen, ...)
REGIONS = {
    "CA": dict(zip("01 02 03 04 05 07 08 09 10 11 12 13 14".split(), "AB BC MB NB NL NS ON PE QC SK YT NT NU".split())),
    "AU": dict(zip("01 02 03 04 05 06 07 08".split(), "ACT NSW NT QLD SA TAS VIC WA".split())),
}
PLAIN = re.compile(r"[a-z][a-z .'-]{3,29}")


def alternates(city: dict) -> str:
    """Other Latin-script spellings of a big city, normalised and joined with "|"."""
    if city["population"] < ALT_NAMES_FROM:
        return ""
    main = _norm(city["name"])
    seen = []
    for alt in city["alternatenames"]:
        if alt.isupper():  # airport codes
            continue
        key = _norm(alt)
        if key != main and key not in seen and PLAIN.fullmatch(key):
            seen.append(key)
    return "|".join(seen)


def main() -> None:
    gc = geonamescache.GeonamesCache()
    rows = []
    for c in gc.get_cities().values():  # every place GeoNames lists with 15,000 people or more
        cc = c["countrycode"]
        admin = c["admin1code"] if cc == "US" else REGIONS.get(cc, {}).get(c["admin1code"], "")
        rows.append(
            (c["name"], admin, cc, f'{c["latitude"]:.4f}', f'{c["longitude"]:.4f}', c["population"], alternates(c))
        )
    rows.sort(key=lambda r: (-r[5], r[0]))
    text = io.StringIO()
    w = csv.writer(text, lineterminator="\n")
    w.writerow(["name", "admin", "country", "lat", "lon", "population", "alt"])
    w.writerows(rows)
    (OUT / "cities.csv.gz").write_bytes(gzip.compress(text.getvalue().encode("utf-8"), mtime=0))
    countries = sorted((c["iso"], c["name"]) for c in gc.get_countries().values())
    with open(OUT / "countries.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["code", "name"])
        w.writerows(countries)
    print(f"{len(rows)} cities, {len(countries)} countries, {(OUT / 'cities.csv.gz').stat().st_size:,} bytes")


if __name__ == "__main__":
    main()
