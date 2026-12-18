"""Builds the shared app context (data + predictions) used by every page.

Everything heavy is cached, so calling :func:`get_context` on each page is
cheap after the first load. Predictions are cached per model-settings JSON,
so moving a weight slider recomputes only the model step.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd
import streamlit as st

import config as cfg
from fpl import data, metrics, model
from fpl.data import GameweekInfo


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


SETTINGS_KEY = "model_settings_json"


def current_settings() -> model.ModelSettings:
    """Read model settings from the sidebar widgets (or defaults)."""
    s = model.ModelSettings()
    ss = st.session_state
    for pos in cfg.POSITIONS:
        for feat in cfg.FEATURES:
            key = f"w_{pos}_{feat}"
            if key in ss:
                s.weights[pos][feat] = float(ss[key])
        if f"fw_{pos}" in ss:
            s.fixture_weight[pos] = float(ss[f"fw_{pos}"])
        if f"up_{pos}" in ss:
            s.upside[pos] = float(ss[f"up_{pos}"])
    for name in cfg.DEFAULT_GLOBAL:
        if f"g_{name}" in ss:
            setattr(s, name, float(ss[f"g_{name}"]))
    return s


@st.cache_data(ttl=cfg.CACHE_TTL_SECONDS, show_spinner="Crunching player metrics…")
def _build_players(settings_json: str, use_last_season: bool) -> tuple[pd.DataFrame, pd.DataFrame, list[int]]:
    """Fetch data and compute metrics + predictions (cached per settings)."""
    settings = model.ModelSettings.from_json(settings_json)
    boot = data.get_bootstrap()
    gw = data.gameweek_info(boot)
    fixtures = data.get_fixtures()
    teams = data.teams_frame(boot)
    players = data.players_frame(boot)

    # Upcoming GWs: from the next deadline onwards (8 for the ticker)
    start = gw.target or 1
    upcoming = [g for g in range(start, start + 8) if g <= 38]
    team_fix = metrics.team_fixture_table(fixtures, teams, upcoming, settings.home_advantage)
    team_summary = metrics.team_fixture_summary(team_fix, upcoming, teams["id"].tolist())

    # Recent form from the last few finished GWs (bulk live endpoint)
    recent_gws = tuple(gw.finished[-cfg.RECENT_GWS_TO_FETCH :])
    live = data.get_recent_live(recent_gws)
    counts = metrics.team_fixture_counts(fixtures, list(recent_gws))
    recent = metrics.recent_metrics(players, live, counts, list(recent_gws))

    last_season = None
    if use_last_season and len(gw.finished) < 6:
        # Only regular-ish players to keep the number of requests sensible
        ids = tuple(players.loc[players["now_cost"] >= 45, "id"].tolist())
        last_season = data.get_last_season_totals(ids, gw.last_season_name)

    met = metrics.compute_player_metrics(
        players,
        recent,
        team_summary,
        int(boot.get("total_players", 1)),
        n_finished=len(gw.finished),
        recency_weight=settings.recency_weight,
        last_season=last_season,
    )
    pred = model.predict(met, team_fix, upcoming, settings, n_finished=len(gw.finished))
    return pred, team_fix, upcoming


def get_context() -> AppContext:
    """Load (cached) data and predictions for the current settings.

    Shows an error and stops the page if the FPL API is unreachable.
    """
    settings = current_settings()
    try:
        boot = data.get_bootstrap()
        players, team_fix, upcoming = _build_players(
            settings.to_json(), bool(st.session_state.get("use_last_season", True))
        )
        fixtures = data.get_fixtures()
    except data.FPLAPIError as exc:
        st.error(f"⚠️ {exc}")
        if st.button("Retry"):
            st.cache_data.clear()
            st.rerun()
        st.stop()
    return AppContext(
        players=players,
        teams=data.teams_frame(boot),
        fixtures=fixtures,
        team_fix=team_fix,
        gw=data.gameweek_info(boot),
        upcoming_gws=upcoming,
        settings=settings,
        total_managers=int(boot.get("total_players", 0)),
    )
