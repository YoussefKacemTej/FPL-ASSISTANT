"""Multi-gameweek transfer planning and chip timing.

Transfer planner
----------------
A beam search over the next 3-5 GWs. At each GW every kept plan may roll
its transfer, make the best 1-transfer moves or the best 2-transfer moves
(found with :func:`fpl.optimizer.suggest_transfers`, scored on the *remaining*
horizon). Free transfers bank (capped at ``MAX_FREE_TRANSFERS``) and extra
moves cost ``TRANSFER_HIT``. A plan's value is the sum over GWs of its best XI
(captain doubled, bench weighted) minus hits.

Chip planner
------------
Per-GW estimates from model xP: bench points (Bench Boost), best captain
(Triple Captain), and the gain of a one-week optimal squad (Free Hit), plus
which chips are still available under the two-per-season rules.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

import pandas as pd

import config as cfg
from fpl.optimizer import _fast_squad_value, best_xi, optimise_squad, suggest_transfers

log = logging.getLogger(__name__)

_REC_COLS = ["id", "position", "team", "price"]


@dataclass(frozen=True)
class GWAction:
    """What to do in one gameweek of a plan."""

    gw: int
    out_ids: tuple[int, ...]
    in_ids: tuple[int, ...]
    hit: int
    ft_before: int
    ft_after: int
    bank_after: float
    points: float  # best XI value that GW (captain doubled, bench weighted)

    @property
    def n(self) -> int:
        return len(self.in_ids)


@dataclass
class MultiPlan:
    """A sequence of GW actions with its total value."""

    actions: list[GWAction] = field(default_factory=list)
    squad_ids: tuple[int, ...] = ()
    bank: float = 0.0
    ft: int = 1
    value: float = 0.0  # sum of points minus hits so far

    @property
    def hits(self) -> int:
        return sum(a.hit for a in self.actions)

    @property
    def transfers(self) -> int:
        return sum(a.n for a in self.actions)


def next_free_transfers(ft: int, used: int) -> int:
    """FTs available next GW after using ``used`` this GW (roll-over, capped)."""
    return min(cfg.MAX_FREE_TRANSFERS, max(ft - used, 0) + 1)


def _gw_value(pool: pd.DataFrame, ids: tuple[int, ...], gw: int, bench_weight: float) -> float:
    recs = list(pool.loc[list(ids), [*_REC_COLS, f"xp_{gw}"]].itertuples(index=False, name=None))
    # (id, pos, team, price, score) - _fast_squad_value reads the score at index k
    return _fast_squad_value(recs, 4, bench_weight)


def _horizon_frame(pool: pd.DataFrame, gws: list[int]) -> pd.DataFrame:
    """pred_next = xP of the first GW, pred_next5 = xP summed over ``gws``."""
    f = pool[["id", "name", "team_short", "position", "team", "price", "availability"]].copy()
    f["pred_next"] = pool[f"xp_{gws[0]}"].to_numpy()
    f["pred_next5"] = pool[[f"xp_{g}" for g in gws]].sum(axis=1).to_numpy()
    return f


def plan_transfers(
    squad: pd.DataFrame,
    pool: pd.DataFrame,
    bank: float,
    free_transfers: int,
    gws: list[int],
    bench_weight: float = cfg.DEFAULT_GLOBAL["bench_weight"],
    beam_width: int = 3,
    max_per_gw: int = 2,
    candidates_per_pos: int = 8,
    allow_hits: bool = True,
) -> list[MultiPlan]:
    """Best transfer sequences over ``gws`` (needs ``xp_{gw}`` columns in ``pool``).

    Returns up to ``beam_width`` plans, best first; the all-roll plan is
    always evaluated so callers can show the gain over doing nothing.
    """
    gws = [g for g in gws if f"xp_{g}" in pool.columns]
    if not gws:
        return []
    by_id = pool.set_index("id", drop=False)
    start = MultiPlan(squad_ids=tuple(sorted(int(i) for i in squad["id"])), bank=bank, ft=max(1, free_transfers))
    beam = [start]

    for k, gw in enumerate(gws):
        remaining = gws[k:]
        frame = _horizon_frame(pool, remaining)
        expanded: dict[tuple, MultiPlan] = {}
        for plan in beam:
            options: list[tuple[tuple[int, ...], tuple[int, ...], float]] = [((), (), plan.bank)]
            mine = frame[frame["id"].isin(plan.squad_ids)]
            for n in range(1, max_per_gw + 1):
                if not allow_hits and n > plan.ft:
                    break
                found = suggest_transfers(
                    mine,
                    frame,
                    plan.bank,
                    plan.ft,
                    n,
                    "next5",
                    bench_weight,
                    candidates_per_pos=candidates_per_pos if n > 1 else 15,
                    top_n=beam_width,
                )
                options += [(p.out_ids, p.in_ids, p.bank_after) for p in found if p.net("next5") > 0]
            for outs, ins, bank_after in options:
                n = len(ins)
                hit = max(0, n - plan.ft) * cfg.TRANSFER_HIT
                ids = tuple(sorted((set(plan.squad_ids) - set(outs)) | set(ins)))
                pts = _gw_value(by_id, ids, gw, bench_weight)
                ft_after = next_free_transfers(plan.ft, n)
                action = GWAction(gw, tuple(outs), tuple(ins), hit, plan.ft, ft_after, round(bank_after, 1), pts)
                new = MultiPlan(
                    actions=[*plan.actions, action],
                    squad_ids=ids,
                    bank=bank_after,
                    ft=ft_after,
                    value=plan.value + pts - hit,
                )
                key = (ids, ft_after, round(bank_after, 1))
                if key not in expanded or expanded[key].value < new.value:
                    expanded[key] = new

        # Rank by value so far + the squad's value for the rest of the horizon (no more moves)
        def outlook(p: MultiPlan, rest: list[int] = gws[k + 1 :]) -> float:
            return p.value + sum(_gw_value(by_id, p.squad_ids, g, bench_weight) for g in rest)

        ranked = sorted(expanded.values(), key=outlook, reverse=True)
        beam = ranked[:beam_width]
        # Diversity: keep the best plan for each banked-FT count, so "save the
        # transfer now, double up next week" lines survive the pruning.
        for ft_level in {p.ft for p in ranked}:
            best_at_level = next(p for p in ranked if p.ft == ft_level)
            if best_at_level not in beam:
                beam.append(best_at_level)
        # Always keep the pure-roll path alive for comparison
        roll = [p for p in ranked if all(a.n == 0 for a in p.actions)]
        if roll and roll[0] not in beam:
            beam.append(roll[0])

    return sorted(beam, key=lambda p: p.value, reverse=True)


def baseline_value(plans: list[MultiPlan]) -> float | None:
    """Value of rolling every week (the plan with no transfers), if evaluated."""
    for p in plans:
        if all(a.n == 0 for a in p.actions):
            return p.value
    return None


# --------------------------------------------------------------------------- #
# Chips
# --------------------------------------------------------------------------- #
CHIPS = {
    "wildcard": "Wildcard",
    "freehit": "Free Hit",
    "bboost": "Bench Boost",
    "3xc": "Triple Captain",
}
HALF_SPLIT_GW = 19  # chips reset after GW19 (two of each per season since 2025/26)


def chip_availability(history: dict, next_gw: int | None) -> dict[str, bool]:
    """Whether each chip can still be played in the half containing ``next_gw``."""
    gw = next_gw or 1
    half = (1, HALF_SPLIT_GW) if gw <= HALF_SPLIT_GW else (HALF_SPLIT_GW + 1, 38)
    used = {c["name"] for c in history.get("chips", []) if half[0] <= c["event"] <= half[1]}
    return {chip: chip not in used for chip in CHIPS}


def chip_table(squad: pd.DataFrame, gws: list[int], team_fix: pd.DataFrame) -> pd.DataFrame:
    """Per GW: squad fixtures, bench xP (BB), best captain xP (TC), XI xP."""
    rows = []
    for gw in gws:
        col = f"xp_{gw}"
        if col not in squad.columns:
            continue
        lu = best_xi(squad, col)
        cap = squad.loc[squad["id"] == lu.captain].iloc[0]
        fx = team_fix[team_fix["gw"] == gw].groupby("team").size()
        n_fix = squad["team"].map(fx).fillna(0)
        rows.append(
            {
                "gw": gw,
                "xi_xp": round(lu.xi_points, 2),
                "bench_xp": round(lu.bench_points, 2),
                "captain": cap["name"],
                "captain_xp": round(float(cap[col]), 2),
                "doubles": int((n_fix >= 2).sum()),
                "blanks": int((n_fix == 0).sum()),
            }
        )
    return pd.DataFrame(rows)


def free_hit_table(
    players: pd.DataFrame, squad: pd.DataFrame, gws: list[int], budget: float, time_limit: int = 10
) -> pd.DataFrame:
    """Gain of a one-week optimal squad over your best XI, per GW (one MILP each)."""
    rows = []
    for gw in gws:
        col = f"xp_{gw}"
        if col not in players.columns:
            continue
        res = optimise_squad(players, col, budget, bench_weight=0.0, time_limit=time_limit)
        if res.status != "Optimal" or len(res.squad) != 15:
            continue
        fh = best_xi(res.squad, col).xi_points
        mine = best_xi(squad, col).xi_points
        rows.append({"gw": gw, "free_hit_xp": round(fh, 2), "your_xi_xp": round(mine, 2), "gain": round(fh - mine, 2)})
    return pd.DataFrame(rows)


def recommend_chips(table: pd.DataFrame, fh: pd.DataFrame | None, available: dict[str, bool]) -> list[dict]:
    """One suggestion per available chip: the best GW in the horizon and why."""
    out: list[dict] = []
    if table.empty:
        return out
    if available.get("bboost"):
        r = table.loc[table["bench_xp"].idxmax()]
        out.append(
            {
                "chip": "Bench Boost",
                "gw": int(r["gw"]),
                "value": r["bench_xp"],
                "why": f"bench projected {r['bench_xp']:.1f} xP"
                + (f", {r['doubles']} doubles" if r["doubles"] else ""),
            }
        )
    if available.get("3xc"):
        r = table.loc[table["captain_xp"].idxmax()]
        out.append(
            {
                "chip": "Triple Captain",
                "gw": int(r["gw"]),
                "value": r["captain_xp"],
                "why": f"{r['captain']} projected {r['captain_xp']:.1f} xP (extra {r['captain_xp']:.1f} as TC)",
            }
        )
    if available.get("freehit") and fh is not None and not fh.empty:
        r = fh.loc[fh["gain"].idxmax()]
        blanks = int(table.loc[table["gw"] == r["gw"], "blanks"].iloc[0]) if (table["gw"] == r["gw"]).any() else 0
        out.append(
            {
                "chip": "Free Hit",
                "gw": int(r["gw"]),
                "value": r["gain"],
                "why": f"+{r['gain']:.1f} xP over your XI" + (f"; {blanks} of your players blank" if blanks else ""),
            }
        )
    if available.get("wildcard"):
        out.append(
            {
                "chip": "Wildcard",
                "gw": None,
                "value": None,
                "why": "compare your squad with the Optimal Squad page (Wildcard mode): play it when the gap is large",
            }
        )
    return out
