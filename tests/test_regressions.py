"""Regression tests: install lines, coordinates, satellite fetch rules, altitude, places."""

import re
from pathlib import Path

import pytest

from overhead import cli, geo
from overhead.engine import Session, demo_session
from overhead.places import Place, PlaceError, resolve
from overhead.render import Canvas, ViewState, pass_lines, render_detail, render_list, render_sky, shown_alt, sky_fraction
from overhead.scene import SAT, STATION, Scene, SkyObject, plane_objects, satellite_objects
from overhead.sources import Snapshot, SourceError
from overhead.sources.adsblol import AdsbLol, parse_readsb
from overhead.sources.base import Aircraft
from overhead.sources.opensky import OpenSky, parse_states
from overhead.units import UNITS

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")
VISIBLE_README = re.sub(r"(?s)<!--.*?-->", "", README)
REPO = "https://github.com/prawalpokharel/overhead"


# -- install instructions ---------------------------------------------------
def test_readme_install_lines_point_at_something_that_exists():
    assert f"pipx install git+{REPO}" in VISIBLE_README.split("![")[0]  # on the first screen
    assert f"uvx --from git+{REPO} overhead" in VISIBLE_README
    assert f"git clone {REPO}" in VISIBLE_README
    assert not re.search(r"pipx install overhead\b", VISIBLE_README)
    assert not re.search(r"uvx overhead\b", VISIBLE_README)
    assert "<this repository>" not in README and "TODO" not in README
    assert "Never used a terminal?" in README and "python.org/downloads" in README
    assert (ROOT / "docs" / "demo.gif").stat().st_size < 5_000_000


# -- negative coordinates -----------------------------------------------------
@pytest.mark.parametrize(
    "argv, place, rest",
    [
        (["-33.87,151.21", "--once"], ["-33.87,151.21"], ["--once"]),
        (["--once", "-33.87,151.21"], ["-33.87,151.21"], ["--once"]),
        (["30.27,-97.74"], ["30.27,-97.74"], []),
        (["30.27", "-97.74", "--units", "metric"], ["30.27", "-97.74"], ["--units", "metric"]),
        (["-33.87", "151.21"], ["-33.87", "151.21"], []),
        (["-33.87,", "-151.21"], ["-33.87,", "-151.21"], []),
        (["-.5,-.5"], ["-.5,-.5"], []),
        (["33.87S", "151.21E"], ["33.87S", "151.21E"], []),
        (["Austin,", "TX", "--zoom", "2"], ["Austin,", "TX"], ["--zoom", "2"]),
        (["--zoom", "-1", "London"], ["London"], ["--zoom", "-1"]),  # the option keeps its own bad value
        (["London", "--interval", "-5"], ["London"], ["--interval", "-5"]),
        (["--demo", "-v"], [], ["--demo", "-v"]),  # not a number: left for argparse to reject
    ],
)
def test_split_place(argv, place, rest):
    assert cli.split_place(argv, cli.build_parser()) == (rest, place)


@pytest.mark.parametrize(
    "argv, shown",
    [
        (["-33.87,151.21"], "33.87°S 151.21°E"),
        (["-33.87", "151.21"], "33.87°S 151.21°E"),
        (["33.87S", "151.21E"], "33.87°S 151.21°E"),
        (["30.27,-97.74"], "30.27°N 97.74°W"),
        (["-22.9,-43.2"], "22.90°S 43.20°W"),
    ],
)
def test_southern_and_western_coordinates_run(argv, shown, monkeypatch, capsys):
    seen = {}
    monkeypatch.setattr("overhead.sources.adsblol.get_json", lambda url: (seen.update(url=url) or {"now": 0, "ac": []}, {}))
    assert cli.main(argv + ["--once", "--no-satellites", "--size", "100x24"]) == 0
    out = capsys.readouterr()
    assert shown in out.out and "unrecognized" not in out.err
    assert "/point/-" in seen["url"] or "/-" in seen["url"]


# -- redraw cost (the Python 3.9 "hang") ---------------------------------------
def test_scope_is_drawn_in_runs_not_one_span_per_character():
    session = demo_session()
    state = ViewState(units=UNITS["aviation"], starlink=True, sweep=40.0)
    lines = render_sky(session.scene(state.range_km), state, 100, 40)
    spans = sum(len(line.spans) for line in lines)
    assert len(lines) == 40 and all(line.cell_len == 100 for line in lines)
    assert spans < 100 * 40 / 3

    cv = Canvas(6, 1)
    cv.put(0, 0, "ab", "red")
    cv.put(3, 0, "c", "red")
    (line,) = cv.lines()
    assert line.plain == "ab c  " and len(line.spans) == 1


# -- which way round the dome is -----------------------------------------------
def _find(lines, text):
    for row, line in enumerate(lines):
        col = line.plain.find(text)
        if col >= 0:
            return col, row
    raise AssertionError(f"{text!r} not drawn")


@pytest.mark.parametrize("view", ["radar", "dome"])
def test_east_is_on_the_right_like_a_map(view):
    def thing(name, az):
        return SkyObject(f"sat:{name}", STATION, name, az, 45.0, 400.0, 600.0, 420.0, 0.0, 0.0, info={})

    scene = Scene(0.0, [thing("EASTOBJ", 90.0), thing("NORTHOBJ", 0.0)], [], None, True)
    lines = render_sky(scene, ViewState(units=UNITS["aviation"], view=view), 100, 40)
    home, east, north = _find(lines, "⌂"), _find(lines, "EASTOBJ"), _find(lines, "NORTHOBJ")
    assert east[0] > home[0] and abs(east[1] - home[1]) <= 1
    assert north[1] < home[1]
    # and the rim says so
    e_label = max((line.plain.rfind(" E"), row) for row, line in enumerate(lines))
    w_label = min((line.plain.find("W "), row) for row, line in enumerate(lines) if "W " in line.plain)
    assert e_label[0] > home[0] > w_label[0]
    assert "east on the right" in README and "lying on your back" not in README


# -- odd answers from the plane services ----------------------------------------
@pytest.mark.parametrize("payload", [[], None, "nope", 7, {"ac": "x"}, {"ac": {"hex": "a"}}, {"now": "soon", "ac": [None, 1, "x", []]}])
def test_parsers_survive_any_json_shape(payload):
    assert parse_readsb(payload) == []
    assert parse_states(payload) == []
    assert parse_states({"states": payload}) == []


def test_good_entries_survive_next_to_bad_ones():
    planes = parse_readsb({"now": 1000, "ac": [None, {"hex": "abc123", "lat": 1.0, "lon": 2.0}, "junk", {"lat": 1}]})
    assert [p.hex for p in planes] == ["abc123"]
    row = ["abc123", "TEST1 ", "X", 5, 5, 2.0, 1.0, 1000.0, False, 100.0, 90.0, 0.0, None, 1100.0, "1200", False, 0]
    planes = parse_states({"time": 5, "states": [None, "x", row[:5], row, ["zz", None, None, None, None, "a", "b"] + [None] * 10]})
    assert [p.hex for p in planes] == ["abc123"]


@pytest.mark.parametrize("payload", [[], None, "nope", {"ac": "x"}])
def test_sources_report_an_unexpected_shape_in_plain_english(payload, monkeypatch):
    monkeypatch.setattr("overhead.sources.adsblol.get_json", lambda url: (payload, {}))
    monkeypatch.setattr("overhead.sources.opensky.get_json", lambda url: (payload, {}))
    with pytest.raises(SourceError) as err:
        AdsbLol().fetch(1, 2, 50)
    assert "adsb.lol" in err.value.message
    if not isinstance(payload, dict):
        with pytest.raises(SourceError):
            OpenSky().fetch(1, 2, 50)
    session = Session(Place("x", 1, 2), AdsbLol(), satellites=False)
    assert session.poll_planes(50) > 0 and session.plane_failed  # the app carries on and retries


# -- which altitude is shown ----------------------------------------------------
def _plane(**kw):
    base = dict(hex="abc123", lat=0.1, lon=0.0, pos_time=1000.0, callsign="TEST1", speed_kmh=800.0, track=90.0)
    base.update(kw)
    return plane_objects([Aircraft(**base)], geo.Observer(0, 0), 1000.0, 500.0)[0]


def test_flight_level_comes_from_barometric_altitude():
    payload = {"now": 1_000_000, "ac": [{"hex": "abc123", "flight": "TEST1", "lat": 0.1, "lon": 0.0, "alt_baro": 32000, "alt_geom": 33375, "gs": 450, "track": 90}]}
    (ac,) = parse_readsb(payload)
    assert ac.baro_km == pytest.approx(32000 * 0.3048 / 1000) and ac.geom_km == pytest.approx(33375 * 0.3048 / 1000)
    assert ac.alt_km == ac.geom_km  # geometry (angle above the horizon) uses true height
    obj = plane_objects([ac], geo.Observer(0, 0), 1000.0, 500.0)[0]
    state = ViewState(units=UNITS["aviation"], selected=obj.id)
    assert shown_alt(obj) == pytest.approx(ac.baro_km) and obj.info["alt_kind"] == "barometric"
    detail = "\n".join(line.plain for line in render_detail(obj, state))
    assert "32,000 ft" in detail and "by air pressure (GPS: 33,375 ft)" in detail
    assert "32,000 ft" in render_list([obj], state, 44, 5)[1].plain
    sky = "\n".join(line.plain for line in render_sky(Scene(1000.0, [obj], [], None, True), state, 100, 40))
    assert "TEST1 FL320" in sky and "FL334" not in sky


def test_gps_only_planes_never_get_a_flight_level():
    obj = _plane(alt_km=10.0, geom_km=10.0)
    state = ViewState(units=UNITS["aviation"], selected=obj.id)
    assert obj.info["alt_kind"] == "GPS"
    detail = "\n".join(line.plain for line in render_detail(obj, state))
    assert "32,808 ft" in detail and "GPS height" in detail
    sky = "\n".join(line.plain for line in render_sky(Scene(1000.0, [obj], [], None, True), state, 100, 40))
    assert "TEST1 32,800ft" in sky and "FL" not in sky


# -- observer height --------------------------------------------------------------
@pytest.mark.parametrize("text, metres", [("0", 0), ("1600", 1600), ("1600m", 1600), ("5280ft", 1609.344), ("5280 feet", 1609.344), ("-50", -50)])
def test_parse_elevation(text, metres):
    assert cli.parse_elevation(text) == pytest.approx(metres)


@pytest.mark.parametrize("text", ["high", "29000", "ft", ""])
def test_parse_elevation_rejects_nonsense(text):
    with pytest.raises(ValueError):
        cli.parse_elevation(text)


def test_elevation_option_changes_the_angles(monkeypatch, capsys):
    plane = Aircraft(hex="abc123", lat=39.83, lon=-104.99, pos_time=1000.0, alt_km=3.0, geom_km=3.0)  # 10 km north of Denver
    sea = plane_objects([plane], geo.Observer(39.74, -104.99), 1000.0, 100.0)[0]
    denver = plane_objects([plane], geo.Observer(39.74, -104.99, 1.609), 1000.0, 100.0)[0]
    assert sea.el == pytest.approx(16.6, abs=0.3) and denver.el == pytest.approx(7.9, abs=0.3)
    assert Session(Place("Denver", 39.74, -104.99), AdsbLol(), elevation_m=1609).observer.alt_km == pytest.approx(1.609)
    assert cli.main(["Denver", "--elevation", "mile"]) == 2
    assert "5280ft" in capsys.readouterr().err
    assert "--elevation" in README


# -- wording ----------------------------------------------------------------------
def _pass_text(status, **kw):
    scene = Scene(0.0, [], [], None, True, iss_status=status, **kw)
    return " ".join(line.plain for line in pass_lines(scene))


def test_iss_line_says_why_there_is_no_pass():
    assert "switched off" in _pass_text("off")
    assert "working it out" in _pass_text("loading")
    assert "no orbit data" in _pass_text("no_data")
    assert "below 10°" in _pass_text("never")
    for status in ("off", "loading", "no_data", "never", "ok"):
        assert "not known yet" not in _pass_text(status)


def test_iss_never_rises_at_the_pole_and_says_so(fixture_text):
    from overhead.satellites import parse_omm_csv

    session = Session(Place("North Pole", 90.0, 0.0), AdsbLol())
    assert session.iss_status == "loading"
    session.clock_start = 1796365563.0
    session.named_sats = parse_omm_csv(fixture_text("stations.csv"), "stations")
    session.update_passes()
    assert session.iss_status == "never" and "below 10°" in _pass_text(session.scene(100).iss_status)
    assert Session(Place("x", 0, 0), AdsbLol(), satellites=False).iss_status == "off"
    empty = Session(Place("x", 0, 0), AdsbLol())
    empty.update_passes()
    assert empty.iss_status == "no_data"


def test_offline_snapshot_fails_honestly(monkeypatch, capsys):
    def unplugged(*a, **k):
        import urllib.error

        raise urllib.error.URLError("offline")

    monkeypatch.setattr("urllib.request.urlopen", unplugged)
    monkeypatch.setattr("urllib.request.OpenerDirector.open", unplugged)
    assert cli.main(["London", "--once", "--size", "100x24"]) == 1
    out = capsys.readouterr()
    assert "No planes shown: Couldn't reach api.adsb.lol. Check your internet connection." in out.err
    assert "keep trying" not in (out.out + out.err).lower() and "next try" not in (out.out + out.err).lower()
    assert "Couldn't reach celestrak.org, so satellite orbits could not be updated" in out.err


def test_only_real_stations_are_called_stations(fixture_text):
    from overhead.satellites import parse_omm_csv

    sats = parse_omm_csv(fixture_text("stations.csv"), "stations")
    kinds = {}
    for sat in sats:  # look from right underneath each one so that it is above the horizon
        from overhead.satellites import locate

        under = locate(sat, geo.Observer(0, 0), 1796365563.0)
        for obj in satellite_objects([sat], geo.Observer(under.lat, under.lon), 1796365563.0, True):
            kinds[sat.name] = obj
    assert kinds["ISS (ZARYA)"].kind == "iss" and kinds["CSS (TIANHE)"].kind == STATION
    others = [o for name, o in kinds.items() if not name.startswith(("ISS (", "CSS ("))]
    assert others and all(o.kind == SAT and "near a station" in o.info["what"] for o in others)
    detail = "\n".join(line.plain for line in render_detail(others[0], ViewState(units=UNITS["metric"])))
    assert "space station" not in detail


@pytest.mark.parametrize("units, label", [("aviation", "DIST nm"), ("metric", "DIST km"), ("imperial", "DIST mi")])
def test_distance_column_names_its_unit(units, label):
    header = render_list([], ViewState(units=UNITS[units]), 44, 5)[0].plain
    assert label in header and "ALT " in header and len(header) <= 41


# -- place names -------------------------------------------------------------------
@pytest.mark.parametrize(
    "text, name",
    [
        ("London, Ontario", "London, ON"),
        ("london ontario", "London, ON"),
        ("Paris, TX", "Paris, TX"),
        ("paris texas", "Paris, TX"),
        ("Paris", "Paris, France"),
        ("München", "Munich, Germany"),
        ("Munchen", "Munich, Germany"),
        ("Cologne", "Köln, Germany"),
        ("Tromsø", "Tromsø, Norway"),
        ("tromso", "Tromsø, Norway"),
        ("Suva", "Suva, Fiji"),
        ("Vancouver, British Columbia", "Vancouver, BC"),
        ("Perth, Western Australia", "Perth, WA"),
        ("Athens, Georgia", "Athens, GA"),
        ("San Jose, Costa Rica", "San José, Costa Rica"),
        ("new york", "New York City, NY"),
    ],
)
def test_place_names_with_regions_accents_and_other_spellings(text, name):
    assert resolve(text).name == name


def test_unknown_region_error_is_about_the_region():
    with pytest.raises(PlaceError) as err:
        resolve("Paris, Ohio")
    message = str(err.value)
    assert 'couldn\'t find a "Paris" in "Ohio"' in message and "Paris, TX" in message and "overhead 30.27,-97.74" in message


# -- the 180° meridian ----------------------------------------------------------------
def test_opensky_asks_for_both_sides_of_the_antimeridian(monkeypatch):
    urls = []
    row = ["{}", "FJI1 ", "Fiji", 5, 5, 0.0, -18.0, 1000.0, False, 100.0, 90.0, 0.0, None, 1100.0, "1200", False, 0]

    def fake(url):
        urls.append(url)
        east = "lomin=-180.00" in url
        mine = [dict(enumerate(row))] and [[("ea0001" if east else "0e0001")] + row[1:5] + [-179.5 if east else 179.5] + row[6:]]
        shared = [["b00000"] + row[1:5] + [180.0] + row[6:]]
        return {"time": 7, "states": mine + shared}, {"x-rate-limit-remaining": "390"}

    monkeypatch.setattr("overhead.sources.opensky.get_json", fake)
    snap = OpenSky().fetch(-18.14, 178.43, 300)  # Suva, Fiji
    assert len(urls) == 2 and "lomax=180.00" in urls[0] and "lomin=-180.00" in urls[1]
    assert sorted(p.hex for p in snap.aircraft) == ["0e0001", "b00000", "ea0001"]
    assert snap.requests_left == 390 and snap.time == 7
    urls.clear()
    OpenSky().fetch(51.5, -0.12, 300)
    assert len(urls) == 1


# -- the demo is described as what it is ------------------------------------------------
def test_demo_is_described_as_a_composite():
    from overhead.sources.demo import load_demo

    rec = load_demo()
    assert rec["clock_start"] - rec["recorded"] > 5 * 86400  # the pass is days after the traffic
    assert "composite" in README and "did not happen at the same moment" in README
    assert "replays a recorded morning" not in README
