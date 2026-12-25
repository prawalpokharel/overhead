"""adsb.lol: community-fed, unfiltered ADS-B data. No key needed.

Terms read on 2026-12-04 (https://www.adsb.lol/docs/open-data/api/):
  * keyless use is limited to 500 requests per day per IP address
  * over the limit the API answers 429 with a Retry-After header
  * data is licensed under the Open Database License (ODbL) 1.0

The response format is the readsb / ADSBExchange v2 JSON that several
community aggregators share, so parse_readsb() is reusable for them.
"""

from __future__ import annotations

import re

from overhead.geo import KM_PER_NM, M_PER_FT
from overhead.sources.base import Aircraft, PlaneSource, Snapshot, SourceError, _int, _seconds, clean, finite, get_json


HEX = re.compile(r"~?[0-9a-f]{6}")


def _num(value):
    return finite(value)


def parse_readsb(payload) -> list:
    """Turn a readsb v2 JSON payload into Aircraft.

    Every record is checked on its own. One with no position, an impossible
    number (NaN, infinity, latitude 400) or a malformed id is dropped, and the
    rest are kept. Text fields are stripped of control characters.
    """
    if not isinstance(payload, dict):
        return []
    now = (finite(payload.get("now"), 0) or 0.0) / 1000.0
    entries = payload.get("ac")
    out = []
    for ac in entries if isinstance(entries, list) else []:
        if not isinstance(ac, dict):
            continue
        lat, lon = finite(ac.get("lat"), -90, 90), finite(ac.get("lon"), -180, 180)
        ident = ac.get("hex").strip().lower() if isinstance(ac.get("hex"), str) else ""
        if lat is None or lon is None or not HEX.fullmatch(ident):
            continue
        baro = ac.get("alt_baro")
        on_ground = baro == "ground"
        baro_ft, geom_ft = finite(baro, -2000, 150000), finite(ac.get("alt_geom"), -2000, 150000)
        baro_km = baro_ft * M_PER_FT / 1000.0 if baro_ft is not None else None
        geom_km = geom_ft * M_PER_FT / 1000.0 if geom_ft is not None else None
        alt_km = 0.0 if on_ground else (geom_km if geom_km is not None else baro_km)
        gs = finite(ac.get("gs"), 0, 5000)
        rate = finite(ac.get("baro_rate"), -100000, 100000)
        if rate is None:
            rate = finite(ac.get("geom_rate"), -100000, 100000)
        track = finite(ac.get("track"), -360, 720)
        if track is None:
            track = finite(ac.get("true_heading"), -360, 720)
        squawk = clean(ac.get("squawk"), 4)
        squawk = squawk if squawk.isdigit() else ""
        emergency = clean(ac.get("emergency"), 12) not in ("", "none") or squawk in ("7500", "7600", "7700")
        out.append(
            Aircraft(
                hex=ident,  # a leading ~ marks a non-ICAO address and is kept, so ids cannot collide
                lat=lat,
                lon=lon,
                pos_time=now - (finite(ac.get("seen_pos"), 0, 86400) or 0.0),
                callsign=clean(ac.get("flight"), 10),
                registration=clean(ac.get("r"), 12),
                type_code=clean(ac.get("t"), 6),
                category=clean(ac.get("category"), 3),
                alt_km=alt_km,
                baro_km=None if on_ground else baro_km,
                geom_km=None if on_ground else geom_km,
                on_ground=on_ground,
                speed_kmh=gs * KM_PER_NM if gs is not None else None,
                track=track % 360.0 if track is not None else None,
                vrate_ms=rate * M_PER_FT / 60.0 if rate is not None else None,
                squawk=squawk,
                emergency=bool(emergency),
            )
        )
    return out


class AdsbLol(PlaneSource):
    name = "adsb.lol"
    title = "adsb.lol"
    attribution = "Plane data © adsb.lol contributors, ODbL 1.0"
    credit = "Planes © adsb.lol contributors, ODbL"
    default_interval = 30.0  # 500 requests/day keyless: 30 s gives a bit over 4 hours of viewing a day
    min_interval = 10.0
    max_radius_km = 250 * KM_PER_NM
    base_url = "https://api.adsb.lol/v2"

    def fetch(self, lat: float, lon: float, radius_km: float) -> Snapshot:
        radius_nm = max(1, min(250, round(radius_km / KM_PER_NM)))
        payload, headers = get_json(f"{self.base_url}/point/{lat:.2f}/{lon:.2f}/{radius_nm}")
        if not isinstance(payload, dict) or not isinstance(payload.get("ac", []), (list, type(None))):
            raise SourceError("adsb.lol sent data in a shape this version of overhead doesn't understand.")
        now = (_num(payload.get("now")) or 0.0) / 1000.0
        return Snapshot(
            aircraft=parse_readsb(payload),
            time=now,
            requests_left=_int(headers.get("x-ratelimit-remaining")),
            reset_seconds=_seconds(headers.get("x-ratelimit-reset")),
        )
