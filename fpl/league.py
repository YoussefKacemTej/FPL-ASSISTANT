"""Mini-league analysis: rival ownership, effective ownership and differentials.

Effective ownership (EO) = sum of pick multipliers / number of managers, in %.
A captained player counts 2 (3 with Triple Captain), a benched one 0, so EO
says how many points the *average rival* gets from that player's returns.
"""

from __future__ import annotations

from collections.abc import Mapping

import pandas as pd

from fpl.types import Picks


def rivals(standings: dict, me: int | None, limit: int = 20) -> pd.DataFrame:
    """Managers from a classic league standings payload (excluding ``me``)."""
    rows = standings.get("standings", {}).get("results", [])
    df = pd.DataFrame(rows)
    if df.empty:
        return pd.DataFrame(columns=["entry", "entry_name", "player_name", "rank", "total"])
    df = df[["entry", "entry_name", "player_name", "rank", "total"]]
    if me is not None:
        df = df[df["entry"] != me]
    return df.head(limit).reset_index(drop=True)


def ownership(picks: Mapping[int, Picks | None]) -> pd.DataFrame:
    """Per player: share of managers owning, starting, captaining, and EO (all in %)."""
    rows = []
    for manager, payload in picks.items():
        if not payload:
            continue
        for p in payload.get("picks", []):
            rows.append(
                {
                    "manager": manager,
                    "id": p["element"],
                    "multiplier": p.get("multiplier", 1),
                    "captain": bool(p.get("is_captain")),
                }
            )
    df = pd.DataFrame(rows)
    n = len({m for m, v in picks.items() if v})
    if df.empty or n == 0:
        return pd.DataFrame(columns=["id", "owned_pct", "started_pct", "captain_pct", "eo"])
    agg = df.groupby("id").agg(
        owners=("manager", "nunique"),
        starters=("multiplier", lambda s: int((s > 0).sum())),
        captains=("captain", "sum"),
        mult=("multiplier", "sum"),
    )
    out = pd.DataFrame(
        {
            "owned_pct": agg["owners"] / n * 100,
            "started_pct": agg["starters"] / n * 100,
            "captain_pct": agg["captains"] / n * 100,
            "eo": agg["mult"] / n * 100,
        }
    ).reset_index()
    out.attrs["managers"] = n
    return out


def compare(my_ids: list[int], my_captain: int | None, league_own: pd.DataFrame, players: pd.DataFrame) -> pd.DataFrame:
    """Join league ownership onto players and label each relative to your squad.

    ``my_eo`` is 100 for a starter you own (200 captained); ``swing`` = my_eo - league EO
    is the share of a player's points you gain (positive) or lose (negative) vs the league.
    """
    df = players[["id", "name", "team_short", "position", "price", "pred_next", "selected_by_percent"]].merge(
        league_own, on="id", how="left"
    )
    for col in ("owned_pct", "started_pct", "captain_pct", "eo"):
        df[col] = df[col].fillna(0.0)
    mine = set(my_ids)
    df["mine"] = df["id"].isin(mine)
    df["my_eo"] = df["mine"] * 100.0 + ((df["id"] == my_captain) * 100.0 if my_captain else 0.0)
    df["swing"] = df["my_eo"] - df["eo"]
    df["xp_swing"] = df["pred_next"] * df["swing"] / 100
    df["label"] = "–"
    df.loc[df["mine"] & (df["owned_pct"] < 25), "label"] = "Your differential"
    df.loc[df["mine"] & (df["owned_pct"] >= 75), "label"] = "Shared template"
    df.loc[~df["mine"] & (df["eo"] >= 40), "label"] = "Threat"
    return df
