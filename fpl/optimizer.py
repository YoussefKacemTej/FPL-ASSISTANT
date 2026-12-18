"""Team selection: best XI, transfer search and PuLP squad optimisation."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from itertools import combinations

import pandas as pd
import pulp

import config as cfg


# --------------------------------------------------------------------------- #
# Starting XI
# --------------------------------------------------------------------------- #
@dataclass
class Lineup:
    """A starting XI plus ordered bench, captain and vice-captain."""

    xi: list[int]
    bench: list[int]  # FPL order: backup GK first, then outfield by score
    captain: int
    vice: int
    xi_points: float  # sum of XI scores incl. captain doubling
    bench_points: float
    formation: str


def best_xi(squad: pd.DataFrame, score_col: str = "pred_next") -> Lineup:
    """Pick the highest-scoring valid XI from a 15-man squad.

    FPL formation rules: exactly 1 GK, at least 3 DEF, 2 MID, 1 FWD.
    Greedy is optimal here: take the best GK and the minimum outfield
    players per position, then fill the remaining 4 spots with the best
    remaining outfielders (the squad shape 5/5/3 guarantees max limits hold).
    """
    s = squad.sort_values(score_col, ascending=False)
    xi: list[int] = []
    for pos, n in cfg.XI_MIN.items():
        xi += s[s["position"] == pos]["id"].head(n).tolist()
    rest = s[(s["position"] != "GK") & (~s["id"].isin(xi))]
    counts = s[s["id"].isin(xi)]["position"].value_counts().to_dict()
    for row in rest.itertuples():
        if len(xi) == 11:
            break
        if counts.get(row.position, 0) < cfg.XI_MAX[row.position]:
            xi.append(row.id)
            counts[row.position] = counts.get(row.position, 0) + 1

    bench_df = s[~s["id"].isin(xi)]
    bench = (
        bench_df[bench_df["position"] == "GK"]["id"].tolist() + bench_df[bench_df["position"] != "GK"]["id"].tolist()
    )
    xi_df = s[s["id"].isin(xi)]
    captain, vice = xi_df["id"].iloc[0], xi_df["id"].iloc[1]
    xi_points = float(xi_df[score_col].sum() + xi_df[score_col].iloc[0])  # captain counts twice
    formation = "-".join(str(counts.get(p, 0)) for p in ("DEF", "MID", "FWD"))
    return Lineup(
        xi=xi,
        bench=bench,
        captain=int(captain),
        vice=int(vice),
        xi_points=xi_points,
        bench_points=float(bench_df[score_col].sum()),
        formation=formation,
    )


def squad_value(squad: pd.DataFrame, score_col: str, bench_weight: float) -> float:
    """Objective used to compare squads: XI (+captain) + a fraction of the bench."""
    lu = best_xi(squad, score_col)
    return lu.xi_points + bench_weight * lu.bench_points


# --------------------------------------------------------------------------- #
# Transfers
# --------------------------------------------------------------------------- #
@dataclass
class TransferPlan:
    """One suggested set of transfers and its expected gain."""

    out_ids: tuple[int, ...]
    in_ids: tuple[int, ...]
    gain_next: float  # XI points gain next GW (before hits)
    gain_next5: float  # XI points gain over next 5 GWs (before hits)
    hit: int  # points deducted for extra transfers
    bank_after: float

    def net(self, horizon: str) -> float:
        gain = self.gain_next if horizon == "next" else self.gain_next5
        return gain - self.hit


# Lightweight player record used in the transfer search (pure Python = fast)
# (id, position, team, price, pred_next, pred_next5)
_ID, _POS, _TEAM, _PRICE, _S1, _S5 = range(6)


def _records(df: pd.DataFrame) -> list[tuple]:
    return list(df[["id", "position", "team", "price", "pred_next", "pred_next5"]].itertuples(index=False, name=None))


def _fast_squad_value(squad: list[tuple], k: int, bench_weight: float) -> float:
    """Same objective as :func:`squad_value` but on plain tuples (~100x faster)."""
    s = sorted(squad, key=lambda r: r[k], reverse=True)
    counts = {p: 0 for p in cfg.POSITIONS}
    taken = [False] * len(s)
    for i, r in enumerate(s):  # formation minimums first
        if counts[r[_POS]] < cfg.XI_MIN[r[_POS]]:
            taken[i] = True
            counts[r[_POS]] += 1
    n = sum(taken)
    for i, r in enumerate(s):  # then best remaining outfielders
        if n == 11:
            break
        if not taken[i] and r[_POS] != "GK" and counts[r[_POS]] < cfg.XI_MAX[r[_POS]]:
            taken[i] = True
            counts[r[_POS]] += 1
            n += 1
    xi = [r[k] for i, r in enumerate(s) if taken[i]]
    bench = sum(r[k] for i, r in enumerate(s) if not taken[i])
    return sum(xi) + max(xi) + bench_weight * bench  # max(xi) = captain's extra points


def suggest_transfers(
    squad: pd.DataFrame,
    pool: pd.DataFrame,
    bank: float,
    free_transfers: int,
    n_transfers: int,
    rank_by: str = "next5",
    bench_weight: float = cfg.DEFAULT_GLOBAL["bench_weight"],
    candidates_per_pos: int = 20,
    top_n: int = 10,
) -> list[TransferPlan]:
    """Search 1- or 2-transfer moves that respect budget, positions and club limits.

    Gains are measured on the *best XI* (with captain) so swapping a bench
    player is worth less than upgrading a starter. Extra transfers beyond your
    free transfers cost ``TRANSFER_HIT`` points each.

    Args:
        squad: your 15 players (must include price, position, team, pred cols).
        pool: all players (candidates to bring in).
        bank: money in the bank (£m). Selling price is approximated by current price.
        free_transfers: free transfers available.
        n_transfers: 1 or 2.
        rank_by: "next" or "next5" - the horizon used to rank plans.
    """
    k_rank = _S1 if rank_by == "next" else _S5
    hit = max(0, n_transfers - free_transfers) * cfg.TRANSFER_HIT
    mine = _records(squad)
    base_next = _fast_squad_value(mine, _S1, bench_weight)
    base_5 = _fast_squad_value(mine, _S5, bench_weight)
    club_count = Counter(r[_TEAM] for r in mine)

    available = pool[~pool["id"].isin(squad["id"]) & (pool["availability"] > 0)]
    # Shortlist the best candidates per position (by the ranking horizon)
    score_col = "pred_next" if rank_by == "next" else "pred_next5"
    shortlist = {
        pos: _records(available[available["position"] == pos].nlargest(candidates_per_pos, score_col))
        for pos in cfg.POSITIONS
    }

    def club_ok(outs: tuple[tuple, ...], ins: tuple[tuple, ...]) -> bool:
        counts = club_count.copy()
        for r in outs:
            counts[r[_TEAM]] -= 1
        for r in ins:
            counts[r[_TEAM]] += 1
            if counts[r[_TEAM]] > cfg.MAX_PER_CLUB:
                return False
        return True

    plans: list[TransferPlan] = []
    seen: set[tuple] = set()
    for outs in combinations(mine, n_transfers):
        budget = bank + sum(r[_PRICE] for r in outs)
        rest = [r for r in mine if r not in outs]
        options: list[tuple[tuple, ...]]
        if n_transfers == 1:
            options = [(c,) for c in shortlist[outs[0][_POS]]]
        else:
            options = [(a, b) for a in shortlist[outs[0][_POS]] for b in shortlist[outs[1][_POS]] if a[_ID] != b[_ID]]
        for ins in options:
            cost = sum(r[_PRICE] for r in ins)
            if cost > budget + 1e-9 or not club_ok(outs, ins):
                continue
            key = (tuple(sorted(r[_ID] for r in outs)), tuple(sorted(r[_ID] for r in ins)))
            if key in seen:
                continue
            seen.add(key)
            new = rest + list(ins)
            plans.append(
                TransferPlan(
                    out_ids=key[0],
                    in_ids=key[1],
                    gain_next=_fast_squad_value(new, _S1, bench_weight) - base_next,
                    gain_next5=_fast_squad_value(new, _S5, bench_weight) - base_5,
                    hit=hit,
                    bank_after=round(budget - cost, 1),
                )
            )

    horizon = "next" if k_rank == _S1 else "next5"
    plans.sort(key=lambda p: p.net(horizon), reverse=True)
    # Keep variety: at most two plans with the same incoming player set
    final: list[TransferPlan] = []
    used: dict[tuple[int, ...], int] = {}
    for p in plans:
        if used.get(p.in_ids, 0) >= 2:
            continue
        used[p.in_ids] = used.get(p.in_ids, 0) + 1
        final.append(p)
        if len(final) >= top_n:
            break
    return final


# --------------------------------------------------------------------------- #
# Wildcard / Free Hit optimiser (PuLP)
# --------------------------------------------------------------------------- #
@dataclass
class OptimalSquad:
    """Result of the linear optimisation."""

    squad: pd.DataFrame
    starters: list[int]
    captain: int
    status: str
    cost: float
    objective: float


def _binary_vars(prob: pulp.LpProblem, name: str, ids: list[int]) -> dict:
    """Binary variable per id - works with PuLP 2.x and PuLP 4.x APIs."""
    if hasattr(prob, "add_variable_dict"):  # PuLP >= 4
        return prob.add_variable_dict(name, ids, cat="Binary")
    return pulp.LpVariable.dicts(name, ids, cat="Binary")  # type: ignore[attr-defined]


def _solver(time_limit: int) -> pulp.LpSolver:
    """Pick an installed MILP solver.

    PuLP 2.x ships CBC; PuLP 3+/4 does not, so we prefer HiGHS (``highspy``,
    in requirements.txt) and fall back to CBC / a system ``cbc`` binary.
    """
    available = set(pulp.listSolvers(onlyAvailable=True))
    if "HiGHS" in available:
        return pulp.HiGHS(msg=False, timeLimit=time_limit)
    if "PULP_CBC_CMD" in available:
        return pulp.PULP_CBC_CMD(msg=False, timeLimit=time_limit)  # type: ignore[attr-defined]
    if "COIN_CMD" in available:
        return pulp.COIN_CMD(msg=False, timeLimit=time_limit)
    raise RuntimeError("No MILP solver found - run `pip install highspy`.")


def optimise_squad(
    players: pd.DataFrame,
    score_col: str,
    budget: float,
    bench_weight: float = cfg.DEFAULT_GLOBAL["bench_weight"],
    must_include: list[int] | None = None,
    exclude: list[int] | None = None,
    min_availability: float = 0.5,
    time_limit: int = 30,
) -> OptimalSquad:
    """Pick the best 15-man squad with a mixed-integer linear program.

    Decision variables (binary, per player):
        x  - in the 15-man squad
        y  - in the starting XI   (y <= x)
        c  - captain               (c <= y, exactly one)

    Maximise   sum(score * y) + sum(score * c) + bench_weight * sum(score * (x - y))
    Subject to 2 GK / 5 DEF / 5 MID / 3 FWD, cost <= budget, max 3 per club,
               XI = 11 with valid formation (1 GK, 3-5 DEF, 2-5 MID, 1-3 FWD).

    Modelling the XI and captain explicitly stops the optimiser from wasting
    money on an expensive bench.
    """
    must_include = must_include or []
    exclude = exclude or []
    df = players[
        ((players["availability"] >= min_availability) | players["id"].isin(must_include))
        & ~players["id"].isin(exclude)
    ].copy()
    df = df[df["status"] != "u"]
    df = df.set_index("id")
    ids = df.index.tolist()

    prob = pulp.LpProblem("fpl_squad", pulp.LpMaximize)
    x = _binary_vars(prob, "x", ids)
    y = _binary_vars(prob, "y", ids)
    c = _binary_vars(prob, "c", ids)
    score = df[score_col].to_dict()

    prob += (
        pulp.lpSum(score[i] * y[i] for i in ids)
        + pulp.lpSum(score[i] * c[i] for i in ids)
        + bench_weight * pulp.lpSum(score[i] * (x[i] - y[i]) for i in ids)
    )

    prob += pulp.lpSum(df.loc[i, "price"] * x[i] for i in ids) <= budget
    prob += pulp.lpSum(x[i] for i in ids) == 15
    prob += pulp.lpSum(y[i] for i in ids) == 11
    prob += pulp.lpSum(c[i] for i in ids) == 1
    for i in ids:
        prob += y[i] <= x[i]
        prob += c[i] <= y[i]
    for pos in cfg.POSITIONS:
        members = df.index[df["position"] == pos]
        prob += pulp.lpSum(x[i] for i in members) == cfg.SQUAD_LIMITS[pos]
        prob += pulp.lpSum(y[i] for i in members) >= cfg.XI_MIN[pos]
        prob += pulp.lpSum(y[i] for i in members) <= cfg.XI_MAX[pos]
    for team in df["team"].unique():
        members = df.index[df["team"] == team]
        prob += pulp.lpSum(x[i] for i in members) <= cfg.MAX_PER_CLUB
    for i in must_include:
        if i in x:
            prob += x[i] == 1

    result = prob.solve(_solver(time_limit))
    if hasattr(result, "status"):  # PuLP >= 4 returns an LpSolveStats object
        status = result.status.name
    else:  # PuLP 2.x returns an int status code
        status = pulp.LpStatus[result]  # type: ignore[attr-defined]
    chosen = [i for i in ids if (x[i].value() or 0) > 0.5]
    starters = [i for i in ids if (y[i].value() or 0) > 0.5]
    captain = next((i for i in ids if (c[i].value() or 0) > 0.5), starters[0] if starters else -1)
    squad = df.loc[chosen].reset_index()
    return OptimalSquad(
        squad=squad,
        starters=starters,
        captain=int(captain),
        status=status,
        cost=float(squad["price"].sum()) if not squad.empty else 0.0,
        objective=float(pulp.value(prob.objective) or 0.0),
    )
