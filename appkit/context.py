"""Builds the shared :class:`AppContext` (data + predictions) every page uses.

The heavy work is :func:`_build` - cached per (model settings, last-season
flag) - so switching pages costs a cache lookup and
moving a setting recomputes only the model, not the downloads.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

import pandas as pd
import streamlit as st

import config as cfg
from appkit import cache
from appkit import settings as app_settings
from fpl import data, model, pipeline
from fpl.api import FPLAPIError
from fpl.data import GameweekInfo
from ui import components as ui

log = logging.getLogger(__name__)


@dataclass
class AppContext:
    """Everything a page needs."""

    players: pd.DataFrame  # one row per player: metrics + predictions
    teams: pd.DataFrame
    fixtures: pd.DataFrame  # raw fixtures
    team_fix: pd.DataFrame  # (team, fixture) rows for upcoming GWs
    gw: GameweekInfo
    upcoming_gws: list[int]  # up to 8 upcoming GWs (for the ticker)
    settings: model.ModelSettings
    total_managers: int

    @property
    def by_id(self) -> pd.DataFrame:
        return self.players.set_index("id", drop=False)


def _inputs() -> tuple[dict, pd.DataFrame, pd.DataFrame]:
    boot = cache.get_bootstrap()
    gw = data.gameweek_info(boot)
    fixtures = cache.get_fixtures()
    live = cache.get_recent_live(pipeline.recent_gws(gw))
    return dict(boot), fixtures, live


@st.cache_data(ttl=cfg.CACHE_TTL_SECONDS, show_spinner=False, max_entries=12)
def _build(settings_json: str, use_last_season: bool) -> pipeline.Prediction:
    """Metrics + predictions for one settings combination (cached).

    The raw payloads are cached with the same TTL, so both expire together.
    """
    settings = model.ModelSettings.from_json(settings_json)
    boot, fixtures, live = _inputs()
    gw = data.gameweek_info(boot)
    last_season = None
    if use_last_season and pipeline.needs_last_season(gw):
        ids = pipeline.last_season_candidates(data.players_frame(boot))
        last_season = cache.get_last_season_totals(ids, gw.last_season_name)
    t0 = time.perf_counter()
    pred = pipeline.build_players(boot, fixtures, live, settings, last_season)
    log.info("model build %.2fs (settings %s)", time.perf_counter() - t0, settings.matches_preset() or "custom")
    return pred


def build_for(settings: model.ModelSettings) -> pipeline.Prediction:
    """Predictions for arbitrary settings (presets backtest, 'what changed' preview)."""
    return _build(settings.to_json(), app_settings.use_last_season())


def get_context() -> AppContext:
    """Load (cached) data and predictions for the current settings.

    Shows a skeleton while building and a friendly error state (with retry)
    if the FPL API is unavailable; in that case the page stops.
    """
    settings = app_settings.get_settings()
    placeholder = st.empty()
    placeholder.html(ui.SKELETON_HTML)
    try:
        boot = cache.get_bootstrap()
        pred = _build(settings.to_json(), app_settings.use_last_season())
        fixtures = cache.get_fixtures()
    except FPLAPIError as exc:
        log.warning("context build failed: %s", exc)
        placeholder.empty()
        if ui.error_state(exc, key="ctx_retry"):
            cache.clear()
            st.rerun()
        st.stop()
    placeholder.empty()
    return AppContext(
        players=pred.players,
        teams=data.teams_frame(boot),
        fixtures=fixtures,
        team_fix=pred.team_fix,
        gw=data.gameweek_info(boot),
        upcoming_gws=pred.upcoming,
        settings=settings,
        total_managers=int(boot.get("total_players", 0)),
    )
