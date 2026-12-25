"""Geometry for things above an observer.

Angles are degrees, distances are kilometres, and bearings run clockwise from
true north. Aircraft maths uses a spherical Earth, which is accurate to a
fraction of a percent over the few hundred kilometres a terminal radar shows.
Satellite maths uses the WGS84 ellipsoid.
"""

from __future__ import annotations

import math

EARTH_RADIUS_KM = 6371.0088
WGS84_A_KM = 6378.137
WGS84_F = 1 / 298.257223563
WGS84_E2 = WGS84_F * (2 - WGS84_F)

KM_PER_NM = 1.852
KM_PER_MILE = 1.609344
M_PER_FT = 0.3048


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle (haversine) distance along the ground."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(a)))


def bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Initial compass bearing from point 1 to point 2 (0 = north, 90 = east)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return math.degrees(math.atan2(y, x)) % 360.0


def destination(lat: float, lon: float, bearing: float, dist_km: float) -> tuple[float, float]:
    """Point reached by travelling dist_km from (lat, lon) on a bearing."""
    d = dist_km / EARTH_RADIUS_KM
    b = math.radians(bearing)
    p1, l1 = math.radians(lat), math.radians(lon)
    p2 = math.asin(math.sin(p1) * math.cos(d) + math.cos(p1) * math.sin(d) * math.cos(b))
    l2 = l1 + math.atan2(
        math.sin(b) * math.sin(d) * math.cos(p1),
        math.cos(d) - math.sin(p1) * math.sin(p2),
    )
    return math.degrees(p2), (math.degrees(l2) + 540.0) % 360.0 - 180.0


def elevation_deg(ground_km: float, alt_km: float, observer_alt_km: float = 0.0) -> float:
    """Angle above the horizon of something alt_km up and ground_km away.

    Accounts for the curve of the Earth, so a cruising airliner 400 km away
    comes out below the horizon, as it really is.
    """
    ro = EARTH_RADIUS_KM + observer_alt_km
    rt = EARTH_RADIUS_KM + alt_km
    c = ground_km / EARTH_RADIUS_KM
    horizontal = rt * math.sin(c)
    vertical = rt * math.cos(c) - ro
    if horizontal == 0 and vertical == 0:
        return 0.0
    return math.degrees(math.atan2(vertical, horizontal))


def slant_km(ground_km: float, alt_km: float, observer_alt_km: float = 0.0) -> float:
    """Straight-line distance to something alt_km up and ground_km away."""
    ro = EARTH_RADIUS_KM + observer_alt_km
    rt = EARTH_RADIUS_KM + alt_km
    c = ground_km / EARTH_RADIUS_KM
    return math.sqrt(max(0.0, ro * ro + rt * rt - 2 * ro * rt * math.cos(c)))


def bounding_boxes(lat: float, lon: float, radius_km: float) -> list:
    """One box, or two when the circle crosses the 180° meridian (each with lon_min < lon_max)."""
    dlat = math.degrees(radius_km / EARTH_RADIUS_KM)
    lamin, lamax = max(-90.0, lat - dlat), min(90.0, lat + dlat)
    reach = max(abs(lamin), abs(lamax))  # the box is widest at its poleward edge
    if reach >= 89.0:
        return [(lamin, -180.0, lamax, 180.0)]
    dlon = dlat / math.cos(math.radians(reach))
    if dlon >= 180.0:
        return [(lamin, -180.0, lamax, 180.0)]
    west, east = lon - dlon, lon + dlon
    if west < -180.0:
        return [(lamin, west + 360.0, lamax, 180.0), (lamin, -180.0, lamax, east)]
    if east > 180.0:
        return [(lamin, west, lamax, 180.0), (lamin, -180.0, lamax, east - 360.0)]
    return [(lamin, west, lamax, east)]


def geodetic_to_ecef(lat: float, lon: float, alt_km: float = 0.0) -> tuple[float, float, float]:
    p, l = math.radians(lat), math.radians(lon)
    n = WGS84_A_KM / math.sqrt(1 - WGS84_E2 * math.sin(p) ** 2)
    return (
        (n + alt_km) * math.cos(p) * math.cos(l),
        (n + alt_km) * math.cos(p) * math.sin(l),
        (n * (1 - WGS84_E2) + alt_km) * math.sin(p),
    )


def ecef_to_geodetic(x: float, y: float, z: float) -> tuple[float, float, float]:
    """(lat, lon, alt_km) from Earth-fixed coordinates."""
    lon = math.atan2(y, x)
    r = math.hypot(x, y)
    lat = math.atan2(z, r * (1 - WGS84_E2))
    alt = 0.0
    for _ in range(6):
        n = WGS84_A_KM / math.sqrt(1 - WGS84_E2 * math.sin(lat) ** 2)
        alt = r / max(1e-12, math.cos(lat)) - n if abs(lat) < 1.5 else abs(z) - n * (1 - WGS84_E2)
        lat = math.atan2(z, r * (1 - WGS84_E2 * n / (n + alt)))
    return math.degrees(lat), math.degrees(lon), alt


class Observer:
    """A fixed place on the ground, with its local east/north/up axes cached."""

    def __init__(self, lat: float, lon: float, alt_km: float = 0.0):
        self.lat, self.lon, self.alt_km = lat, lon, alt_km
        self.ecef = geodetic_to_ecef(lat, lon, alt_km)
        p, l = math.radians(lat), math.radians(lon)
        sp, cp, sl, cl = math.sin(p), math.cos(p), math.sin(l), math.cos(l)
        self.east = (-sl, cl, 0.0)
        self.north = (-sp * cl, -sp * sl, cp)
        self.up = (cp * cl, cp * sl, sp)

    def look(self, x: float, y: float, z: float) -> tuple[float, float, float]:
        """(azimuth, elevation, range_km) of an Earth-fixed position."""
        dx, dy, dz = x - self.ecef[0], y - self.ecef[1], z - self.ecef[2]
        e = dx * self.east[0] + dy * self.east[1]
        n = dx * self.north[0] + dy * self.north[1] + dz * self.north[2]
        u = dx * self.up[0] + dy * self.up[1] + dz * self.up[2]
        rng = math.sqrt(dx * dx + dy * dy + dz * dz)
        if rng == 0:
            return 0.0, 90.0, 0.0
        return math.degrees(math.atan2(e, n)) % 360.0, math.degrees(math.asin(max(-1.0, min(1.0, u / rng)))), rng


COMPASS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]


def compass(bearing: float) -> str:
    """16-point compass name for a bearing."""
    return COMPASS[int((bearing % 360.0) / 22.5 + 0.5) % 16]
