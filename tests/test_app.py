import pytest

from overhead import cli
from overhead.engine import demo_session
from overhead.places import PlaceError, resolve
from overhead.render import ViewState, render_snapshot, shown_objects
from overhead.scene import ISS
from overhead.units import UNITS


@pytest.fixture
def no_network(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("this must work offline")

    monkeypatch.setattr("urllib.request.urlopen", refuse)


def test_places():
    austin = resolve("Austin, TX")
    assert (austin.lat, austin.lon) == pytest.approx((30.27, -97.74), abs=0.01)
    assert resolve("austin texas").name == "Austin, TX"
    assert resolve("London").name == "London, United Kingdom"
    assert resolve("london, canada").name == "London, ON"
    assert resolve("São Paulo").name == resolve("sao paulo").name
    here = resolve("30.27,-97.74")
    assert (here.lat, here.lon) == (30.27, -97.74)
    assert (resolve("51.5N 0.12W").lat, resolve("51.5N 0.12W").lon) == (51.5, -0.12)
    assert resolve("-33.87, 151.21").lat == -33.87


@pytest.mark.parametrize("text, expect", [("Austn", "Austin, TX"), ("95,10", "between -90 and 90"), ("", "overhead 30.27"), ("London, Mars", "London, ON")])
def test_place_errors_are_helpful(text, expect):
    with pytest.raises(PlaceError) as err:
        resolve(text)
    assert expect in str(err.value)


def test_demo_scene(no_network):
    session = demo_session()
    session.freeze_at_peak()
    state = ViewState(units=UNITS["aviation"])
    scene = session.scene(state.range_km)
    assert len(scene.planes()) > 20
    iss = next(o for o in scene.objects if o.kind == ISS)
    assert iss.el > 30 and 380 < iss.alt_km < 450 and iss.info["naked_eye"]
    assert scene.starlink_count > 100
    assert scene.iss_visible_pass is not None
    assert [o.slant_km for o in scene.objects] == sorted(o.slant_km for o in scene.objects)
    for plane in scene.planes():
        assert plane.ground_km <= state.range_km and 0 <= plane.az < 360 and plane.el <= 90


def test_filters_and_zoom(no_network):
    session = demo_session()
    state = ViewState(units=UNITS["metric"], zoom=6)
    wide = session.scene(state.range_km)
    everything = shown_objects(wide, state)
    state.filter = "planes"
    planes = shown_objects(wide, state)
    state.filter = "satellites"
    sats = shown_objects(wide, state)
    assert planes and sats and len(planes) + len(sats) == len(everything)
    assert all(o.is_plane for o in planes) and not any(o.is_plane for o in sats)
    state.filter, state.zoom = "planes", 0
    assert len(shown_objects(wide, state)) < len(planes)


def test_snapshot_fits_its_box(no_network):
    session = demo_session()
    for view in ("radar", "dome"):
        state = ViewState(units=UNITS["imperial"], view=view, starlink=True)
        lines = render_snapshot(session.scene(state.range_km), state, "London", 110, 34)
        assert len(lines) <= 34
        text = "\n".join(line.plain for line in lines)
        assert "N" in text and "⌂" in text and "ISS" in text


def test_cli_demo_once(no_network, capsys):
    assert cli.main(["--demo", "--once", "--size", "110x34"]) == 0
    out = capsys.readouterr().out
    assert "London" in out and "DEMO" in out and "planes" in out and "adsb.lol" in out
    assert max(len(line) for line in out.splitlines()) <= 110


def test_cli_plain_english_errors(capsys):
    assert cli.main([]) == 2
    assert "Tell me where to look" in capsys.readouterr().err
    assert cli.main(["Xyzzyville", "--once"]) == 2
    assert "Coordinates always work" in capsys.readouterr().err


def test_live_app_keys(no_network):
    import asyncio

    from overhead.app import OverheadApp

    async def drive():
        session = demo_session()
        session.speed = 0.0  # stop the demo clock so "nearest" cannot change mid-test
        app = OverheadApp(session, ViewState(units=UNITS["aviation"]))
        async with app.run_test(size=(120, 36)) as pilot:
            await pilot.pause(0.2)
            assert app.scene is not None and app.state.selected
            nearest = app.state.selected
            await pilot.press("down")
            assert app.state.selected != nearest and not app.follow_nearest
            await pilot.press("minus")
            assert app.state.zoom == 4
            await pilot.press("plus", "plus")
            assert app.state.zoom == 2
            await pilot.press("f")
            assert app.state.filter == "planes"
            await pilot.press("v", "l", "n", "s", "g")
            assert app.state.view == "dome" and app.state.starlink and app.state.labels == 2
            await pilot.press("q")

    asyncio.run(drive())
