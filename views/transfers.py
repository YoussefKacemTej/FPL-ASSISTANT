"""Transfer Suggestions: best 1- and 2-transfer moves with hit accounting."""

from __future__ import annotations

import pandas as pd
import streamlit as st

import config as cfg
from fpl.context import get_context
from fpl.optimizer import TransferPlan, suggest_transfers
from fpl.utils import page_header, player_card, section
from views.common import load_my_team


@st.cache_data(ttl=cfg.CACHE_TTL_SECONDS, show_spinner="Searching transfers…")
def _search(
    squad: pd.DataFrame, pool: pd.DataFrame, bank: float, ft: int, n: int, rank_by: str, bench_weight: float, _key: str
) -> list[TransferPlan]:
    """Cached wrapper (``_key`` = model-settings JSON so results refresh on tweaks)."""
    return suggest_transfers(squad, pool, bank, ft, n, rank_by, bench_weight)


def _plans_table(plans: list[TransferPlan], players: pd.DataFrame, horizon: str) -> pd.DataFrame:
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
                "Net gain": round(p.net(horizon), 2),
                "Bank after": p.bank_after,
            }
            for p in plans
        ]
    )


def _move_html(plan: TransferPlan, players: pd.DataFrame, horizon_label: str) -> str:
    """Out cards → In cards with the net gain, as one HTML block."""
    by_id = players.set_index("id", drop=False)
    outs = "".join(player_card(by_id.loc[i], by_id.loc[i, "pred_next5"], "xP5") for i in plan.out_ids)
    ins = "".join(player_card(by_id.loc[i], by_id.loc[i, "pred_next5"], "xP5") for i in plan.in_ids)
    lab = "font-size:.7rem;text-transform:uppercase;letter-spacing:.08em;font-weight:700;margin-bottom:6px"
    return (
        '<div style="display:grid;grid-template-columns:1fr 56px 1fr;align-items:center;gap:8px">'
        f'<div><div style="{lab};color:#a0003a">Out</div>{outs}</div>'
        '<div style="text-align:center;font-size:1.6rem;color:#37003c">→</div>'
        f'<div><div style="{lab};color:#006c10">In</div>{ins}</div></div>'
    )


def render() -> None:
    ctx = get_context()
    team = load_my_team(ctx, show_prompt=False)
    page_header("Transfer Suggestions", "Best 1- and 2-transfer moves within budget, positions and club limits", ctx.gw)
    if team is None:
        st.info("Enter your FPL team ID in the sidebar to load your squad.", icon=":material/arrow_back:")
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
        horizon_label = (
            c3.segmented_control("Rank by", ["Next 5 GWs", "Next GW"], default="Next 5 GWs", key="tx_horizon")
            or "Next 5 GWs"
        )
    horizon = "next5" if horizon_label == "Next 5 GWs" else "next"

    pool = ctx.players
    key = ctx.settings.to_json()
    # Only the columns the search needs (keeps the cache key small and hashable)
    search_cols = ["id", "name", "team_short", "position", "team", "price", "pred_next", "pred_next5", "availability"]
    results: dict[int, list[TransferPlan]] = {
        n: _search(
            team.squad[search_cols], pool[search_cols], bank, int(ft), n, horizon, ctx.settings.bench_weight, key
        )
        for n in (1, 2)
    }

    # ---- Recommendation first ------------------------------------------------ #
    section("Recommendation", horizon_label.lower())
    options = {0: 0.0}
    for n, plans in results.items():
        if plans:
            options[n] = plans[0].net(horizon)
    n_best = max(options, key=options.get)
    gain = options[n_best]
    with st.container(border=True):
        if n_best == 0 or gain < 0.5:
            msg = "Roll your transfer"
            if ft >= cfg.MAX_FREE_TRANSFERS:
                msg = "You're at the free-transfer cap, so use one on the best single move anyway"
            st.markdown(f"#### {msg}")
            st.caption(f"No move gains more than 0.5 xP over {horizon_label.lower()}.")
        else:
            plan = results[n_best][0]
            a, b = st.columns([4, 1], vertical_alignment="center")
            with a:
                st.html(_move_html(plan, pool, horizon_label))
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
        "Gains are the change in your **best XI score (incl. captain)** plus "
        f"{ctx.settings.bench_weight:.0%} of the bench. Selling prices are approximated by current prices. "
        f"Each transfer beyond your free transfers costs {cfg.TRANSFER_HIT} points."
    )

    # ---- All options ----------------------------------------------------------- #
    section("All options")
    tabs = st.tabs(
        [
            f"1 transfer{'' if ft >= 1 else f' (-{cfg.TRANSFER_HIT})'}",
            f"2 transfers{'' if ft >= 2 else f' (-{(2 - ft) * cfg.TRANSFER_HIT})'}",
        ]
    )
    for tab, n in zip(tabs, (1, 2)):
        with tab:
            plans = results[n]
            if not plans:
                st.info("No valid transfers found within budget and club limits.")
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
                        color="#37003c",
                        help=f"Gain over {horizon_label.lower()} minus hit cost.",
                    ),
                    "Bank after": st.column_config.NumberColumn("Bank after", format="£%.1f"),
                },
            )
