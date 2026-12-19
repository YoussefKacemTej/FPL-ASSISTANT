"""Metrics and the scoring model."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

import config as cfg
from fpl import metrics, model


def _teams() -> pd.DataFrame:
    return pd.DataFrame({"id": [1, 2, 3], "short_name": ["AAA", "BBB", "CCC"]})


def _fixtures() -> pd.DataFrame:
    # GW10: 1 v 2 ; GW11: 1 v 3 and 2 v 1 (team 1 double, team 3 single) ; GW12: nobody (blank)
    return pd.DataFrame({
        "event": pd.array([10, 11, 11], dtype="Int64"), "team_h": [1, 1, 2], "team_a": [2, 3, 1],
        "team_h_difficulty": [2, 3, 4], "team_a_difficulty": [4, 3, 2],
        "kickoff_time": pd.to_datetime(["2026-12-01", "2026-12-08", "2026-12-09"], utc=True),
    })  # fmt: skip


def test_fdr_home_away_adjustment() -> None:
    tf = metrics.team_fixture_table(_fixtures(), _teams(), [10], home_advantage=0.3)
    home = tf[(tf["team"] == 1)].iloc[0]
    away = tf[(tf["team"] == 2)].iloc[0]
    assert home["adj_fdr"] == pytest.approx(1.7)
    assert away["adj_fdr"] == pytest.approx(4.3)
    assert 0 <= away["ease"] < home["ease"] <= 1


def test_blank_and_double_detection() -> None:
    tf = metrics.team_fixture_table(_fixtures(), _teams(), [11, 12, 10])
    summary = metrics.team_fixture_summary(tf, [11, 12, 10], [1, 2, 3]).set_index("team")
    assert summary.loc[1, "double_next"] and summary.loc[1, "n_fix_next"] == 2
    assert summary.loc[3, "n_fix_next"] == 1 and not summary.loc[3, "double_next"]
    assert summary.loc[1, "blanks_5"] == 1  # GW12
    assert "BLANK" in summary.loc[1, "next5_str"]
    assert " + " in summary.loc[1, "next_opp"]


def test_fixture_label() -> None:
    assert metrics.fixture_label("ARS", True) == "ARS (H)"
    assert metrics.fixture_label("ARS", False) == "ARS (A)"


def test_per90_shrinkage() -> None:
    one_goal_cameo = metrics._per90(pd.Series([1.0]), pd.Series([10.0]))[0]
    assert one_goal_cameo == pytest.approx(90 / (10 + cfg.PER90_SHRINK_MINUTES))
    assert one_goal_cameo < 0.5


def test_minutes_reliability_counts_double_gameweeks() -> None:
    players = pd.DataFrame({"id": [1, 2], "team": [1, 3]})
    live = pd.DataFrame({
        "id": [1, 1, 2, 2], "gw": [10, 11, 10, 11], "minutes": [90, 90, 0, 90], "total_points": [6, 2, 0, 3],
        "expected_goals": 0.0, "expected_assists": 0.0, "expected_goals_conceded": 0.0, "ict_index": 0.0,
        "bps": 0, "saves": 0, "defensive_contribution": 0, "clean_sheets": 0,
    })  # fmt: skip
    counts = metrics.team_fixture_counts(_fixtures(), [10, 11])
    rec = metrics.recent_metrics(players, live, counts, [10, 11]).set_index("id")
    # team 1 had 3 matches (180 + 90 = 270 possible), played 180
    assert rec.loc[1, "mins_rel"] == pytest.approx(180 / 270)
    assert rec.loc[1, "form5"] == pytest.approx(4.0)
    assert rec.loc[2, "apps5"] == 1


def test_recent_metrics_without_data() -> None:
    rec = metrics.recent_metrics(pd.DataFrame({"id": [1], "team": [1]}), pd.DataFrame(), pd.DataFrame(), [])
    assert rec["form5"].iloc[0] == 0 and np.isnan(rec["mins_rel"].iloc[0])


@pytest.mark.parametrize(("pct", "tag"), [(30, "Template"), (12, "Popular"), (7, "Balanced"), (2, "Differential")])
def test_ownership_tags(pct: float, tag: str) -> None:
    assert metrics.ownership_tag(pct) == tag
    assert metrics.ownership_tags(pd.Series([pct])).iloc[0] == tag


@pytest.mark.parametrize("net", [-1.0, -0.3, 0.0, 0.25, 0.5])
def test_momentum_vectorised_matches_scalar(net: float) -> None:
    assert metrics.momentum_tags(pd.Series([net])).iloc[0] == metrics.momentum_tag(net)


def test_base_availability() -> None:
    df = pd.DataFrame({"status": ["a", "d", "i", "a"], "chance_of_playing_next_round": [np.nan, np.nan, np.nan, 75.0]})
    assert metrics.base_availability(df).tolist() == [1.0, 0.5, 0.0, 0.75]


def test_availability_recovery() -> None:
    a0 = pd.Series([0.0, 0.5, 0.0])
    status = pd.Series(["i", "d", "u"])
    assert model.availability_by_horizon(a0, status, 0).tolist() == [0.0, 0.5, 0.0]
    k2 = model.availability_by_horizon(a0, status, 2)
    assert k2.iloc[0] == pytest.approx(0.5) and k2.iloc[1] == pytest.approx(0.75) and k2.iloc[2] == 0.0
    assert model.availability_by_horizon(a0, status, cfg.RECOVERY_GWS).iloc[0] == 1.0


def test_predictions_shape(players: pd.DataFrame) -> None:
    assert players["pred_next"].between(0, 25).all()
    assert (players["pred_next5"] >= players["pred_next"] - 1e-9).all()
    injured = players[players["status"].isin(["i", "s"]) & players["chance_of_playing_next_round"].fillna(0).eq(0)]
    assert (injured["pred_next"] == 0).all()
    assert players["quality"].between(0, 1).all()


def test_early_season_blend_uses_ep_next(players: pd.DataFrame, prediction) -> None:
    feats = {f"n_{f}" for f in cfg.FEATURES}
    met = players.drop(columns=[c for c in players.columns if c.startswith(("xp_", "pred_", "rank_")) or c in feats])
    early = model.predict(met, prediction.team_fix, prediction.upcoming, model.ModelSettings(), n_finished=0)
    assert (early["data_weight"] == 0).all()
    assert np.allclose(early["pred_next"], early["ep_next"].round(2), atol=0.01)
    mid = model.predict(met, prediction.team_fix, prediction.upcoming, model.ModelSettings(), n_finished=2)
    assert mid["data_weight"].iloc[0] == pytest.approx(0.5)


def test_score_breakdown_sums_to_quality(players: pd.DataFrame) -> None:
    row = players.nlargest(1, "pred_next").iloc[0]
    bd = model.score_breakdown(row, model.ModelSettings().weights)
    assert bd["contribution"].sum() == pytest.approx(row["quality"], abs=1e-9)
    assert bd["weight"].sum() == pytest.approx(1.0)


def test_settings_roundtrip_and_presets() -> None:
    base = model.ModelSettings()
    assert model.ModelSettings.from_json(base.to_json()) == base
    assert base.to_query() == "" and model.ModelSettings.from_query("") == base
    assert base.matches_preset() == "balanced"
    for name in cfg.PRESETS:
        s = model.ModelSettings.from_preset(name)
        assert model.ModelSettings.from_query(s.to_query()) == s
        assert s.matches_preset() == name
    custom = model.ModelSettings()
    custom.weights["FWD"]["xg90"] = 0.5
    assert custom.matches_preset() is None
    assert custom.diff(base) == {"weights": {"FWD": {"xg90": 0.5}}}


def test_settings_from_json_tolerates_partial_and_unknown_keys() -> None:
    s = model.ModelSettings.from_json('{"home_advantage": 0.5, "weights": {"GK": {"saves90": 0.4}}, "nope": 1}')
    assert s.home_advantage == 0.5 and s.weights["GK"]["saves90"] == 0.4
    assert s.weights["FWD"] == cfg.DEFAULT_WEIGHTS["FWD"]
    with pytest.raises(ValueError):
        model.ModelSettings.from_query("!!not-a-token!!")
    with pytest.raises(ValueError):
        model.ModelSettings.from_json("[1, 2]")


def test_presets_change_rankings(players: pd.DataFrame, prediction, bootstrap, fixtures_df, live_df) -> None:
    from fpl import pipeline

    nailed = pipeline.build_players(bootstrap, fixtures_df, live_df, model.ModelSettings.from_preset("nailed")).players
    rot = players["mins_rel"] < 0.5
    assert nailed.loc[rot, "pred_next"].sum() < players.loc[rot, "pred_next"].sum()
