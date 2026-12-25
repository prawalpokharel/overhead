import math
import os
import time

import pytest
from sgp4.api import Satrec

from overhead import geo, satellites
from overhead.astro import teme_to_ecef
from overhead.satellites import Satellite, find_iss, load_group, locate, next_passes, parse_omm_csv, propagate
from overhead.sources.base import SourceError

# The worked example from the sgp4 library's documentation: an ISS element set
# and the position it must give at Julian date 2458827.362605.
ISS_L1 = "1 25544U 98067A   19343.69339541  .00001764  00000-0  38792-4 0  9991"
ISS_L2 = "2 25544  51.6439 211.2001 0007417  17.6667  85.6398 15.50103472202482"
KNOWN_UNIX = (2458827 - 2440587.5 + 0.362605) * 86400.0
KNOWN_TEME_KM = (-6102.44, -986.33, -2820.31)


def known_iss():
    return Satellite("ISS (ZARYA)", 25544, "stations", Satrec.twoline2rv(ISS_L1, ISS_L2))


def test_iss_matches_published_position():
    pos, vel = propagate(known_iss(), KNOWN_UNIX)
    assert pos == pytest.approx(KNOWN_TEME_KM, abs=0.05)
    assert math.sqrt(sum(v * v for v in vel)) == pytest.approx(7.66, abs=0.02)  # km/s


def test_iss_ground_position_is_physical():
    sat = known_iss()
    pos, _ = propagate(sat, KNOWN_UNIX)
    lat, lon, alt = geo.ecef_to_geodetic(*teme_to_ecef(pos, KNOWN_UNIX))
    assert 400 < alt < 440
    assert lat == pytest.approx(-24.7, abs=0.3)  # from the known z: asin(-2820/6794), plus flattening
    # someone standing right under it sees it straight up, at a distance equal to its height
    under = locate(sat, geo.Observer(lat, lon), KNOWN_UNIX)
    assert under.el == pytest.approx(90.0, abs=0.01)
    assert under.range_km == pytest.approx(alt, abs=0.01)
    assert under.speed_kmh == pytest.approx(27600, rel=0.01)


def test_iss_never_strays_past_its_inclination():
    sat = known_iss()
    for minute in range(0, 180, 3):
        t = KNOWN_UNIX + minute * 60
        lat, _, alt = geo.ecef_to_geodetic(*teme_to_ecef(propagate(sat, t)[0], t))
        assert abs(lat) <= 51.9 and 395 < alt < 445


def test_omm_csv_agrees_with_tle_recorded_at_the_same_time(fixture_text):
    from_csv = find_iss(parse_omm_csv(fixture_text("stations.csv"), "stations"))
    lines = fixture_text("stations.tle").splitlines()
    from_tle = Satellite("ISS", 25544, "stations", Satrec.twoline2rv(lines[1], lines[2]))
    t = 1796365563.0
    a, b = propagate(from_csv, t)[0], propagate(from_tle, t)[0]
    assert math.dist(a, b) < 0.5


def test_parse_omm_csv(fixture_text):
    sats = parse_omm_csv(fixture_text("stations.csv"), "stations")
    assert len(sats) == 18
    assert find_iss(sats).name == "ISS (ZARYA)"
    assert parse_omm_csv("OBJECT_NAME,NORAD_CAT_ID\nBROKEN,1\n", "x") == []


def test_passes_rise_peak_set_in_order(fixture_text):
    iss = find_iss(parse_omm_csv(fixture_text("stations.csv"), "stations"))
    here = geo.Observer(30.27, -97.74)
    start = 1796365563.0
    passes = next_passes(iss, here, start, days=3)
    assert 6 <= len(passes) <= 20
    for p in passes:
        assert p.rise < p.peak < p.set
        assert 120 < p.set - p.rise < 720
        assert 10 <= p.max_el <= 90
        assert locate(iss, here, p.peak).el == pytest.approx(p.max_el, abs=0.5)
        assert abs(locate(iss, here, p.rise).el) < 0.2
    assert passes == sorted(passes, key=lambda p: p.rise)


def test_fresh_cache_is_used_without_downloading(fixture_text):
    folder = satellites.cache_dir()
    folder.mkdir(parents=True)
    (folder / "stations.csv").write_text(fixture_text("stations.csv"))

    def no_network(url, **kw):
        raise AssertionError("should not download while the cache is fresh")

    sats, note = load_group("stations", fetch=no_network)
    assert len(sats) == 18 and note == ""


def test_download_is_cached_and_never_follows_redirects(fixture_text):
    calls = []

    def fetch(url, timeout=0, follow_redirects=True):
        calls.append((url, follow_redirects))
        return fixture_text("stations.csv").encode(), {}

    assert len(load_group("stations", fetch=fetch)[0]) == 18
    assert len(load_group("stations", fetch=fetch)[0]) == 18
    assert len(calls) == 1 and "GROUP=stations" in calls[0][0] and "FORMAT=csv" in calls[0][0]
    assert calls[0][1] is False


def _age_cache(fixture_text, days):
    folder = satellites.cache_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "stations.csv"
    path.write_text(fixture_text("stations.csv"))
    old = time.time() - days * 86400
    os.utime(path, (old, old))


def test_offline_start_does_not_block_the_next_online_run(fixture_text):
    """No connection must not set any back-off."""

    def offline(url, **kw):
        raise SourceError("Couldn't reach celestrak.org. Check your internet connection.", offline=True)

    sats, note = load_group("stations", fetch=offline)
    assert sats == [] and "Couldn't reach celestrak.org, so" in note and "no saved orbits" in note
    assert satellites.stopped() is None
    assert list(satellites.cache_dir().glob("*")) == [] if satellites.cache_dir().exists() else True

    def online(url, **kw):
        return fixture_text("stations.csv").encode(), {}

    sats, note = load_group("stations", fetch=online)  # the very next run works
    assert len(sats) == 18 and note == ""


def test_offline_with_old_cache_keeps_showing_saved_orbits(fixture_text):
    _age_cache(fixture_text, 3)

    def offline(url, **kw):
        raise SourceError("Couldn't reach celestrak.org.", offline=True)

    sats, note = load_group("stations", fetch=offline)
    assert len(sats) == 18 and "3 days ago" in note and satellites.stopped() is None


@pytest.mark.parametrize("status", [301, 403, 404, 500, 503])
def test_any_non_200_answer_stops_all_downloads_until_a_person_resumes(fixture_text, status):
    """CelesTrak's policy is stop, keep the cache, tell a human."""
    _age_cache(fixture_text, 3)
    calls = []

    def refused(url, **kw):
        calls.append(url)
        err = SourceError(f"celestrak.org refused the request (HTTP {status}).", status=status)
        err.detail = "GP data has not updated since your last successful download"
        raise err

    sats, note = load_group("stations", fetch=refused)
    assert len(sats) == 18  # saved orbits are still used
    assert f"HTTP {status}" in note and "paused" in note and "--resume-satellites" in note
    assert "has not updated since your last" in note and "3 days ago" in note
    assert satellites.stopped()["status"] == status
    # nothing is asked again: not this group, not another one, not on a later run
    load_group("stations", fetch=refused)
    assert load_group("visual", fetch=refused)[0] == []
    assert "paused" in load_group("starlink", fetch=refused)[1]
    assert len(calls) == 1

    assert satellites.resume_downloads() is True and satellites.stopped() is None
    assert satellites.resume_downloads() is False
    sats, note = load_group("stations", fetch=lambda url, **kw: (fixture_text("stations.csv").encode(), {}))
    assert len(sats) == 18 and note == ""


def test_http_errors_are_told_apart_from_having_no_connection(monkeypatch):
    import io
    import urllib.error

    from overhead.sources import base

    def refuse(req, timeout=0):
        raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, io.BytesIO(b"<html><p>Too  many <b>requests</b></p></html>"))

    monkeypatch.setattr("urllib.request.urlopen", refuse)
    with pytest.raises(SourceError) as err:
        base.http_get("https://example.org/x")
    assert err.value.status == 403 and not err.value.offline and err.value.detail == "Too many requests"

    def unplugged(req, timeout=0):
        raise urllib.error.URLError("no route to host")

    monkeypatch.setattr("urllib.request.urlopen", unplugged)
    with pytest.raises(SourceError) as err:
        base.http_get("https://example.org/x")
    assert err.value.offline and err.value.status is None
    assert "keep trying" not in err.value.message.lower()


def test_peak_of_an_overhead_pass_is_found_exactly(fixture_text):
    """A pass straight overhead moves fastest at the top, where a coarse scan reads low."""
    iss = find_iss(parse_omm_csv(fixture_text("stations.csv"), "stations"))
    t0 = 1796365563.0
    under = locate(iss, geo.Observer(0, 0), t0 + 1234.0)
    here = geo.Observer(under.lat, under.lon)
    overhead_pass = next(p for p in next_passes(iss, here, t0, days=0.1))
    assert overhead_pass.max_el > 89.5
    assert overhead_pass.peak == pytest.approx(t0 + 1234.0, abs=1.0)
    for p in next_passes(iss, geo.Observer(30.27, -97.74), t0, days=3):
        fine = max(locate(iss, geo.Observer(30.27, -97.74), p.peak + dt / 4).el for dt in range(-80, 81))
        assert p.max_el == pytest.approx(fine, abs=0.05)
