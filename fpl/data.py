"""Pure parsers that turn raw FPL API payloads into typed DataFrames.

Nothing here does I/O or caching: :mod:`fpl.api` fetches, the app layer
(:mod:`appkit.cache`) caches, and these functions only reshape data, which
keeps them fast to test against recorded fixtures.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import pandas as pd

from config import MAX_FREE_TRANSFERS, POSITION_MAP
from fpl.api import FPLAPIError  # re-exported for backwards compatibility
from fpl.types import Bootstrap, Entry, EntryHistory

__all__ = [
    "FPLAPIError",
    "GameweekInfo",
    "estimate_free_transfers",
    "gameweek_info",
    "parse_fixtures",
    "parse_last_season",
    "parse_live",
    "players_frame",
    "teams_frame",
]

log = logging.getLogger(__name__)

FIXTURE_COLUMNS = [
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

LIVE_INT_STATS = [
    "minutes",
    "total_points",
    "starts",
    "bps",
    "bonus",
    "saves",
    "clean_sheets",
    "defensive_contribution",
]
LIVE_FLOAT_STATS = [
    "ict_index",
    "expected_goals",
    "expected_assists",
    "expected_goal_involvements",
    "expected_goals_conceded",
]


def parse_fixtures(raw: list[dict[str, Any]]) -> pd.DataFrame:
    """All fixtures of the season, one row per match.

    Postponed / unscheduled fixtures keep ``event`` as ``<NA>``.
    """
    df = pd.DataFrame(raw)
    if df.empty:
        return df
    df = df[[c for c in FIXTURE_COLUMNS if c in df.columns]].copy()
    df["event"] = pd.to_numeric(df["event"], errors="coerce").astype("Int64")
    df["kickoff_time"] = pd.to_datetime(df["kickoff_time"], utc=True, errors="coerce")
    return df


def parse_live(raw: dict[str, Any], gw: int) -> pd.DataFrame:
    """Every player's stats for one gameweek from ``event/{gw}/live/``.

    Double-gameweek stats are already summed per GW by the API.
    """
    rows = []
    for el in raw.get("elements", []):
        stats = el.get("stats", {})
        row: dict[str, Any] = {"id": el["id"], "gw": gw}
        for key in LIVE_INT_STATS:
            row[key] = stats.get(key, 0)
        for key in LIVE_FLOAT_STATS:
            row[key] = float(stats.get(key, 0) or 0)
        rows.append(row)
    return pd.DataFrame(rows)


def parse_last_season(summary: dict[str, Any], player_id: int, season_name: str) -> dict[str, Any] | None:
    """Last-season totals for one player from ``element-summary``, if present."""
    for season in summary.get("history_past", []):
        if season.get("season_name") == season_name:
            return {
                "id": player_id,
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


# --------------------------------------------------------------------------- #
# Gameweeks
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class GameweekInfo:
    """Which gameweeks matter right now."""

    current: int | None  # GW in progress / last started (None pre-season)
    next: int | None  # next GW with an open deadline (None after GW38)
    next_deadline: datetime | None
    finished: list[int] = field(default_factory=list)  # GWs whose matches are all finished
    last_season_name: str = ""  # e.g. "2025/26" (for season-start blending)

    @property
    def target(self) -> int | None:
        """The GW we predict for: the next deadline (or current if season over)."""
        return self.next if self.next is not None else self.current

    @property
    def is_preseason(self) -> bool:
        return self.current is None

    @property
    def is_season_over(self) -> bool:
        return self.next is None and self.current is not None


def gameweek_info(bootstrap: Bootstrap) -> GameweekInfo:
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


# --------------------------------------------------------------------------- #
# Players & teams
# --------------------------------------------------------------------------- #
def teams_frame(bootstrap: Bootstrap) -> pd.DataFrame:
    """Teams as a DataFrame."""
    return pd.DataFrame(bootstrap["teams"])


def players_frame(bootstrap: Bootstrap) -> pd.DataFrame:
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


# --------------------------------------------------------------------------- #
# Manager helpers
# --------------------------------------------------------------------------- #
def estimate_free_transfers(history: EntryHistory, entry: Entry, next_gw: int | None) -> int:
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
        ft = min(ft + 1, MAX_FREE_TRANSFERS)
        if gw == next_gw:
            break
        if chips.get(gw) in ("wildcard", "freehit"):
            continue
        ft = max(ft - transfers.get(gw, 0), 0)
    return max(ft, 1)
