"""Parsers and gameweek/free-transfer logic."""

from __future__ import annotations

import pandas as pd
import pytest

from fpl import data
from tests.conftest import load_fixture


def test_gameweek_info(gw_info: data.GameweekInfo) -> None:
    assert gw_info.current == 15
    assert gw_info.next == 16
    assert gw_info.target == 16
    assert gw_info.finished[-1] == 15
    assert gw_info.last_season_name == "2025/26"
    assert not gw_info.is_preseason and not gw_info.is_season_over


def test_gameweek_info_preseason_and_season_end() -> None:
    events = [{"id": 1, "deadline_time": "2026-08-15T10:00:00Z", "is_next": True}]
    pre = data.gameweek_info({"events": events})
    assert pre.is_preseason and pre.target == 1
    done = data.gameweek_info({"events": [{"id": 38, "deadline_time": "2027-05-20T10:00:00Z", "is_current": True,
                                           "finished": True}]})  # fmt: skip
    assert done.is_season_over and done.target == 38


def test_parse_fixtures(fixtures_df: pd.DataFrame) -> None:
    assert {"team_h", "team_a", "team_h_difficulty", "event", "kickoff_time"} <= set(fixtures_df.columns)
    assert str(fixtures_df["event"].dtype) == "Int64"
    assert data.parse_fixtures([]).empty


def test_parse_live() -> None:
    live = data.parse_live(load_fixture("live_15"), 15)
    assert (live["gw"] == 15).all()
    assert live["expected_goals"].dtype == float
    assert len(live) > 600


def test_players_frame(bootstrap: dict) -> None:
    p = data.players_frame(bootstrap)
    assert p["team_code"].notna().all()
    assert set(p["position"]) == {"GK", "DEF", "MID", "FWD"}
    assert (p["price"] == p["now_cost"] / 10).all()
    assert list(p.columns).count("team_code") == 1


def test_parse_last_season() -> None:
    summary = {"history_past": [{"season_name": "2025/26", "minutes": 900, "total_points": 50, "starts": 10,
                                 "expected_goals": "1.5"}]}  # fmt: skip
    row = data.parse_last_season(summary, 7, "2025/26")
    assert row is not None and row["ls_xg"] == 1.5 and row["id"] == 7
    assert data.parse_last_season(summary, 7, "2024/25") is None


@pytest.mark.parametrize(
    ("current", "chips", "next_gw", "expected"),
    [
        ([], [], 2, 1),  # first week after starting
        ([{"event": 2, "event_transfers": 0}, {"event": 3, "event_transfers": 0}], [], 4, 3),  # banked two
        ([{"event": 2, "event_transfers": 3}], [], 3, 1),  # took hits: floor at 1
        ([{"event": 2, "event_transfers": 0}] * 1 + [{"event": g, "event_transfers": 0} for g in range(3, 12)], [], 12, 5),
        ([{"event": 2, "event_transfers": 0}, {"event": 3, "event_transfers": 5}], [{"event": 3, "name": "wildcard"}],
         4, 3),  # wildcard week doesn't consume
    ],
)  # fmt: skip
def test_estimate_free_transfers(current: list, chips: list, next_gw: int, expected: int) -> None:
    hist = {"current": current, "chips": chips}
    assert data.estimate_free_transfers(hist, {"started_event": 1}, next_gw) == expected


def test_estimate_free_transfers_fixture(gw_info: data.GameweekInfo) -> None:
    ft = data.estimate_free_transfers(load_fixture("entry_history"), load_fixture("entry"), gw_info.next)
    assert 1 <= ft <= 5
    assert data.estimate_free_transfers({}, {}, None) == 1
