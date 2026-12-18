"""Plain HTTP client for the public FPL API (no Streamlit, no caching).

Caching belongs to the caller: the Streamlit app wraps these methods in
``st.cache_data`` (see :mod:`appkit.cache`), tests replay recorded JSON, and a
CLI or another backend can use the client as-is.

Endpoints
---------
- ``bootstrap-static/``            players, teams, positions, gameweeks
- ``fixtures/``                    every fixture with FDR
- ``event/{gw}/live/``             every player's stats for one GW (bulk history)
- ``element-summary/{id}/``        one player's GW-by-GW history + fixtures
- ``entry/{id}/``                  a manager's team summary (bank, value)
- ``entry/{id}/history/``          a manager's GW history (transfers, chips)
- ``entry/{id}/event/{gw}/picks/`` a manager's 15 picks for one GW
- ``leagues-classic/{id}/standings/`` a classic mini-league table
"""

from __future__ import annotations

import logging
from typing import Any, cast

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from config import API_BASE, REQUEST_TIMEOUT
from fpl.types import Bootstrap, Entry, EntryHistory, Picks

log = logging.getLogger(__name__)


# --------------------------------------------------------------------------- #
# Errors
# --------------------------------------------------------------------------- #
class FPLAPIError(RuntimeError):
    """Base class: the FPL API could not give us what we asked for."""

    #: Short title the UI shows above the message.
    title = "FPL API error"
    #: Whether retrying in a moment is likely to help.
    retryable = True


class NetworkError(FPLAPIError):
    """The API could not be reached (DNS, timeout, connection reset)."""

    title = "Can't reach the FPL API"


class GameUpdating(FPLAPIError):
    """FPL is processing a gameweek transition ("The game is being updated")."""

    title = "The game is being updated"


class RateLimited(FPLAPIError):
    """Too many requests (HTTP 429) even after backing off."""

    title = "Rate limited by FPL"


class NotFound(FPLAPIError):
    """HTTP 404: wrong team / league id, or data that is not public yet."""

    title = "Not found"
    retryable = False


class BadResponse(FPLAPIError):
    """Any other non-200 status or unparsable body."""


_UPDATING_MARKERS = ("game is being updated", "game is updating")


# --------------------------------------------------------------------------- #
# Client
# --------------------------------------------------------------------------- #
def build_session(retries: int = 3, backoff: float = 0.8) -> requests.Session:
    """A requests session with retry/backoff (the API rate-limits bursts)."""
    session = requests.Session()
    retry = Retry(
        total=retries,
        backoff_factor=backoff,
        status_forcelist=(429, 500, 502, 504),  # 503 = "updating": surface it, don't hammer
        allowed_methods=("GET",),
        raise_on_status=False,
    )
    session.mount("https://", HTTPAdapter(max_retries=retry, pool_maxsize=16))
    # A browser-like UA: the FPL CDN occasionally blocks default python UAs.
    session.headers.update({"User-Agent": "Mozilla/5.0 (personal FPL assistant)"})
    return session


class FPLClient:
    """Typed access to the FPL endpoints the app uses.

    Args:
        session: optional pre-built session (e.g. shared via ``st.cache_resource``).
        base_url: API root, overridable for tests.
        timeout: per-request timeout in seconds.
    """

    def __init__(
        self,
        session: requests.Session | None = None,
        base_url: str = API_BASE,
        timeout: float = REQUEST_TIMEOUT,
    ) -> None:
        self.session = session or build_session()
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    # ---- transport ------------------------------------------------------- #
    def get_json(self, path: str) -> Any:
        """GET ``base_url/path`` and return parsed JSON, raising typed errors."""
        url = f"{self.base_url}/{path.lstrip('/')}"
        try:
            resp = self.session.get(url, timeout=self.timeout)
        except requests.RequestException as exc:
            log.warning("network error for %s: %s", url, exc)
            raise NetworkError(f"Could not reach the FPL API ({exc.__class__.__name__}).") from exc
        body_head = resp.text[:200].lower() if resp.text else ""
        if resp.status_code == 503 or any(m in body_head for m in _UPDATING_MARKERS):
            log.info("FPL is updating (%s)", url)
            raise GameUpdating("FPL is processing the latest gameweek. This usually takes a few minutes.")
        if resp.status_code == 404:
            raise NotFound(f"Nothing at {path}. Check the ID, or the data may not be public yet.")
        if resp.status_code == 429:
            raise RateLimited("FPL is limiting requests. Wait a minute and retry.")
        if not resp.ok:
            log.warning("HTTP %s for %s", resp.status_code, url)
            raise BadResponse(f"FPL API returned HTTP {resp.status_code} for {path}.")
        try:
            return resp.json()
        except ValueError as exc:
            raise BadResponse(f"Invalid JSON from {path}.") from exc

    # ---- endpoints ------------------------------------------------------- #
    def bootstrap(self) -> Bootstrap:
        return cast(Bootstrap, self.get_json("bootstrap-static/"))

    def fixtures_raw(self) -> list[dict[str, Any]]:
        return cast(list[dict[str, Any]], self.get_json("fixtures/"))

    def event_live_raw(self, gw: int) -> dict[str, Any]:
        return cast(dict[str, Any], self.get_json(f"event/{int(gw)}/live/"))

    def element_summary(self, player_id: int) -> dict[str, Any]:
        return cast(dict[str, Any], self.get_json(f"element-summary/{int(player_id)}/"))

    def entry(self, team_id: int) -> Entry:
        return cast(Entry, self.get_json(f"entry/{int(team_id)}/"))

    def entry_history(self, team_id: int) -> EntryHistory:
        return cast(EntryHistory, self.get_json(f"entry/{int(team_id)}/history/"))

    def picks(self, team_id: int, gw: int) -> Picks:
        return cast(Picks, self.get_json(f"entry/{int(team_id)}/event/{int(gw)}/picks/"))

    def league_standings(self, league_id: int, page: int = 1) -> dict[str, Any]:
        return cast(
            dict[str, Any], self.get_json(f"leagues-classic/{int(league_id)}/standings/?page_standings={int(page)}")
        )
