"""OpenSky Network, anonymous access. No key needed.

Limits read on 2026-12-04 (https://openskynetwork.github.io/opensky-api/rest.html):
  * anonymous users get 400 credits per day, counted per IP address
  * a bounding box up to 25 square degrees costs 1 credit, up to 100 costs 2,
    up to 400 costs 3, anything larger costs 4
  * data has a 10 second resolution
  * over the limit the API answers 429 with X-Rate-Limit-Retry-After-Seconds

OpenSky has no aircraft type or registration in this endpoint.

Its terms-of-use page could not be read when this was written (it answered
HTTP 403 to automated requests), so whether a public tool may use the
anonymous API is NOT confirmed. This source is optional and off by default,
and no OpenSky data is shipped with the project.
"""

from __future__ import annotations

from overhead.geo import bounding_boxes
from overhead.sources.adsblol import HEX
from overhead.sources.base import Aircraft, PlaneSource, Snapshot, SourceError, _int, clean, finite, get_json


def parse_states(payload) -> list:
    """Turn an OpenSky /states/all payload into Aircraft. Bad records are dropped one by one."""
    if not isinstance(payload, dict):
        return []
    states = payload.get("states")
    stamp = finite(payload.get("time"), 0)
    out = []
    for s in states if isinstance(states, list) else []:
        if not isinstance(s, list) or len(s) < 17:
            continue
        lon, lat = finite(s[5], -180, 180), finite(s[6], -90, 90)
        ident = s[0].strip().lower() if isinstance(s[0], str) else ""
        if lat is None or lon is None or not HEX.fullmatch(ident):
            continue
        on_ground = s[8] is True
        baro_m, geom_m = finite(s[7], -600, 46000), finite(s[13], -600, 46000)
        alt_m = geom_m if geom_m is not None else baro_m
        speed, track, rate = finite(s[9], 0, 2600), finite(s[10], -360, 720), finite(s[11], -500, 500)
        squawk = clean(s[14], 4)
        squawk = squawk if squawk.isdigit() else ""
        out.append(
            Aircraft(
                hex=ident,
                lat=lat,
                lon=lon,
                pos_time=next((v for v in (finite(s[3], 0), finite(s[4], 0), stamp) if v is not None), 0.0),
                callsign=clean(s[1], 10),
                category={2: "A1", 3: "A2", 4: "A3", 5: "A4", 6: "A5", 8: "A7", 9: "B1", 14: "B6"}.get(
                    s[17] if len(s) > 17 and isinstance(s[17], int) else 0, ""
                ),
                alt_km=0.0 if on_ground else (alt_m / 1000.0 if alt_m is not None else None),
                baro_km=None if on_ground or baro_m is None else baro_m / 1000.0,
                geom_km=None if on_ground or geom_m is None else geom_m / 1000.0,
                on_ground=on_ground,
                speed_kmh=speed * 3.6 if speed is not None else None,
                track=track % 360.0 if track is not None else None,
                vrate_ms=rate,
                squawk=squawk,
                emergency=squawk in ("7500", "7600", "7700"),
            )
        )
    return out


class OpenSky(PlaneSource):
    name = "opensky"
    title = "OpenSky Network"
    attribution = "Plane data: The OpenSky Network, https://opensky-network.org"
    credit = "Planes: The OpenSky Network"
    default_interval = 45.0  # 400 credits/day anonymous, and a wide view costs 2 or more per request
    min_interval = 10.0
    max_radius_km = 460.0
    base_url = "https://opensky-network.org/api"

    def fetch(self, lat: float, lon: float, radius_km: float) -> Snapshot:
        # a view that straddles the 180° meridian needs two boxes, so two requests
        seen, when, left = {}, 0.0, None
        for lamin, lomin, lamax, lomax in bounding_boxes(round(lat, 2), round(lon, 2), radius_km):
            url = f"{self.base_url}/states/all?lamin={lamin:.2f}&lomin={lomin:.2f}&lamax={lamax:.2f}&lomax={lomax:.2f}"
            payload, headers = get_json(url)
            if not isinstance(payload, dict):
                raise SourceError("OpenSky sent data in a shape this version of overhead doesn't understand.")
            for ac in parse_states(payload):
                seen[ac.hex] = ac
            when = finite(payload.get("time"), 0) or when
            left = _int(headers.get("x-rate-limit-remaining"))
        return Snapshot(aircraft=list(seen.values()), time=when, requests_left=left, reset_seconds=None)
