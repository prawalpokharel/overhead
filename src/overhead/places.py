"""Turn what the user typed into a latitude and longitude, entirely offline.

Place names are looked up in a city table bundled with the package (from
GeoNames). Nothing typed here is ever sent over the network.
"""

from __future__ import annotations

import csv
import difflib
import gzip
import io
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources


class PlaceError(ValueError):
    """The place could not be understood. The message is written for end users."""


@dataclass(frozen=True)
class Place:
    name: str
    lat: float
    lon: float


US_STATES = {
    "alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR", "california": "CA", "colorado": "CO",
    "connecticut": "CT", "delaware": "DE", "florida": "FL", "georgia": "GA", "hawaii": "HI", "idaho": "ID",
    "illinois": "IL", "indiana": "IN", "iowa": "IA", "kansas": "KS", "kentucky": "KY", "louisiana": "LA",
    "maine": "ME", "maryland": "MD", "massachusetts": "MA", "michigan": "MI", "minnesota": "MN",
    "mississippi": "MS", "missouri": "MO", "montana": "MT", "nebraska": "NE", "nevada": "NV",
    "new hampshire": "NH", "new jersey": "NJ", "new mexico": "NM", "new york": "NY", "north carolina": "NC",
    "north dakota": "ND", "ohio": "OH", "oklahoma": "OK", "oregon": "OR", "pennsylvania": "PA",
    "rhode island": "RI", "south carolina": "SC", "south dakota": "SD", "tennessee": "TN", "texas": "TX",
    "utah": "UT", "vermont": "VT", "virginia": "VA", "washington": "WA", "west virginia": "WV",
    "wisconsin": "WI", "wyoming": "WY", "district of columbia": "DC",
}

ALIASES = {
    "nyc": "new york city", "new york": "new york city", "la": "los angeles", "sf": "san francisco",
    "dc": "washington", "washington dc": "washington", "washington d.c.": "washington", "vegas": "las vegas",
    "philly": "philadelphia", "saint louis": "st. louis", "st louis": "st. louis", "bombay": "mumbai",
    "bangalore": "bengaluru", "saigon": "ho chi minh city", "peking": "beijing",
}

COUNTRY_ALIASES = {
    "usa": "US", "u.s.": "US", "u.s.a.": "US", "america": "US", "united states of america": "US",
    "uk": "GB", "u.k.": "GB", "england": "GB", "scotland": "GB", "wales": "GB", "britain": "GB",
    "great britain": "GB", "uae": "AE", "korea": "KR", "russia": "RU", "holland": "NL",
}


REGIONS = {
    "ontario": "ON", "quebec": "QC", "british columbia": "BC", "alberta": "AB", "manitoba": "MB",
    "saskatchewan": "SK", "nova scotia": "NS", "new brunswick": "NB", "newfoundland": "NL",
    "newfoundland and labrador": "NL", "prince edward island": "PE", "yukon": "YT", "nunavut": "NU",
    "northwest territories": "NT", "new south wales": "NSW", "victoria": "VIC", "queensland": "QLD",
    "south australia": "SA", "western australia": "WA", "tasmania": "TAS", "northern territory": "NT",
    "australian capital territory": "ACT",
}
REGIONS.update(US_STATES)

# letters that Unicode does not split into "plain letter + accent"
_FOLD = str.maketrans({"ø": "o", "Ø": "O", "æ": "ae", "Æ": "AE", "œ": "oe", "ß": "ss", "đ": "d", "Đ": "D", "ł": "l", "Ł": "L", "ı": "i", "þ": "th", "ð": "d"})


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.translate(_FOLD))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", text.casefold().strip())


@lru_cache(maxsize=1)
def _table():
    data = resources.files("overhead") / "data"
    cities: dict[str, list[tuple]] = {}
    other: dict[str, list[tuple]] = {}  # alternate spellings of big cities
    with (data / "cities.csv.gz").open("rb") as f:
        text = gzip.decompress(f.read()).decode("utf-8")
    for row in csv.DictReader(io.StringIO(text)):  # the file is sorted by population, biggest first
        entry = (row["name"], row["admin"], row["country"], float(row["lat"]), float(row["lon"]))
        cities.setdefault(_norm(row["name"]), []).append(entry)
        for alt in row["alt"].split("|") if row["alt"] else ():
            other.setdefault(alt, []).append(entry)
    countries: dict[str, str] = dict(COUNTRY_ALIASES)
    names: dict[str, str] = {}
    with (data / "countries.csv").open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            countries[_norm(row["name"])] = row["code"]
            names[row["code"]] = row["name"]
    return cities, other, countries, names


_ADMIN_CODES = set(REGIONS.values())

_COORD = re.compile(r"^\s*([+-]?\d+(?:\.\d+)?)\s*°?\s*([NSns])?\s*[, ]\s*([+-]?\d+(?:\.\d+)?)\s*°?\s*([EWew])?\s*$")


def parse_coordinates(text: str) -> Place | None:
    """Parse "30.27,-97.74" or "30.27N 97.74W". Returns None when it is not coordinates."""
    m = _COORD.match(text)
    if not m:
        return None
    lat, lon = float(m.group(1)), float(m.group(3))
    if m.group(2) and m.group(2).lower() == "s":
        lat = -abs(lat)
    if m.group(4) and m.group(4).lower() == "w":
        lon = -abs(lon)
    if not -90 <= lat <= 90:
        raise PlaceError(f"Latitude {lat} is out of range. It must be between -90 and 90 (latitude comes first, then longitude).")
    if not -180 <= lon <= 180:
        raise PlaceError(f"Longitude {lon} is out of range. It must be between -180 and 180.")
    return Place(f"{abs(lat):.2f}°{'N' if lat >= 0 else 'S'} {abs(lon):.2f}°{'E' if lon >= 0 else 'W'}", lat, lon)


def _label(entry: tuple, country_names: dict[str, str]) -> str:
    name, admin, country = entry[0], entry[1], entry[2]
    if admin:
        return f"{name}, {admin}"
    return f"{name}, {country_names.get(country, country)}"


def resolve(text: str) -> Place:
    """Resolve coordinates or a city name such as "Austin, TX" or "Paris, France"."""
    if not text or not text.strip():
        raise PlaceError('Tell me where you are, for example:  overhead "Austin, TX"   or   overhead 30.27,-97.74')
    coords = parse_coordinates(text)
    if coords:
        return coords
    cities, other, countries, country_names = _table()
    parts = [_norm(p) for p in text.split(",") if p.strip()]
    city = ALIASES.get(parts[0], parts[0])
    qualifier = parts[1] if len(parts) > 1 else None

    def find(name: str) -> list:
        name = ALIASES.get(name, name)
        return cities.get(name) or other.get(name) or []

    matches = find(city)
    if not matches and qualifier is None and " " in city:
        # "austin tx" or "paris france" typed without the comma: try the last word or two as the region
        words = city.split(" ")
        for cut in (1, 2):
            head, tail = " ".join(words[:-cut]), " ".join(words[-cut:])
            if head and find(head) and (tail.upper() in _ADMIN_CODES or tail in REGIONS or tail in countries):
                matches, qualifier, city = find(head), tail, head
                break
    if matches and qualifier:
        # exact names first, then other spellings, so "Paris, TX" is not lost behind Paris, France
        key = ALIASES.get(city, city)
        pool = cities.get(key, []) + other.get(key, [])
        wanted = {qualifier.upper(), REGIONS.get(qualifier, ""), countries.get(qualifier, "")} - {""}
        narrowed = [m for m in pool if m[1] in wanted or m[2] in wanted]
        if not narrowed:
            where = text.split(",")[1].strip() if "," in text else qualifier
            options = ", ".join(_label(m, country_names) for m in pool[:4])
            raise PlaceError(
                f'I couldn\'t find a "{pool[0][0]}" in "{where}". The ones I know are: {options}.\n'
                "The built-in list has towns of 15,000 people or more. For anywhere else, coordinates always work:\n"
                "  overhead 30.27,-97.74"
            )
        matches = narrowed
    if matches:
        best = matches[0]
        return Place(_label(best, country_names), best[3], best[4])
    close = difflib.get_close_matches(city, list(cities.keys()), n=3, cutoff=0.75)
    hint = ""
    if close:
        hint = " Did you mean " + " or ".join(f'"{_label(cities[c][0], country_names)}"' for c in close) + "?"
    raise PlaceError(
        f'I don\'t know a place called "{text.strip()}".{hint}\n'
        "The built-in list has about 34,000 towns and cities (15,000 people or more). Coordinates always work:\n"
        "  overhead 30.27,-97.74\n"
        "(To find yours, right-click your home in any maps app and copy the two numbers.)"
    )
