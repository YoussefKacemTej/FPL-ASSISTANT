"""Golden-output tests: refactors must not change predictions.

``tests/golden/baseline.json`` was produced by the pre-refactor (v1) code on
the recorded fixtures. Regenerate it only for an *intentional* model change
(``python scripts/update_golden.py``) and document before/after numbers.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from fpl import optimizer, pipeline

GOLDEN = json.loads((Path(__file__).parent / "golden" / "baseline.json").read_text())
TOL = 1e-6


def _records(players: pd.DataFrame, col: str, upcoming: list[int]) -> list[dict]:
    cols = ["id", "pred_next", "pred_next5", "quality"] + [f"xp_{g}" for g in upcoming[:5]]
    return players.nlargest(20, col)[cols].round(6).to_dict("records")


def test_upcoming_gws(prediction: pipeline.Prediction) -> None:
    assert prediction.upcoming == GOLDEN["upcoming"]


@pytest.mark.parametrize(("col", "key"), [("pred_next", "top_next"), ("pred_next5", "top_next5")])
def test_top20_predictions_unchanged(prediction: pipeline.Prediction, col: str, key: str) -> None:
    got = _records(prediction.players, col, prediction.upcoming)
    want = GOLDEN[key]
    assert [r["id"] for r in got] == [r["id"] for r in want]
    for g, w in zip(got, want, strict=True):
        for k, v in w.items():
            assert g[k] == pytest.approx(v, abs=TOL), (g["id"], k)


def test_prediction_totals_unchanged(players: pd.DataFrame) -> None:
    assert players["pred_next"].sum() == pytest.approx(GOLDEN["sum_pred_next"], abs=1e-4)
    assert players["pred_next5"].sum() == pytest.approx(GOLDEN["sum_pred_next5"], abs=1e-4)


def test_optimal_squad_unchanged(players: pd.DataFrame) -> None:
    res = optimizer.optimise_squad(players, "pred_next5", 100.0)
    want = GOLDEN["optimal"]
    assert res.status == want["status"]
    assert res.objective == pytest.approx(want["objective"], abs=1e-3)
    assert round(res.cost, 1) == want["cost"]


def test_best_xi_unchanged(my_squad: pd.DataFrame) -> None:
    lu = optimizer.best_xi(my_squad, "pred_next")
    want = GOLDEN["best_xi"]
    assert sorted(lu.xi) == want["xi"]
    assert lu.captain == want["captain"]
    assert lu.formation == want["formation"]
    assert lu.xi_points == pytest.approx(want["xi_points"], abs=TOL)


@pytest.mark.parametrize("n", [1, 2])
def test_transfer_search_unchanged(players: pd.DataFrame, my_squad: pd.DataFrame, picks: dict, n: int) -> None:
    bank = picks["entry_history"]["bank"] / 10
    plans = optimizer.suggest_transfers(my_squad, players, bank, 1, n, "next5")
    for got, want in zip(plans[:3], GOLDEN[f"transfer_{n}"], strict=True):
        assert list(got.out_ids) == want["out"]
        assert list(got.in_ids) == want["in"]
        assert got.gain_next5 == pytest.approx(want["gain_next5"], abs=TOL)
        assert got.hit == want["hit"]
