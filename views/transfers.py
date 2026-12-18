"""Transfers: best 1- and 2-transfer moves with hit accounting and reasons."""

from __future__ import annotations

import pandas as pd
import streamlit as st

import config as cfg
from appkit import pages
from appkit import settings as app_settings
from appkit.context import get_context
from appkit.team import load_my_team
from fpl import explain
from fpl.optimizer import TransferPlan, suggest_transfers
from fpl.types import Horizon
from ui import components as ui
from views.onboarding import render_onboarding

SEARCH_COLS = ["id", "name", "team_short", "position", "team", "price", "pred_next", "pred_next5", "availability"]


@st.cache_data(ttl=cfg.CACHE_TTL_SECONDS, show_spinner="Searching transfers…", max_entries=32)
def _search(
    squad: pd.DataFrame,
    pool: pd.DataFrame,
    bank: float,
    ft: int,
    n: int,
    rank_by: str,
    bench_weight: float,
    settings_key: str,
) -> list[TransferPlan]:
    """Cached wrapper (``settings_key`` keeps results per model-settings JSON)."""
    return suggest_transfers(squad, pool, bank, ft, n, rank_by, bench_weight)


def _plans_table(plans: list[TransferPlan], players: pd.DataFrame, horizon: Horizon) -> pd.DataFrame:
    by_id = players.set_index("id")

    def names(ids: tuple[int, ...]) -> str:
        return " + ".join(
            f"{by_id.loc[i, 'name']} ({by_id.loc[i, 'team_short']} £{by_id.loc[i, 'price']:.1f})" for i in ids
        )

    return pd.DataFrame(
        [
            {
                "Out": names(p.out_ids),
                "In": names(p.in_ids),
                "Gain next GW": round(p.gain_next, 2),
                "Gain next 5": round(p.gain_next5, 2),
                "Hit": -p.hit,
                "Net gain": round(p.net(horizon.value), 2),
                "Bank after": p.bank_after,
                "Why": " / ".join(explain.because(by_id.loc[i], 2) for i in p.in_ids),
            }
            for p in plans
        ]
    )


def _move_html(plan: TransferPlan, players: pd.DataFrame, cb: bool) -> str:
    """Out cards → In cards, as one HTML block (stacks vertically on phones)."""
    by_id = players.set_index("id", drop=False)
    outs = "".join(
        ui.player_card(by_id.loc[i], by_id.loc[i, "pred_next5"], "xP5", colour_blind=cb) for i in plan.out_ids
    )
    ins = "".join(
        ui.player_card(by_id.loc[i], by_id.loc[i, "pred_next5"], "xP5", why=by_id.loc[i, "why"], colour_blind=cb)
        for i in plan.in_ids
    )
    return (
        '<div class="move">'
        f'<div><div class="lab out">Out</div>{outs}</div>'
        '<div class="arrow" aria-hidden="true">→</div>'
        f'<div><div class="lab in">In</div>{ins}</div></div>'
    )


def render() -> None:
    ctx = get_context()
    ui.page_header("Transfers", "Best 1- and 2-transfer moves within budget, positions and club limits", ctx.gw)
    if app_settings.team_id() is None:
        render_onboarding()
        return
    team = load_my_team(ctx)
    if team is None:
        return

    with st.container(border=True):
        c1, c2, c3 = st.columns(3)
        bank = c1.number_input(
            "Bank (£m)",
            0.0,
            100.0,
            float(team.bank),
            0.1,
            help="From your last deadline. Adjust if you've already made transfers.",
        )
        ft = c2.number_input(
            "Free transfers",
            0,
            cfg.MAX_FREE_TRANSFERS,
            int(team.free_transfers_est),
            help="Estimated from your transfer history (one-off top-ups aren't visible).",
        )
        label = c3.segmented_control(
            "Rank by", [Horizon.NEXT_5.label, Horizon.NEXT_GW.label], default=Horizon.NEXT_5.label, key="tx_horizon"
        )
    horizon = Horizon.from_label(label, Horizon.NEXT_5)

    pool = ctx.players
    key = ctx.settings.to_json()
    results: dict[int, list[TransferPlan]] = {
        n: _search(
            team.squad[SEARCH_COLS], pool[SEARCH_COLS], bank, int(ft), n, horizon.value, ctx.settings.bench_weight, key
        )
        for n in (1, 2)
    }

    # ---- Recommendation first ------------------------------------------------ #
    ui.section("Recommendation", horizon.short)
    options = {0: 0.0}
    for n, plans in results.items():
        if plans:
            options[n] = plans[0].net(horizon.value)
    n_best = max(options, key=lambda k: options[k])
    gain = options[n_best]
    cb = app_settings.colour_blind_fdr()
    with st.container(border=True):
        if n_best == 0 or gain < 0.5:
            msg = "Roll your transfer"
            if ft >= cfg.MAX_FREE_TRANSFERS:
                msg = "You're at the free-transfer cap, so use one on the best single move anyway"
            st.markdown(f"#### {msg}")
            st.caption(f"No move gains more than 0.5 xP over {horizon.short}.")
        else:
            plan = results[n_best][0]
            by_id = ctx.by_id
            a, b = st.columns([4, 1], vertical_alignment="center")
            with a:
                st.html(_move_html(plan, pool, cb))
            with b:
                st.metric(
                    "Net gain",
                    f"{gain:+.1f} pts",
                    f"hit -{plan.hit}" if plan.hit else "no hit",
                    delta_color="off",
                    delta_arrow="off",
                )
                st.caption(f"{n_best} transfer{'s' if n_best > 1 else ''} · bank after £{plan.bank_after:.1f}m")
            st.caption(
                explain.transfer_because(
                    gain, horizon.short, by_id.loc[list(plan.in_ids)], by_id.loc[list(plan.out_ids)]
                )
            )

    st.caption(
        "Gains are the change in your **best XI score (incl. captain)** plus "
        f"{ctx.settings.bench_weight:.0%} of the bench. Selling prices are approximated by current prices. "
        f"Each transfer beyond your free transfers costs {cfg.TRANSFER_HIT} points."
    )
    pages.link("planner", "Plan several weeks ahead (banking transfers, hits)")

    # ---- All options ----------------------------------------------------------- #
    ui.section("All options")
    tabs = st.tabs(
        [
            f"1 transfer{'' if ft >= 1 else f' (-{cfg.TRANSFER_HIT})'}",
            f"2 transfers{'' if ft >= 2 else f' (-{(2 - ft) * cfg.TRANSFER_HIT})'}",
        ]
    )
    for tab, n in zip(tabs, (1, 2), strict=True):
        with tab:
            plans = results[n]
            if not plans:
                ui.empty_state("🔍", "No valid moves", "Nothing fits your budget and the 3-per-club rule.")
                continue
            table = _plans_table(plans, pool, horizon)
            hi = float(max(table["Net gain"].max(), 0.1))
            st.dataframe(
                table,
                hide_index=True,
                width="stretch",
                column_config={
                    "Net gain": st.column_config.ProgressColumn(
                        "Net gain",
                        format="%.2f",
                        min_value=0,
                        max_value=hi,
                        color=ui.pal().series,
                        help=f"Gain over {horizon.short} minus hit cost.",
                    ),
                    "Bank after": st.column_config.NumberColumn("Bank after", format="£%.1f"),
                },
            )
