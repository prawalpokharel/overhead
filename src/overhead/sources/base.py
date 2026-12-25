"""What every plane data source has to provide.

To add a source, subclass PlaneSource, implement fetch(), and register it in
overhead/sources/__init__.py. Nothing else in the app needs to change.
"""

from __future__ import annotations

import html
import http.client
import json
import math
import random
import re
import ssl
import unicodedata
import urllib.error
import urllib.request
import zlib
from dataclasses import dataclass, field
from typing import Optional

from overhead import __version__

PROJECT_URL = "https://github.com/prawalpokharel/overhead"
USER_AGENT = f"overhead/{__version__} (+{PROJECT_URL})"
MAX_DOWNLOAD_BYTES = 16 * 1024 * 1024  # as sent, usually compressed
MAX_BODY_BYTES = 48 * 1024 * 1024  # after decompression: a small download must not unpack into gigabytes


class Note(str):
    """A message for the person, with a short form for the one-line status area.

    ``action`` is True when the person has to do something to clear it.
    """

    brief: str
    action: bool

    def __new__(cls, text: str, brief: str = "", action: bool = False):
        note = super().__new__(cls, text)
        note.brief = brief or text
        note.action = action
        return note


def clean(value, limit: int = 40) -> str:
    """Text from the network, made safe to print.

    Everything that arrives from a server may end up on someone's terminal, so
    control characters (including ESC and the C1 set), invisible formatting
    characters such as bidirectional overrides, and unassigned or private-use
    code points are removed, and the result is capped in length.
    """
    if not isinstance(value, str):
        return ""
    kept = [" " if ch.isspace() else ch for ch in value[: limit * 8] if unicodedata.category(ch)[0] != "C" or ch.isspace()]
    return re.sub(r" +", " ", "".join(kept)).strip()[:limit]


def finite(value, low: float = -math.inf, high: float = math.inf) -> Optional[float]:
    """A real number inside [low, high], or None. Booleans, strings, NaN and infinities are refused."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    if not math.isfinite(number) or not low <= number <= high:
        return None
    return number


@dataclass
class Aircraft:
    hex: str
    lat: float
    lon: float
    pos_time: float  # Unix time the position was valid
    baro_km: Optional[float] = None  # pressure altitude, the number pilots and controllers use
    geom_km: Optional[float] = None  # GPS height
    callsign: str = ""
    registration: str = ""
    type_code: str = ""
    category: str = ""
    alt_km: Optional[float] = None  # best height for geometry: GPS when known, else pressure
    on_ground: bool = False
    speed_kmh: Optional[float] = None
    track: Optional[float] = None
    vrate_ms: Optional[float] = None
    squawk: str = ""
    emergency: bool = False


@dataclass
class Snapshot:
    aircraft: list
    time: float
    requests_left: Optional[int] = None  # the source's remaining daily allowance, when it says
    reset_seconds: Optional[float] = None


class SourceError(Exception):
    """A fetch failed. `message` is plain English and safe to show to anyone."""

    def __init__(
        self,
        message: str,
        retry_after: Optional[float] = None,
        fatal: bool = False,
        status: Optional[int] = None,
        offline: bool = False,
    ):
        super().__init__(message)
        self.message = message
        self.retry_after = retry_after
        self.fatal = fatal
        self.status = status  # the HTTP status, when a server answered
        self.offline = offline  # True when no server was reached at all
        self.detail = ""  # what the server said in its error page, trimmed, for a person to read


class PlaneSource:
    name = "base"
    title = "Base"
    attribution = ""
    credit = ""  # a short form of the attribution that always fits on screen
    default_interval = 30.0  # seconds between requests
    min_interval = 10.0
    max_radius_km = 460.0
    live = True

    def fetch(self, lat: float, lon: float, radius_km: float) -> Snapshot:
        raise NotImplementedError


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def http_get(url: str, timeout: float = 15.0, follow_redirects: bool = True) -> tuple[bytes, dict]:
    """GET a URL. Returns (body, lower-cased headers). Raises SourceError in plain English, and nothing else."""
    host = url.split("/")[2]
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"})
    opener = urllib.request.urlopen if follow_redirects else urllib.request.build_opener(_NoRedirect).open
    try:
        with opener(req, timeout=timeout) as resp:
            body = resp.read(MAX_DOWNLOAD_BYTES + 1)
            headers = {str(k).lower(): str(v) for k, v in resp.headers.items()}
    except urllib.error.HTTPError as err:
        headers = {str(k).lower(): str(v) for k, v in (err.headers or {}).items()}
        retry = _seconds(headers.get("retry-after") or headers.get("x-rate-limit-retry-after-seconds"))
        detail = _error_text(err)
        if err.code == 429:
            wait = f"about {max(1, round(retry / 60))} min" if retry else "a while"
            raise SourceError(
                f"{host} says we've used today's free allowance of requests. Planes will come back in {wait}.",
                retry_after=retry or 900.0,
                status=429,
            ) from None
        if err.code in (401, 403):
            failure = SourceError(f"{host} refused the request (HTTP {err.code}).", retry_after=1800.0, status=err.code)
        elif 300 <= err.code < 400:
            failure = SourceError(f"{host} says this address has moved (HTTP {err.code}).", retry_after=1800.0, status=err.code)
        else:
            failure = SourceError(f"{host} is having trouble (HTTP {err.code}).", retry_after=retry, status=err.code)
        failure.detail = detail
        raise failure from None
    except urllib.error.URLError as err:
        if isinstance(err.reason, ssl.SSLCertVerificationError):
            raise SourceError(
                f"Couldn't make a secure connection to {host}: its security certificate was not accepted. "
                "Check that your computer's date is right, and that nothing on your network is intercepting traffic.",
                offline=True,
            ) from None
        raise SourceError(f"Couldn't reach {host}. Check your internet connection.", offline=True) from None
    except ssl.SSLCertVerificationError:
        raise SourceError(f"Couldn't make a secure connection to {host}: its security certificate was not accepted.", offline=True) from None
    except http.client.HTTPException:
        # the server answered and then the transfer broke (cut off, garbled): not a refusal, just try later
        raise SourceError(f"The answer from {host} was cut off part-way.", offline=True) from None
    except (TimeoutError, OSError):
        raise SourceError(f"Couldn't reach {host}. Check your internet connection.", offline=True) from None
    if len(body) > MAX_DOWNLOAD_BYTES:
        raise SourceError(f"{host} sent far more data than expected, so it was ignored.")
    if headers.get("content-encoding") == "gzip":
        body = _gunzip(body, host)
    return body, headers


def _gunzip(data: bytes, host: str) -> bytes:
    """Decompress with a hard ceiling on the result."""
    try:
        unpacker = zlib.decompressobj(16 + zlib.MAX_WBITS)
        body = unpacker.decompress(data, MAX_BODY_BYTES + 1)
        if len(body) > MAX_BODY_BYTES or unpacker.unconsumed_tail:
            raise SourceError(f"{host} sent far more data than expected, so it was ignored.")
        if not unpacker.eof:
            raise SourceError(f"The answer from {host} was cut off part-way.", offline=True)
        return body
    except zlib.error:
        raise SourceError(f"{host} sent data that could not be unpacked.") from None


def _error_text(err) -> str:
    """The readable part of a server's error page, at most a couple of sentences, safe to print."""
    try:
        raw = err.read(4000)
        if (err.headers or {}).get("Content-Encoding") == "gzip":
            raw = zlib.decompressobj(16 + zlib.MAX_WBITS).decompress(raw, 16000)
        text = raw.decode("utf-8", "replace")
    except Exception:
        return ""
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", text)
    text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    return clean(text.replace("\ufffd", ""), 240)


def get_json(url: str) -> tuple[object, dict]:
    body, headers = http_get(url)
    try:
        return json.loads(body), headers
    except (ValueError, RecursionError):  # not JSON, or nested absurdly deep
        raise SourceError(f"{url.split('/')[2]} sent something that isn't valid data.") from None


def _seconds(value) -> Optional[float]:
    """A sensible number of seconds from a header, or None. Refuses NaN, infinity and negatives."""
    try:
        number = float(str(value).split(",")[0])
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number < 0:
        return None
    return min(number, 86400.0)


def _int(value) -> Optional[int]:
    s = _seconds(value)
    return None if s is None else int(s)


@dataclass
class Pacer:
    """Decides how long to wait before the next request.

    Polls at a steady interval, slows down as the daily allowance runs low so
    it lasts until the reset, obeys Retry-After, and backs off exponentially
    (with jitter) while a source is failing.
    """

    interval: float
    max_backoff: float = 600.0
    low_water: int = 60
    failures: int = field(default=0, init=False)

    def after_success(self, snapshot: Snapshot) -> float:
        self.failures = 0
        left, reset = snapshot.requests_left, snapshot.reset_seconds
        if left is not None and reset and left <= self.low_water:
            return max(self.interval, min(self.max_backoff, reset / max(1, left)))
        return self.interval

    def after_failure(self, error: SourceError, jitter: bool = True) -> float:
        self.failures += 1
        retry = error.retry_after
        if retry and math.isfinite(retry) and retry > 0:
            return max(self.interval, min(retry, 86400.0))
        delay = min(self.max_backoff, self.interval * 2 ** min(self.failures, 6))
        return delay * (random.uniform(0.85, 1.15) if jitter else 1.0)
