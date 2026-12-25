"""Small astronomy helpers: sidereal time, the Sun, and Earth's shadow."""

from __future__ import annotations

import math

from overhead.geo import WGS84_A_KM, Observer

AU_KM = 149597870.7
UNIX_EPOCH_JD = 2440587.5


def julian_date(unix_time: float) -> tuple[float, float]:
    """Split Julian date (whole part, fraction) for a Unix timestamp (UTC)."""
    days = unix_time / 86400.0
    whole = math.floor(days)
    return UNIX_EPOCH_JD + whole, days - whole


def gmst_rad(unix_time: float) -> float:
    """Greenwich mean sidereal time (IAU 1982), in radians."""
    jd, fr = julian_date(unix_time)
    t = ((jd - 2451545.0) + fr) / 36525.0
    sec = 67310.54841 + (876600.0 * 3600 + 8640184.812866) * t + 0.093104 * t * t - 6.2e-6 * t**3
    return math.radians((sec % 86400.0) / 240.0) % (2 * math.pi)


def teme_to_ecef(pos: tuple[float, float, float], unix_time: float) -> tuple[float, float, float]:
    """Rotate an SGP4 (TEME) position into Earth-fixed axes.

    Polar motion is ignored. It moves the answer by metres, far below one
    terminal character.
    """
    g = gmst_rad(unix_time)
    c, s = math.cos(g), math.sin(g)
    x, y, z = pos
    return (c * x + s * y, -s * x + c * y, z)


def sun_eci_km(unix_time: float) -> tuple[float, float, float]:
    """Sun position in Earth-centred inertial axes (low-precision almanac, ~0.01 deg)."""
    jd, fr = julian_date(unix_time)
    n = (jd - 2451545.0) + fr
    mean_lon = math.radians((280.460 + 0.9856474 * n) % 360.0)
    g = math.radians((357.528 + 0.9856003 * n) % 360.0)
    lam = mean_lon + math.radians(1.915) * math.sin(g) + math.radians(0.020) * math.sin(2 * g)
    eps = math.radians(23.439 - 0.0000004 * n)
    r = (1.00014 - 0.01671 * math.cos(g) - 0.00014 * math.cos(2 * g)) * AU_KM
    return (r * math.cos(lam), r * math.cos(eps) * math.sin(lam), r * math.sin(eps) * math.sin(lam))


def sun_altitude_deg(observer: Observer, unix_time: float) -> float:
    """How far the Sun is above (+) or below (-) the observer's horizon."""
    sun = teme_to_ecef(sun_eci_km(unix_time), unix_time)
    return observer.look(*sun)[1]


def is_sunlit(pos_eci: tuple[float, float, float], sun_eci: tuple[float, float, float]) -> bool:
    """True when a satellite is outside Earth's shadow (cylinder model)."""
    sx, sy, sz = sun_eci
    sn = math.sqrt(sx * sx + sy * sy + sz * sz)
    ux, uy, uz = sx / sn, sy / sn, sz / sn
    x, y, z = pos_eci
    along = x * ux + y * uy + z * uz
    if along >= 0:
        return True
    px, py, pz = x - along * ux, y - along * uy, z - along * uz
    return px * px + py * py + pz * pz > WGS84_A_KM**2
