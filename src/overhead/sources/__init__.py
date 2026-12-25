"""Pluggable plane data sources."""

from __future__ import annotations

from overhead.sources.adsblol import AdsbLol
from overhead.sources.base import Aircraft, Pacer, PlaneSource, Snapshot, SourceError
from overhead.sources.demo import DemoSource
from overhead.sources.opensky import OpenSky

SOURCES = {AdsbLol.name: AdsbLol, OpenSky.name: OpenSky}
DEFAULT_SOURCE = AdsbLol.name


def get_source(name: str) -> PlaneSource:
    try:
        return SOURCES[name]()
    except KeyError:
        raise SourceError(f'There is no plane source called "{name}". Choose one of: {", ".join(SOURCES)}.', fatal=True) from None


__all__ = ["Aircraft", "Pacer", "PlaneSource", "Snapshot", "SourceError", "DemoSource", "SOURCES", "DEFAULT_SOURCE", "get_source"]
