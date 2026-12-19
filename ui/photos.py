"""Player photo URLs that actually load.

The Premier League moved its image CDN for 2025/26: the legacy
``/premierleague/photos/.../p{code}.png`` path now returns 403 for many
players (Alisson, for example), while the new ``/premierleague25/`` path covers
almost everyone. A few players exist only on one of the two, and some on
neither. We probe each player's photo once (HEAD, in parallel), remember the
first URL that answers 200 and fall back to a neutral silhouette.

Probing never blocks a page for long: small sets (cards, the pitch) are
resolved inline in parallel, big tables use whatever is known already and warm
the rest in a background thread. A network error is not treated as "missing":
the primary URL is used and the player is probed again later.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor

import requests

import config as cfg

log = logging.getLogger(__name__)

_TTL = 24 * 3600
_TIMEOUT = 4
_WORKERS = 24
_INLINE_LIMIT = 40  # resolve inline up to this many unknown codes

_cache: dict[str, tuple[str, float]] = {}
_lock = threading.Lock()
_warming = threading.Event()
_local = threading.local()


def _session() -> requests.Session:
    s = getattr(_local, "session", None)
    if s is None:
        s = requests.Session()
        s.headers["User-Agent"] = "Mozilla/5.0 (fpl-assistant)"
        _local.session = s
    return s


def candidates(code: str) -> list[str]:
    return [tpl.format(code=code) for tpl in cfg.PHOTO_URLS]


def _probe(code: str) -> str | None:
    """First candidate answering 200, the placeholder if all are 403/404, None on network trouble."""
    for url in candidates(code):
        try:
            resp = _session().request("HEAD", url, timeout=_TIMEOUT, allow_redirects=True)
        except Exception:  # offline, DNS, timeouts, tests' network guard
            return None
        if resp.status_code == 200:
            return url
        if resp.status_code not in (403, 404):
            return None  # CDN hiccup: don't conclude anything
    return cfg.PHOTO_PLACEHOLDER


def _known(code: str) -> str | None:
    hit = _cache.get(code)
    if hit and time.monotonic() - hit[1] < _TTL:
        return hit[0]
    return None


def _resolve_many(codes: list[str]) -> None:
    with ThreadPoolExecutor(_WORKERS) as pool:
        for code, url in zip(codes, pool.map(_probe, codes), strict=True):
            if url is not None:
                with _lock:
                    _cache[code] = (url, time.monotonic())


def _norm(code: object) -> str:
    return str(code).removesuffix(".jpg").removeprefix("p")


def resolve(codes: Iterable[object]) -> None:
    """Make sure the given photo codes are known (inline if few, background otherwise)."""
    unknown = list(dict.fromkeys(c for c in map(_norm, codes) if c and _known(c) is None))
    if not unknown:
        return
    if len(unknown) <= _INLINE_LIMIT:
        _resolve_many(unknown)
    else:
        warm(unknown)


def warm(codes: Iterable[object]) -> None:
    """Probe codes in a daemon thread (one warm-up at a time)."""
    todo = [c for c in map(_norm, codes) if c and _known(c) is None]
    if not todo or _warming.is_set():
        return
    _warming.set()

    def run() -> None:
        try:
            _resolve_many(list(dict.fromkeys(todo)))
        except Exception:  # never let a warm-up crash the app
            log.exception("photo warm-up failed")
        finally:
            _warming.clear()

    threading.Thread(target=run, name="photo-warm", daemon=True).start()


def url(code: object) -> str:
    """Best known URL for a photo code (primary CDN until probed)."""
    c = _norm(code)
    return _known(c) or candidates(c)[0]
