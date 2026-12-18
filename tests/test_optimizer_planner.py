"""XI selection, transfer search, MILP squad and multi-GW planner."""

from __future__ import annotations

import time
from collections import Counter

import pandas as pd
import pytest

import config as cfg
from fpl import optimizer, planner


def test_best_xi_is_valid(my_squad: pd.DataFrame) -> None:
    for col in ("pred_next", "pred_next5"):
        lu = optimizer.best_xi(my_squad, col)
        assert len(lu.xi) == 11 and len(lu.bench) == 4
        pos = Counter(my_squad.set_index("id").loc[lu.xi, "position"])
        for p, n in pos.items():
            assert cfg.XI_MIN[p] <= n <= cfg.XI_MAX[p]
        assert my_squad.set_index("id").loc[lu.bench[0], "position"] == "GK"
        assert lu.captain in lu.xi and lu.vice in lu.xi and lu.captain != lu.vice
        fast = optimizer._fast_squad_value(optimizer._records(my_squad), 4 if col == "pred_next" else 5, 0.1)
        assert fast == pytest.approx(optimizer.squad_value(my_squad, col, 0.1))


@pytest.mark.parametrize("n", [1, 2])
def test_transfer_search_respects_rules(players: pd.DataFrame, my_squad: pd.DataFrame, n: int) -> None:
    bank = 0.5
    plans = optimizer.suggest_transfers(my_squad, players, bank, free_transfers=1, n_transfers=n)
    assert plans
    by_id = players.set_index("id")
    for p in plans:
        assert len(p.out_ids) == len(p.in_ids) == n
        assert p.hit == (n - 1) * cfg.TRANSFER_HIT
        out_cost, in_cost = by_id.loc[list(p.out_ids), "price"].sum(), by_id.loc[list(p.in_ids), "price"].sum()
        assert in_cost <= bank + out_cost + 1e-9
        assert sorted(by_id.loc[list(p.out_ids), "position"]) == sorted(by_id.loc[list(p.in_ids), "position"])
        new = (set(my_squad["id"]) - set(p.out_ids)) | set(p.in_ids)
        assert max(Counter(by_id.loc[list(new), "team"]).values()) <= cfg.MAX_PER_CLUB
    nets = [p.net("next5") for p in plans]
    assert nets == sorted(nets, reverse=True)


def test_two_transfer_search_is_fast(players: pd.DataFrame, my_squad: pd.DataFrame) -> None:
    t0 = time.perf_counter()
    optimizer.suggest_transfers(my_squad, players, 1.0, 2, 2)
    assert time.perf_counter() - t0 < 5.0  # ~1 s on a laptop; generous for CI


def test_optimal_squad_constraints(players: pd.DataFrame) -> None:
    must = [int(players.nlargest(1, "pred_next5")["id"].iloc[0])]
    res = optimizer.optimise_squad(players, "pred_next", 95.0, must_include=must, time_limit=30)
    assert res.status == "Optimal"
    sq = res.squad
    assert len(sq) == 15 and res.cost <= 95.0 + 1e-6
    assert dict(Counter(sq["position"])) == cfg.SQUAD_LIMITS
    assert max(Counter(sq["team"]).values()) <= cfg.MAX_PER_CLUB
    assert must[0] in set(sq["id"]) and len(res.starters) == 11 and res.captain in res.starters


def test_solver_available() -> None:
    assert optimizer._solver(5) is not None


def test_next_free_transfers() -> None:
    assert planner.next_free_transfers(1, 0) == 2
    assert planner.next_free_transfers(1, 1) == 1
    assert planner.next_free_transfers(1, 3) == 1
    assert planner.next_free_transfers(cfg.MAX_FREE_TRANSFERS, 0) == cfg.MAX_FREE_TRANSFERS


def test_multi_gw_plan(players: pd.DataFrame, my_squad: pd.DataFrame, prediction) -> None:
    gws = prediction.upcoming[:3]
    plans = planner.plan_transfers(my_squad, players, 0.5, 1, gws, beam_width=2)
    assert plans and len(plans[0].actions) == 3
    base = planner.baseline_value(plans)
    assert base is not None and plans[0].value >= base - 1e-9
    for plan in plans:
        ft = 1
        for a in plan.actions:
            assert a.ft_before == ft
            assert a.hit == max(0, a.n - ft) * cfg.TRANSFER_HIT
            ft = a.ft_after
            assert 1 <= ft <= cfg.MAX_FREE_TRANSFERS
        assert len(plan.squad_ids) == 15
    no_hits = planner.plan_transfers(my_squad, players, 0.5, 1, gws, beam_width=2, allow_hits=False)
    assert all(a.hit == 0 for p in no_hits for a in p.actions)
    assert planner.plan_transfers(my_squad, players, 0.5, 1, [99]) == []


def test_chip_planning(players: pd.DataFrame, my_squad: pd.DataFrame, prediction) -> None:
    gws = prediction.upcoming[:3]
    table = planner.chip_table(my_squad, gws, prediction.team_fix)
    assert list(table["gw"]) == gws and (table["bench_xp"] >= 0).all()
    avail = planner.chip_availability({"chips": [{"name": "wildcard", "event": 3}]}, 16)
    assert avail == {"wildcard": False, "freehit": True, "bboost": True, "3xc": True}
    assert planner.chip_availability({"chips": [{"name": "wildcard", "event": 3}]}, 25)["wildcard"]
    fh = planner.free_hit_table(players, my_squad, gws[:1], 100.0)
    assert len(fh) == 1 and fh["gain"].iloc[0] >= 0
    recs = planner.recommend_chips(table, fh, {"wildcard": True, "freehit": True, "bboost": True, "3xc": True})
    assert {r["chip"] for r in recs} == {"Bench Boost", "Triple Captain", "Free Hit", "Wildcard"}
    assert planner.recommend_chips(pd.DataFrame(), None, avail) == []
