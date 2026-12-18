"""Loading the user's squad (picks + model data) with designed empty states."""

from __future__ import annotations

import logging
from dataclasses import dataclass

import pandas as pd
import streamlit as st

from appkit import cache
from appkit import settings as app_settings
from appkit.context import AppContext
from fpl import data
from fpl.api import FPLAPIError, NotFound
from fpl.types import Entry, EntryHistory
from ui import components as ui

log = logging.getLogger(__name__)


@dataclass
class MyTeam:
    """The user's squad as of the latest public picks."""

    team_id: int
    squad: pd.DataFrame  # 15 rows from ctx.players (+ pick info)
    entry: Entry
    history: EntryHistory
    bank: float  # £m
    value: float  # £m, squad value at current prices + bank
    picks_gw: int
    free_transfers_est: int
    active_chip: str | None

    @property
    def manager(self) -> str:
        e = self.entry
        return f"{e.get('player_first_name', '')} {e.get('player_last_name', '')}".strip()

    @property
    def captain_id(self) -> int | None:
        cap = self.squad.loc[self.squad["is_captain"], "id"]
        return int(cap.iloc[0]) if not cap.empty else None


def load_my_team(ctx: AppContext, quiet: bool = False) -> MyTeam | None:
    """Fetch the user's picks and enrich them with model data.

    Public picks reflect the squad at the *current* GW's deadline; transfers
    already made for the next deadline are private and not visible here.
    With ``quiet`` no state panel is drawn when it can't load.
    """
    team_id = app_settings.team_id()
    if team_id is None:
        return None
    picks_gw = ctx.gw.current
    if picks_gw is None:
        if not quiet:
            ui.empty_state(
                "🗓",
                "Picks become public after the GW1 deadline",
                "Before the season starts FPL keeps every squad private. Come back after the first deadline - "
                "until then the Optimal Squad page can build you a starting team.",
            )
        return None
    try:
        entry = cache.get_entry(team_id)
        picks = cache.get_picks(team_id, picks_gw)
        history = cache.get_entry_history(team_id)
    except NotFound:
        if not quiet:
            ui.empty_state(
                "🔎",
                f"Team {team_id} not found",
                "Check the number in your FPL Points page URL (…/entry/1234567/event/…). New teams appear "
                "after their first deadline.",
            )
        return None
    except FPLAPIError as exc:
        if not quiet and ui.error_state(exc, key="team_retry"):
            cache.clear()
            st.rerun()
        return None

    pick_df = pd.DataFrame(picks["picks"])[["element", "position", "multiplier", "is_captain", "is_vice_captain"]]
    pick_df = pick_df.rename(columns={"element": "id", "position": "pick_slot"})
    squad = ctx.players.merge(pick_df, on="id", how="inner").sort_values("pick_slot")
    eh = picks.get("entry_history", {})
    bank = eh.get("bank", entry.get("last_deadline_bank", 0)) / 10.0
    value = squad["price"].sum() + bank
    ft = data.estimate_free_transfers(history, entry, ctx.gw.next)
    return MyTeam(
        team_id=team_id,
        squad=squad,
        entry=entry,
        history=history,
        bank=bank,
        value=round(float(value), 1),
        picks_gw=picks_gw,
        free_transfers_est=ft,
        active_chip=picks.get("active_chip"),
    )


def player_label(players: pd.DataFrame, pid: int) -> str:
    """'Salah (LIV, £13.0)' style label."""
    r = players.loc[players["id"] == pid].iloc[0]
    return f"{r['name']} ({r['team_short']}, £{r['price']:.1f})"
