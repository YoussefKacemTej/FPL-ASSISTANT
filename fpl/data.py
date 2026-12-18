"""Thin, cached wrappers around the public FPL API.

All functions are cached with ``st.cache_data`` for one hour, so navigating
between pages never re-downloads data. Network errors are converted into
:class:`FPLAPIError` so the UI can show a friendly message instead of a
stack trace.

Endpoints used
--------------
- ``bootstrap-static/``           players, teams, positions, gameweeks
- ``fixtures/``                   every fixture with FDR
- ``event/{gw}/live/``            every player's stats for one GW (bulk history)
- ``element-summary/{id}/``       one player's GW-by-GW history + fixtures
- ``entry/{id}/``                 a manager's team summary (bank, value)
- ``entry/{id}/history/``         a manager's GW history (transfers, chips)
- ``entry/{id}/event/{gw}/picks/`` a manager's 15 picks for one GW
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import pandas as pd
import requests
import streamlit as st
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from config import API_BASE, CACHE_TTL_SECONDS, POSITION_MAP, REQUEST_TIMEOUT


class FPLAPIError(RuntimeError):
    """Raised when the FPL API cannot be reached or returns an error."""


def _session() -> requests.Session:
    """Build a requests session with retry/backoff (the API rate-limits bursts)."""
    session = requests.Session()
    retry = Retry(
        total=3,
        backoff_factor=0.8,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET",),
    )
    session.mount("https://", HTTPAdapter(max_retries=retry, pool_maxsize=16))
    # A browser-like UA: the FPL CDN occasionally blocks default python UAs.
    session.headers.update({"User-Agent": "Mozilla/5.0 (personal FPL assistant)"})
    return session


_SESSION = _session()


def fetch_json(path: str) -> Any:
    """GET ``API_BASE/path`` and return parsed JSON.

    Raises:
        FPLAPIError: on network failure, non-200 status or invalid JSON.
    """
    url = f"{API_BASE}/{path.lstrip('/')}"
    try:
        resp = _SESSION.get(url, timeout=REQUEST_TIMEOUT)
    except requests.RequestException as exc:
        raise FPLAPIError(f"Could not reach the FPL API ({exc.__class__.__name__}).") from exc
    if resp.status_code == 404:
        raise FPLAPIError(f"Not found: {url}")
    if resp.status_code == 503:
        raise FPLAPIError("The FPL API is updating (HTTP 503). This happens around deadlines - try again shortly.")
    if not resp.ok:
        raise FPLAPIError(f"FPL API returned HTTP {resp.status_code} for {url}")
    try:
        return resp.json()
    except ValueError as exc:
        raise FPLAPIError(f"Invalid JSON from {url}") from exc


# --------------------------------------------------------------------------- #
# Raw cached endpoints
# --------------------------------------------------------------------------- #
@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner="Loading FPL data…")
def get_bootstrap() -> dict:
    """Players, teams, positions and gameweeks."""
    return fetch_json("bootstrap-static/")


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner="Loading fixtures…")
def get_fixtures() -> pd.DataFrame:
    """All fixtures of the season as a DataFrame (one row per match)."""
    data = fetch_json("fixtures/")
    df = pd.DataFrame(data)
    if df.empty:
        return df
    keep = [
        "id",
        "event",
        "team_h",
        "team_a",
        "team_h_difficulty",
        "team_a_difficulty",
        "kickoff_time",
        "finished",
        "started",
        "team_h_score",
        "team_a_score",
    ]
    df = df[[c for c in keep if c in df.columns]].copy()
    # Postponed / unscheduled fixtures have event = None -> keep as <NA>
    df["event"] = pd.to_numeric(df["event"], errors="coerce").astype("Int64")
    df["kickoff_time"] = pd.to_datetime(df["kickoff_time"], utc=True, errors="coerce")
    return df


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def get_event_live(gw: int) -> pd.DataFrame:
    """Every player's stats for one gameweek (one row per player).

    This single call replaces ~700 element-summary calls when we need recent
    form for everyone. Double-gameweek stats are already summed per GW.
    """
    return _live_uncached(gw)


def _live_uncached(gw: int) -> pd.DataFrame:
    """Download and parse ``event/{gw}/live/`` (no Streamlit cache, thread-safe)."""
    data = fetch_json(f"event/{gw}/live/")
    rows = []
    for el in data.get("elements", []):
        stats = el.get("stats", {})
        rows.append(
            {
                "id": el["id"],
                "gw": gw,
                "minutes": stats.get("minutes", 0),
                "total_points": stats.get("total_points", 0),
                "starts": stats.get("starts", 0),
                "bps": stats.get("bps", 0),
                "bonus": stats.get("bonus", 0),
                "saves": stats.get("saves", 0),
                "clean_sheets": stats.get("clean_sheets", 0),
                "defensive_contribution": stats.get("defensive_contribution", 0),
                "ict_index": float(stats.get("ict_index", 0) or 0),
                "expected_goals": float(stats.get("expected_goals", 0) or 0),
                "expected_assists": float(stats.get("expected_assists", 0) or 0),
                "expected_goal_involvements": float(stats.get("expected_goal_involvements", 0) or 0),
                "expected_goals_conceded": float(stats.get("expected_goals_conceded", 0) or 0),
            }
        )
    return pd.DataFrame(rows)


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner="Loading recent gameweeks…")
def get_recent_live(gws: tuple[int, ...]) -> pd.DataFrame:
    """Concatenate live stats for several GWs (fetched in parallel)."""
    if not gws:
        return pd.DataFrame()
    with ThreadPoolExecutor(max_workers=4) as pool:
        frames = list(pool.map(_live_uncached, gws))
    frames = [f for f in frames if not f.empty]
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def get_element_summary(player_id: int) -> dict:
    """One player's per-GW history, upcoming fixtures and past seasons."""
    return fetch_json(f"element-summary/{player_id}/")


@st.cache_data(ttl=12 * CACHE_TTL_SECONDS, show_spinner="Fetching last season's data (one-off, ~30s)…")
def get_last_season_totals(player_ids: tuple[int, ...], season_name: str) -> pd.DataFrame:
    """Last-season totals for many players (used only early in a season).

    ``season_name`` (e.g. "2025/26") is the season to extract; it is part of
    the cache key so the data is refreshed when a new season starts.
    """

    def one(pid: int) -> dict | None:
        try:
            summary = fetch_json(f"element-summary/{pid}/")
        except FPLAPIError:
            return None
        for season in summary.get("history_past", []):
            if season.get("season_name") == season_name:
                return {
                    "id": pid,
                    "ls_minutes": season.get("minutes", 0),
                    "ls_points": season.get("total_points", 0),
                    "ls_starts": season.get("starts", 0),
                    "ls_xg": float(season.get("expected_goals", 0) or 0),
                    "ls_xa": float(season.get("expected_assists", 0) or 0),
                    "ls_xgc": float(season.get("expected_goals_conceded", 0) or 0),
                    "ls_cs": season.get("clean_sheets", 0),
                    "ls_saves": season.get("saves", 0),
                    "ls_bps": season.get("bps", 0),
                    "ls_ict": float(season.get("ict_index", 0) or 0),
                    "ls_dc": season.get("defensive_contribution", 0),
                }
        return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        rows = [r for r in pool.map(one, player_ids) if r]
    return pd.DataFrame(rows)


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner="Loading your team…")
def get_entry(team_id: int) -> dict:
    """Manager summary: name, overall rank, last-deadline bank and value."""
    return fetch_json(f"entry/{team_id}/")


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def get_entry_history(team_id: int) -> dict:
    """Manager's GW-by-GW history (transfers made, chips played)."""
    return fetch_json(f"entry/{team_id}/history/")


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner="Loading your picks…")
def get_picks(team_id: int, gw: int) -> dict:
    """Manager's 15 picks for a gameweek (public data = picks at that GW's deadline)."""
    return fetch_json(f"entry/{team_id}/event/{gw}/picks/")


# --------------------------------------------------------------------------- #
# Parsed helpers
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class GameweekInfo:
    """Which gameweeks matter right now."""

    current: int | None  # GW in progress / last started (None pre-season)
    next: int | None  # next GW with an open deadline (None after GW38)
    next_deadline: datetime | None
    finished: list[int]  # GWs whose matches are all finished
    last_season_name: str  # e.g. "2025/26" (for season-start blending)

    @property
    def target(self) -> int | None:
        """The GW we predict for: the next deadline (or current if season over)."""
        return self.next if self.next is not None else self.current


def gameweek_info(bootstrap: dict) -> GameweekInfo:
    """Detect current/next gameweek and finished gameweeks from bootstrap."""
    events = bootstrap.get("events", [])
    current = next((e["id"] for e in events if e.get("is_current")), None)
    nxt = next((e for e in events if e.get("is_next")), None)
    finished = [e["id"] for e in events if e.get("finished")]
    deadline = None
    if nxt and nxt.get("deadline_time"):
        deadline = datetime.fromisoformat(nxt["deadline_time"].replace("Z", "+00:00"))

    # Infer the season from the first deadline, e.g. Aug 2026 -> 2026/27
    first = events[0]["deadline_time"] if events else datetime.now(UTC).isoformat()
    start_year = int(first[:4])
    last_season = f"{start_year - 1}/{str(start_year)[-2:]}"
    return GameweekInfo(
        current=current,
        next=nxt["id"] if nxt else None,
        next_deadline=deadline,
        finished=finished,
        last_season_name=last_season,
    )


def players_frame(bootstrap: dict) -> pd.DataFrame:
    """Flatten bootstrap ``elements`` into a typed DataFrame with team info."""
    players = pd.DataFrame(bootstrap["elements"])
    teams = teams_frame(bootstrap)

    numeric = [
        "ep_next",
        "ep_this",
        "form",
        "points_per_game",
        "selected_by_percent",
        "ict_index",
        "influence",
        "creativity",
        "threat",
        "expected_goals",
        "expected_assists",
        "expected_goal_involvements",
        "expected_goals_conceded",
    ]
    for col in numeric:
        if col in players.columns:
            players[col] = pd.to_numeric(players[col], errors="coerce").fillna(0.0)
    if "defensive_contribution" not in players.columns:  # older seasons
        players["defensive_contribution"] = 0

    players["position"] = players["element_type"].map(POSITION_MAP)
    players = players[players["position"].notna()].copy()  # drop non-player types
    players["price"] = players["now_cost"] / 10.0
    players["chance_of_playing_next_round"] = pd.to_numeric(players["chance_of_playing_next_round"], errors="coerce")
    players["photo_code"] = players["photo"].astype(str).str.replace(".jpg", "", regex=False)

    # Elements already carry `team_code` in recent seasons; take it from teams
    # instead so the column always exists exactly once.
    players = players.drop(columns=["team_code"], errors="ignore").merge(
        teams[["id", "name", "short_name", "code"]].rename(
            columns={"id": "team", "name": "team_name", "short_name": "team_short", "code": "team_code"}
        ),
        on="team",
        how="left",
    )
    return players


def teams_frame(bootstrap: dict) -> pd.DataFrame:
    """Teams as a DataFrame."""
    return pd.DataFrame(bootstrap["teams"])


def estimate_free_transfers(history: dict, entry: dict, next_gw: int | None) -> int:
    """Estimate free transfers available for the next deadline.

    The public API does not expose this, so we replay the rules: you get one
    free transfer per GW, unused ones roll over (max 5), and wildcard / free
    hit weeks do not consume them. One-off top-ups announced by FPL are not
    visible here - you can override the number in the UI.
    """
    if next_gw is None:
        return 1
    started = entry.get("started_event") or 1
    chips = {c["event"]: c["name"] for c in history.get("chips", [])}
    transfers = {h["event"]: h.get("event_transfers", 0) for h in history.get("current", [])}
    ft = 0
    for gw in range(started + 1, next_gw + 1):
        # A free transfer is banked before each deadline after your first GW
        ft = min(ft + 1, 5)
        if gw == next_gw:
            break
        if chips.get(gw) in ("wildcard", "freehit"):
            continue
        ft = max(ft - transfers.get(gw, 0), 0)
    return max(ft, 1)
