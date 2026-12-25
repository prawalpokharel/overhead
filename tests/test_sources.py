import pytest

from overhead.sources import SOURCES, DemoSource, Pacer, Snapshot, SourceError, get_source
from overhead.sources.adsblol import AdsbLol, parse_readsb
from overhead.sources.opensky import OpenSky, parse_states


def test_parse_adsblol_recording(fixture_json):
    payload = fixture_json("adsblol_point.json")
    planes = parse_readsb(payload)
    assert len(planes) == 14
    first = planes[0]
    assert first.hex == "a06348" and first.callsign == "FRG870" and first.registration == "N124HL"
    assert first.type_code == "E120" and first.category == "A2"
    assert (first.lat, first.lon) == pytest.approx((30.071045, -98.392047))
    assert first.alt_km == pytest.approx(17675 * 0.3048 / 1000)  # geometric altitude preferred
    assert first.speed_kmh == pytest.approx(241.4 * 1.852)
    assert first.track == pytest.approx(8.1)
    assert first.vrate_ms == pytest.approx(1152 * 0.3048 / 60)
    assert first.pos_time == pytest.approx(payload["now"] / 1000 - 0.244)
    assert not first.on_ground and not first.emergency


def test_parse_adsblol_edge_cases():
    payload = {
        "now": 1_700_000_000_000,
        "ac": [
            {"hex": "abc123", "lat": 1.0, "lon": 2.0, "alt_baro": "ground", "flight": "TAXI1   "},
            {"hex": "nopos1", "flight": "GHOST"},
            {"hex": "~def456", "lat": 3.0, "lon": 4.0, "alt_baro": 5000, "squawk": "7700"},
            {"hex": "bae000", "lat": 5.0, "lon": 6.0},
        ],
    }
    ground, mayday, bare = parse_readsb(payload)
    assert ground.on_ground and ground.alt_km == 0.0 and ground.callsign == "TAXI1"
    # the ~ is kept: it marks a non-ICAO address
    assert mayday.hex == "~def456" and mayday.emergency and mayday.alt_km == pytest.approx(1.524)
    assert bare.alt_km is None and bare.speed_kmh is None and bare.track is None and bare.callsign == ""
    assert parse_readsb({}) == [] and parse_readsb({"ac": None}) == []


def test_parse_opensky_fixture(fixture_json):
    """The fixture is made up (invented aircraft over the Atlantic), in OpenSky's documented layout."""
    payload = fixture_json("opensky_states.json")
    planes = parse_states(payload)
    assert [p.hex for p in planes] == ["abc001", "abc002", "abc003", "abc005"]  # abc004 has no position
    by_hex = {p.hex: p for p in planes}
    cruising = by_hex["abc001"]
    assert cruising.callsign == "TEST101" and not cruising.on_ground
    assert cruising.alt_km == pytest.approx(10.9728)  # geometric height, metres to km
    assert cruising.baro_km == pytest.approx(10.668)
    assert cruising.speed_kmh == pytest.approx(231.5 * 3.6) and cruising.track == pytest.approx(87.3)
    assert (cruising.lat, cruising.lon) == pytest.approx((40.25, -30.5))
    assert cruising.pos_time == 1700000000
    parked = by_hex["abc002"]
    assert parked.on_ground and parked.alt_km == 0.0 and parked.baro_km is None
    low = by_hex["abc003"]
    assert low.callsign == "" and low.alt_km == pytest.approx(1.524) and low.vrate_ms == pytest.approx(-3.25) and low.squawk == ""
    assert by_hex["abc005"].emergency and not cruising.emergency
    assert parse_states({"time": 1, "states": None}) == []


def test_adsblol_request_and_rate_headers(monkeypatch, fixture_json):
    seen = {}

    def fake(url):
        seen["url"] = url
        return fixture_json("adsblol_point.json"), {"x-ratelimit-remaining": "499", "x-ratelimit-reset": "63391"}

    monkeypatch.setattr("overhead.sources.adsblol.get_json", fake)
    snap = AdsbLol().fetch(30.267153, -97.743057, 92.6)
    # the location is rounded to about a kilometre before it leaves the machine
    assert seen["url"] == "https://api.adsb.lol/v2/point/30.27/-97.74/50"
    assert snap.requests_left == 499 and snap.reset_seconds == 63391 and len(snap.aircraft) == 14


def test_adsblol_radius_is_capped(monkeypatch):
    seen = {}
    monkeypatch.setattr("overhead.sources.adsblol.get_json", lambda url: (seen.update(url=url) or {"now": 0, "ac": []}, {}))
    AdsbLol().fetch(0, 0, 5000)
    assert seen["url"].endswith("/250")


def test_opensky_sends_only_a_bounding_box(monkeypatch):
    seen = {}
    monkeypatch.setattr(
        "overhead.sources.opensky.get_json",
        lambda url: (seen.update(url=url) or {"time": 5, "states": []}, {"x-rate-limit-remaining": "399"}),
    )
    snap = OpenSky().fetch(30.267153, -97.743057, 100)
    assert "lamin=29.37" in seen["url"] and "lamax=31.17" in seen["url"] and "30.267153" not in seen["url"]
    assert snap.requests_left == 399


def test_pacer_steady_then_slows_when_allowance_runs_low():
    pacer = Pacer(30)
    assert pacer.after_success(Snapshot([], 0, requests_left=400, reset_seconds=40000)) == 30
    # 20 requests left for the next 4 hours: stretch them out, but never beyond the cap
    assert pacer.after_success(Snapshot([], 0, requests_left=20, reset_seconds=4 * 3600)) == 600
    assert pacer.after_success(Snapshot([], 0, requests_left=50, reset_seconds=5000)) == 100
    assert pacer.after_success(Snapshot([], 0)) == 30


def test_pacer_backs_off_and_obeys_retry_after():
    pacer = Pacer(30)
    err = SourceError("down")
    delays = [pacer.after_failure(err, jitter=False) for _ in range(7)]
    assert delays == [60, 120, 240, 480, 600, 600, 600]
    assert pacer.after_failure(SourceError("limit", retry_after=900)) == 900
    assert pacer.after_success(Snapshot([], 0)) == 30 and pacer.failures == 0


def test_sources_are_pluggable():
    assert set(SOURCES) == {"adsb.lol", "opensky"}
    for name in SOURCES:
        source = get_source(name)
        assert source.attribution and source.default_interval >= source.min_interval >= 10
    with pytest.raises(SourceError) as err:
        get_source("nope")
    assert "adsb.lol" in err.value.message


def test_demo_source_is_offline(monkeypatch):
    def no_network(*a, **k):
        raise AssertionError("demo must not touch the network")

    monkeypatch.setattr("urllib.request.urlopen", no_network)
    snap = DemoSource().fetch(0, 0, 0)
    assert len(snap.aircraft) > 50 and not DemoSource.live


# -- shipped data and its notices ------------------------------------------------------------
PUBLIC_FIELDS = {
    "hex", "flight", "r", "t", "category", "alt_baro", "alt_geom", "gs", "track", "baro_rate",
    "squawk", "emergency", "lat", "lon", "seen_pos", "seen",
}


def test_shipped_adsblol_data_has_only_public_aircraft_fields(fixture_json):
    import gzip
    import json
    from pathlib import Path

    import overhead

    demo = json.loads(gzip.open(Path(overhead.__file__).parent / "data" / "demo.json.gz").read())
    for payload in (fixture_json("adsblol_point.json"), demo["planes"]):
        assert payload["ac"] and all(set(ac) <= PUBLIC_FIELDS for ac in payload["ac"])


def test_data_notice_names_the_database_its_licence_and_a_link():
    from pathlib import Path

    import overhead

    root = Path(__file__).resolve().parents[1]
    notice = (root / "NOTICE.md").read_text(encoding="utf-8")
    assert notice == (Path(overhead.__file__).parent / "data" / "NOTICE.md").read_text(encoding="utf-8")  # also in the wheel
    for needed in (
        "adsb.lol", "Open Database License (ODbL) 1.0", "https://opendatacommons.org/licenses/odbl/1-0/",
        "https://www.adsb.lol", "demo.json.gz", "adsblol_point.json", "GeoNames", "CelesTrak",
    ):
        assert needed in notice
    assert "NOTICE.md" in (root / "README.md").read_text(encoding="utf-8")


def test_no_opensky_data_is_in_the_tree(fixture_json):
    """The only OpenSky-shaped file is the invented fixture; nothing else carries state vectors."""
    import gzip
    import subprocess
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    states = fixture_json("opensky_states.json")["states"]
    assert all(row[0].startswith("abc00") and row[2] == "Nowhere" for row in states)
    tracked = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True).stdout.split()
    for name in tracked:
        if name in ("tests/fixtures/opensky_states.json", "docs/demo.gif") or name.endswith(".py") or name.endswith(".md"):
            continue
        raw = (root / name).read_bytes()
        raw = gzip.decompress(raw) if name.endswith(".gz") else raw
        assert b'"states"' not in raw and b"opensky" not in raw.lower(), name
