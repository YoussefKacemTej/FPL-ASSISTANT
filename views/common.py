"""Helpers shared by several pages (loading the user's squad, tables)."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd
import streamlit as st

from fpl import data
from fpl.context import AppContext


@dataclass
class MyTeam:
    """The user's squad as of the latest public picks."""

    squad: pd.DataFrame  # 15 rows from ctx.players (+ pick info)
    entry: dict
    bank: float  # £m
    value: float  # £m, squad value at current prices + bank
    picks_gw: int
    free_transfers_est: int
    active_chip: str | None


def parse_team_id() -> int | None:
    raw = str(st.session_state.get("team_id", "")).strip()
    return int(raw) if raw.isdigit() else None


def load_my_team(ctx: AppContext, show_prompt: bool = True) -> MyTeam | None:
    """Fetch the user's picks and enrich them with model data.

    Public picks reflect the squad at the *current* GW's deadline; transfers
    already made for the next deadline are private and not visible here.
    """
    team_id = parse_team_id()
    if team_id is None:
        if show_prompt:
            st.info("👈 Enter your FPL team ID in the sidebar to load your squad.")
        return None
    picks_gw = ctx.gw.current
    if picks_gw is None:
        st.warning("The season hasn't started yet - your picks become public after the GW1 deadline.")
        return None
    try:
        entry = data.get_entry(team_id)
        picks = data.get_picks(team_id, picks_gw)
        history = data.get_entry_history(team_id)
    except data.FPLAPIError as exc:
        st.error(f"Could not load team {team_id}: {exc}")
        return None

    pick_df = pd.DataFrame(picks["picks"])[["element", "position", "multiplier", "is_captain", "is_vice_captain"]]
    pick_df = pick_df.rename(columns={"element": "id", "position": "pick_slot"})
    squad = ctx.players.merge(pick_df, on="id", how="inner").sort_values("pick_slot")
    eh = picks.get("entry_history", {})
    bank = eh.get("bank", entry.get("last_deadline_bank", 0)) / 10.0
    value = squad["price"].sum() + bank
    ft = data.estimate_free_transfers(history, entry, ctx.gw.next)
    return MyTeam(
        squad=squad,
        entry=entry,
        bank=bank,
        value=round(value, 1),
        picks_gw=picks_gw,
        free_transfers_est=ft,
        active_chip=picks.get("active_chip"),
    )


def player_label(players: pd.DataFrame, pid: int) -> str:
    """'Salah (LIV, £13.0)' style label."""
    r = players.loc[players["id"] == pid].iloc[0]
    return f"{r['name']} ({r['team_short']}, £{r['price']:.1f})"
