"""Replays a recorded snapshot bundled with the package. Never touches the network."""

from __future__ import annotations

import gzip
import json
from importlib import resources

from overhead.sources.adsblol import parse_readsb
from overhead.sources.base import PlaneSource, Snapshot


def load_demo() -> dict:
    """The bundled recording: metadata, a plane snapshot and satellite elements."""
    path = resources.files("overhead") / "data" / "demo.json.gz"
    with path.open("rb") as f:
        return json.loads(gzip.decompress(f.read()))


class DemoSource(PlaneSource):
    name = "demo"
    title = "recorded demo"
    attribution = "Recorded plane data © adsb.lol contributors, ODbL 1.0"
    credit = "Recorded planes © adsb.lol contributors, ODbL"
    default_interval = 3600.0
    live = False

    def __init__(self, recording: dict | None = None):
        self.recording = recording or load_demo()

    def fetch(self, lat: float, lon: float, radius_km: float) -> Snapshot:
        payload = self.recording["planes"]
        return Snapshot(aircraft=parse_readsb(payload), time=payload["now"] / 1000.0)
