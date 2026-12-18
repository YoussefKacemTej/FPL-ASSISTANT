"""Cached wrappers around :class:`fpl.api.FPLClient` for the Streamlit app.

One HTTP session per server process (``st.cache_resource``), one hour of
``st.cache_data`` per payload. Parsing happens inside the cached functions
so pages get ready-made DataFrames.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import streamlit as st

from config import CACHE_TTL_SECONDS
from fpl import data
from fpl.api import FPLAPIError, FPLClient
from fpl.types import Bootstrap, Entry, EntryHistory, Picks

log = logging.getLogger(__name__)


@st.cache_resource(show_spinner=False)
def client() -> FPLClient:
    """Process-wide client (shares the connection pool between sessions)."""
    return FPLClient()


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def get_bootstrap() -> Bootstrap:
    """Players, teams, positions and gameweeks."""
    return client().bootstrap()


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def get_fixtures() -> pd.DataFrame:
    """All fixtures as a DataFrame."""
    return data.parse_fixtures(client().fixtures_raw())


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def get_event_live(gw: int) -> pd.DataFrame:
    """Every player's stats for one finished gameweek."""
    return data.parse_live(client().event_live_raw(gw), gw)


def _live_uncached(gw: int) -> pd.DataFrame:
    return data.parse_live(client().event_live_raw(gw), gw)


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def get_recent_live(gws: tuple[int, ...]) -> pd.DataFrame:
    """Live stats for several GWs, fetched in parallel."""
    if not gws:
        return pd.DataFrame()
    with ThreadPoolExecutor(max_workers=4) as pool:
        frames = [f for f in pool.map(_live_uncached, gws) if not f.empty]
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def get_element_summary(player_id: int) -> dict:
    """One player's per-GW history, upcoming fixtures and past seasons."""
    return client().element_summary(player_id)


@st.cache_data(ttl=12 * CACHE_TTL_SECONDS, show_spinner="Fetching last season's data (one-off, ~30s)…")
def get_last_season_totals(player_ids: tuple[int, ...], season_name: str) -> pd.DataFrame:
    """Last-season totals for many players (used only early in a season)."""

    def one(pid: int) -> dict | None:
        try:
            return data.parse_last_season(client().element_summary(pid), pid, season_name)
        except FPLAPIError as exc:
            log.info("no last-season data for %s: %s", pid, exc)
            return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        rows = [r for r in pool.map(one, player_ids) if r]
    return pd.DataFrame(rows)


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def get_entry(team_id: int) -> Entry:
    return client().entry(team_id)


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def get_entry_history(team_id: int) -> EntryHistory:
    return client().entry_history(team_id)


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def get_picks(team_id: int, gw: int) -> Picks:
    return client().picks(team_id, gw)


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def get_league(league_id: int) -> dict:
    """First page (up to 50 managers) of a classic league."""
    return client().league_standings(league_id)


@st.cache_data(ttl=CACHE_TTL_SECONDS, show_spinner=False)
def get_many_picks(team_ids: tuple[int, ...], gw: int) -> dict[int, Picks | None]:
    """Picks for many managers (mini-league view), in parallel. Missing = None."""

    def one(tid: int) -> tuple[int, Picks | None]:
        try:
            return tid, client().picks(tid, gw)
        except FPLAPIError as exc:
            log.info("picks unavailable for %s: %s", tid, exc)
            return tid, None

    with ThreadPoolExecutor(max_workers=4) as pool:
        return dict(pool.map(one, team_ids))


def clear() -> None:
    """Drop every cached payload (the sidebar 'Refresh data' button)."""
    st.cache_data.clear()
