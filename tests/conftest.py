import json
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def fixture_text():
    return lambda name: (FIXTURES / name).read_text(encoding="utf-8")


@pytest.fixture
def fixture_json(fixture_text):
    return lambda name: json.loads(fixture_text(name))


@pytest.fixture(autouse=True)
def private_cache(tmp_path, monkeypatch):
    """Keep tests away from the real cache folder."""
    monkeypatch.setenv("OVERHEAD_CACHE_DIR", str(tmp_path / "cache"))


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    """No test may reach a real server. Tests that need an answer patch in their own."""

    def refuse(*args, **kwargs):
        raise AssertionError("a test tried to use the real network")

    monkeypatch.setattr("urllib.request.urlopen", refuse)
    monkeypatch.setattr("urllib.request.OpenerDirector.open", refuse)
