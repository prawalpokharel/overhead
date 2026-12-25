import math

import pytest

from overhead import geo
from overhead.astro import gmst_rad, is_sunlit, sun_altitude_deg, sun_eci_km

LONDON = (51.5074, -0.1278)
PARIS = (48.8566, 2.3522)


def test_distance_london_paris():
    assert geo.distance_km(*LONDON, *PARIS) == pytest.approx(343.5, abs=1.0)


def test_distance_one_degree_on_equator():
    assert geo.distance_km(0, 0, 0, 1) == pytest.approx(111.195, abs=0.01)


def test_distance_is_zero_to_itself_and_symmetric():
    assert geo.distance_km(*LONDON, *LONDON) == 0
    assert geo.distance_km(*LONDON, *PARIS) == pytest.approx(geo.distance_km(*PARIS, *LONDON))


@pytest.mark.parametrize(
    "target, expected",
    [((1, 0), 0.0), ((0, 1), 90.0), ((-1, 0), 180.0), ((0, -1), 270.0)],
)
def test_bearing_cardinal_points(target, expected):
    assert geo.bearing_deg(0, 0, *target) == pytest.approx(expected, abs=1e-6)


def test_bearing_london_to_paris_is_south_east():
    assert geo.bearing_deg(*LONDON, *PARIS) == pytest.approx(148.1, abs=0.5)
    assert geo.compass(geo.bearing_deg(*LONDON, *PARIS)) == "SSE"


def test_destination_round_trip():
    lat, lon = geo.destination(*LONDON, 148.1, 343.5)
    assert geo.distance_km(lat, lon, *PARIS) < 2.0
    assert geo.distance_km(*LONDON, lat, lon) == pytest.approx(343.5, abs=0.01)


def test_elevation_straight_up_and_level():
    assert geo.elevation_deg(0, 10) == pytest.approx(90.0)
    assert geo.elevation_deg(10, 0) == pytest.approx(-0.045, abs=0.01)  # the ground curves away


def test_elevation_close_plane_is_near_flat_earth_answer():
    # 10 km up and 10 km away is almost exactly 45 degrees
    assert geo.elevation_deg(10, 10) == pytest.approx(45.0, abs=0.1)


def test_far_airliner_is_below_the_horizon():
    assert geo.elevation_deg(450, 11) < 0
    assert geo.elevation_deg(100, 11) == pytest.approx(5.8, abs=0.2)


def test_slant_range():
    assert geo.slant_km(0, 11) == pytest.approx(11.0)
    assert geo.slant_km(30, 40) == pytest.approx(50.0, abs=0.2)


def _inside(boxes, lat, lon):
    return any(a <= lat <= c and b <= lon <= d for a, b, c, d in boxes)


@pytest.mark.parametrize("centre", [LONDON, (-18.14, 178.43), (-13.8, -171.8), (64.1, -21.9), (0.0, 179.99)])
def test_bounding_boxes_contain_the_whole_circle(centre):
    boxes = geo.bounding_boxes(*centre, 300)
    assert all(lomin < lomax and -180 <= lomin and lomax <= 180 for _, lomin, _, lomax in boxes)
    for bearing in range(0, 360, 10):
        assert _inside(boxes, *geo.destination(*centre, bearing, 299.0))


def test_bounding_boxes_split_at_the_antimeridian_only():
    assert len(geo.bounding_boxes(*LONDON, 300)) == 1
    west_half, east_half = geo.bounding_boxes(-18.14, 178.43, 300)  # Suva, Fiji
    assert west_half[3] == 180.0 and east_half[1] == -180.0
    assert west_half[1] < 178.43 and -180 < east_half[3] < -175
    assert geo.bounding_boxes(89.5, 0, 300) == [(pytest.approx(86.80, abs=0.01), -180.0, 90.0, 180.0)]


def test_ecef_round_trip():
    x, y, z = geo.geodetic_to_ecef(30.27, -97.74, 420.0)
    lat, lon, alt = geo.ecef_to_geodetic(x, y, z)
    assert (lat, lon, alt) == pytest.approx((30.27, -97.74, 420.0), abs=1e-6)


def test_observer_look_straight_up_and_north():
    here = geo.Observer(30.27, -97.74)
    az, el, rng = here.look(*geo.geodetic_to_ecef(30.27, -97.74, 400.0))
    assert el == pytest.approx(90.0, abs=1e-6) and rng == pytest.approx(400.0, abs=1e-6)
    az, el, rng = here.look(*geo.geodetic_to_ecef(31.27, -97.74, 10.0))
    assert az == pytest.approx(0.0, abs=0.01) or az == pytest.approx(360.0, abs=0.01)
    # the ellipsoid and sphere models agree on a plane 111 km north at 10 km
    assert el == pytest.approx(geo.elevation_deg(geo.distance_km(30.27, -97.74, 31.27, -97.74), 10.0), abs=0.05)


def test_compass_names():
    assert [geo.compass(b) for b in (0, 44, 90, 180, 270, 359)] == ["N", "NE", "E", "S", "W", "N"]


def test_gmst_at_j2000():
    # 2000-01-01 12:00 UT: GMST is 18h 41m 50.548s
    expected = (18 + 41 / 60 + 50.548 / 3600) * 15
    assert math.degrees(gmst_rad(946728000.0)) == pytest.approx(expected, abs=0.001)


def test_sun_is_high_at_noon_and_down_at_midnight():
    greenwich = geo.Observer(51.48, 0.0)
    noon_midsummer = 1782043200.0  # 2026-06-21 12:00 UTC
    assert sun_altitude_deg(greenwich, noon_midsummer) == pytest.approx(90 - 51.48 + 23.44, abs=0.3)
    assert sun_altitude_deg(greenwich, noon_midsummer + 12 * 3600) < -10


def test_shadow_model():
    sun = sun_eci_km(1782043200.0)
    norm = math.sqrt(sum(c * c for c in sun))
    toward = tuple(c / norm * 6800 for c in sun)
    away = tuple(-c for c in toward)
    assert is_sunlit(toward, sun)
    assert not is_sunlit(away, sun)


def test_look_straight_up_survives_rounding():
    # u / range can come out a hair over 1 for something exactly overhead
    here = geo.Observer(51.23, 60.9)
    for alt in (0.001, 419.123456789, 35786.0):
        az, el, rng = here.look(*geo.geodetic_to_ecef(51.23, 60.9, alt))
        assert el == pytest.approx(90.0, abs=1e-4) and rng == pytest.approx(alt, rel=1e-6)
