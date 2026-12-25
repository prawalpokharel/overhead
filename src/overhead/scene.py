"""Builds the list of things in the sky from raw planes and satellites."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional

from overhead import geo
from overhead.astro import sun_altitude_deg, sun_eci_km
from overhead.satellites import ISS_ID, Pass, above_horizon, locate

STATION_IDS = {ISS_ID, 48274}  # the ISS and Tiangong's core module. Other craft in the group are visitors or cubesats

PLANE, ISS, STATION, SAT, STARLINK = "plane", "iss", "station", "satellite", "starlink"
MAX_COAST_SECONDS = 60.0  # how long to keep gliding a plane along its last known course
STALE_SECONDS = 60.0  # older than this means an update was missed: the plane is marked as estimated
DROP_FACTOR = 2.0  # positions older than coast time x this are not shown at all


@dataclass
class SkyObject:
    id: str
    kind: str
    name: str
    az: float
    el: float
    ground_km: float  # distance along the ground to the point beneath it
    slant_km: float  # straight-line distance to it
    alt_km: Optional[float]
    lat: float
    lon: float
    speed_kmh: Optional[float] = None
    track: Optional[float] = None
    info: dict = field(default_factory=dict)

    @property
    def is_plane(self) -> bool:
        return self.kind == PLANE


@dataclass
class Scene:
    time: float
    objects: list  # planes and named satellites, nearest first
    starlink_dots: list  # (az, el) for every Starlink above the horizon
    starlink_count: Optional[int]
    dark_sky: bool
    iss_visible_pass: Optional[Pass] = None
    iss_any_pass: Optional[Pass] = None
    iss_status: str = "ok"  # ok, loading, off (satellites disabled), no_data, never (does not rise here)

    def planes(self) -> list:
        return [o for o in self.objects if o.kind == PLANE]

    def satellites(self) -> list:
        return [o for o in self.objects if o.kind != PLANE]


def plane_objects(
    aircraft: list,
    observer: geo.Observer,
    now: float,
    max_km: float,
    coast_seconds: float = MAX_COAST_SECONDS,
    stale_seconds: Optional[float] = STALE_SECONDS,
) -> list:
    """Planes within max_km, moved forward along their course to `now`.

    A record that cannot be placed (a number the maths rejects) is skipped, so
    one bad aircraft never takes the others down with it.
    """
    out = []
    for ac in aircraft:
        try:
            obj = _plane_object(ac, observer, now, max_km, coast_seconds, stale_seconds)
        except (ValueError, OverflowError, ZeroDivisionError, TypeError):
            continue
        if obj is not None:
            out.append(obj)
    return out


def _plane_object(ac, observer, now, max_km, coast_seconds, stale_seconds) -> Optional[SkyObject]:
    if True:
        lat, lon = ac.lat, ac.lon
        age = now - ac.pos_time
        if age > coast_seconds * DROP_FACTOR or age < -300:
            return None
        coast = max(0.0, min(age, coast_seconds))
        if coast and ac.speed_kmh and ac.track is not None and not ac.on_ground:
            lat, lon = geo.destination(lat, lon, ac.track, ac.speed_kmh * coast / 3600.0)
        ground = geo.distance_km(observer.lat, observer.lon, lat, lon)
        if not math.isfinite(ground) or ground > max_km:
            return None
        alt, landed = ac.alt_km, ac.on_ground
        if alt is not None and ac.vrate_ms and not ac.on_ground:
            alt = alt + ac.vrate_ms * coast / 1000.0
            if alt <= 0.0:  # it has landed since the last update
                alt, landed = 0.0, True
        drift = (alt - ac.alt_km) if alt is not None and ac.alt_km is not None else 0.0
        if landed:
            shown, kind = 0.0, ""
        elif ac.baro_km is not None:
            shown, kind = max(0.0, ac.baro_km + drift), "barometric"
        elif ac.geom_km is not None:
            shown, kind = max(0.0, ac.geom_km + drift), "GPS"
        else:
            shown, kind = alt, ""
        other = max(0.0, ac.geom_km + drift) if kind == "barometric" and ac.geom_km is not None else None
        h = alt or 0.0
        return (
            SkyObject(
                id=f"plane:{ac.hex}",
                kind=PLANE,
                name=ac.callsign or ac.registration or ac.hex.upper(),
                az=geo.bearing_deg(observer.lat, observer.lon, lat, lon),
                el=geo.elevation_deg(ground, h, observer.alt_km),
                ground_km=ground,
                slant_km=geo.slant_km(ground, h, observer.alt_km),
                alt_km=alt,
                lat=lat,
                lon=lon,
                speed_kmh=ac.speed_kmh,
                track=ac.track,
                info={
                    "hex": ac.hex,
                    "callsign": ac.callsign,
                    "registration": ac.registration,
                    "type": ac.type_code,
                    "category": ac.category,
                    "vrate_ms": ac.vrate_ms,
                    "squawk": ac.squawk,
                    "on_ground": landed,
                    "emergency": ac.emergency,
                    "age": max(0.0, age) if stale_seconds is not None else None,  # a replay has no age
                    "stale": stale_seconds is not None and age > stale_seconds,
                    "shown_alt_km": shown,
                    "alt_kind": kind,
                    "gps_alt_km": other,
                },
            )
        )


def satellite_objects(sats: list, observer: geo.Observer, now: float, dark_sky: bool) -> list:
    """Named satellites above the horizon. Craft docked to a station are folded into it."""
    sun = sun_eci_km(now)
    out, station_spots = [], []
    for sat in sorted(sats, key=lambda s: (s.norad_id != ISS_ID, s.group != "stations", s.norad_id)):
        pos = locate(sat, observer, now, sun)
        if pos is None or pos.el <= 0:
            continue
        if any(abs(pos.az - a) < 0.5 and abs(pos.el - e) < 0.5 and abs(pos.range_km - r) < 30 for a, e, r in station_spots):
            continue  # a docked capsule or another module of the same station
        if sat.norad_id == ISS_ID:
            kind = ISS
        elif sat.norad_id in STATION_IDS or sat.name.startswith(("ISS (", "CSS (")):
            kind = STATION
        else:
            kind = SAT
        if sat.group == "stations":
            station_spots.append((pos.az, pos.el, pos.range_km))
        ground = geo.distance_km(observer.lat, observer.lon, pos.lat, pos.lon)
        out.append(
            SkyObject(
                id=f"sat:{sat.norad_id}",
                kind=kind,
                name="ISS" if kind == ISS else _clean(sat.name),
                az=pos.az,
                el=pos.el,
                ground_km=ground,
                slant_km=pos.range_km,
                alt_km=pos.alt_km,
                lat=pos.lat,
                lon=pos.lon,
                speed_kmh=pos.speed_kmh,
                info={
                    "norad": sat.norad_id,
                    "sunlit": pos.sunlit,
                    "naked_eye": pos.sunlit and dark_sky,
                    "full_name": sat.name,
                    "what": "bright satellite" if sat.group != "stations" else "spacecraft or small satellite near a station",
                },
            )
        )
    return out


def _clean(name: str) -> str:
    name = name.strip()
    for a, b in ((" (ZARYA)", ""), ("CSS (TIANHE)", "Tiangong"), (" DEB", " debris"), (" R/B", " rocket")):
        name = name.replace(a, b)
    return name


def build_scene(
    aircraft: list,
    named_sats: list,
    starlinks: list,
    observer: geo.Observer,
    now: float,
    max_km: float,
    with_starlink: bool = True,
    coast_seconds: float = MAX_COAST_SECONDS,
    stale_seconds: Optional[float] = STALE_SECONDS,
) -> Scene:
    dark = sun_altitude_deg(observer, now) < -6.0
    objects = plane_objects(aircraft, observer, now, max_km, coast_seconds, stale_seconds) + satellite_objects(named_sats, observer, now, dark)
    objects.sort(key=lambda o: o.slant_km)
    dots, count = [], None
    if starlinks and with_starlink:
        dots = [(az, el) for _, az, el in above_horizon(starlinks, observer, now)]
        count = len(dots)
    return Scene(time=now, objects=objects, starlink_dots=dots, starlink_count=count, dark_sky=dark)
