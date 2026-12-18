"""End-to-end prediction pipeline as pure functions (no I/O, no Streamlit).

The app layer fetches the raw payloads (cached), then calls
:func:`build_players`. Tests call the same function on recorded fixtures,
which is what the golden-output tests pin down.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import pandas as pd

import config as cfg
from fpl import data, explain, metrics, model
from fpl.data import GameweekInfo
from fpl.types import Bootstrap

log = logging.getLogger(__name__)


@dataclass
class Prediction:
    """Output of the pipeline."""

    players: pd.DataFrame  # one row per player: metrics + predictions
    team_fix: pd.DataFrame  # (team, fixture) rows for the upcoming GWs
    upcoming: list[int]  # up to 8 upcoming GWs (for the ticker)


def upcoming_gws(gw: GameweekInfo, n: int = 8) -> list[int]:
    """GWs from the next deadline onwards (``n`` of them, capped at GW38)."""
    start = gw.target or 1
    return [g for g in range(start, start + n) if g <= 38]


def recent_gws(gw: GameweekInfo) -> tuple[int, ...]:
    """Finished GWs whose live data feeds form and minutes metrics."""
    return tuple(gw.finished[-cfg.RECENT_GWS_TO_FETCH :])


def needs_last_season(gw: GameweekInfo) -> bool:
    """Early season: pad this season's sample with last season's totals."""
    return len(gw.finished) < 6


def last_season_candidates(players: pd.DataFrame) -> tuple[int, ...]:
    """Only regular-ish players, to keep the number of requests sensible."""
    return tuple(players.loc[players["now_cost"] >= 45, "id"].tolist())


def build_players(
    bootstrap: Bootstrap,
    fixtures: pd.DataFrame,
    live: pd.DataFrame,
    settings: model.ModelSettings,
    last_season: pd.DataFrame | None = None,
) -> Prediction:
    """Compute metrics and predictions for every player.

    Args:
        bootstrap: ``bootstrap-static`` payload.
        fixtures: output of :func:`fpl.data.parse_fixtures`.
        live: concatenated :func:`fpl.data.parse_live` frames for :func:`recent_gws`.
        settings: model settings.
        last_season: optional last-season totals (only used early in a season).
    """
    gw = data.gameweek_info(bootstrap)
    teams = data.teams_frame(bootstrap)
    players = data.players_frame(bootstrap)

    upcoming = upcoming_gws(gw)
    team_fix = metrics.team_fixture_table(fixtures, teams, upcoming, settings.home_advantage)
    team_summary = metrics.team_fixture_summary(team_fix, upcoming, teams["id"].tolist())

    window = list(recent_gws(gw))
    counts = metrics.team_fixture_counts(fixtures, window)
    recent = metrics.recent_metrics(players, live, counts, window)

    if last_season is not None and not needs_last_season(gw):
        last_season = None

    met = metrics.compute_player_metrics(
        players,
        recent,
        team_summary,
        int(bootstrap.get("total_players", 1)),
        n_finished=len(gw.finished),
        recency_weight=settings.recency_weight,
        last_season=last_season,
    )
    pred = model.predict(met, team_fix, upcoming, settings, n_finished=len(gw.finished))
    pred["why"] = explain.reasons_column(pred)  # display only; not a model input
    log.debug("built predictions for %d players, GWs %s", len(pred), upcoming[:5])
    return Prediction(players=pred, team_fix=team_fix, upcoming=upcoming)
