"""Planner & Chips: multi-gameweek transfer plans and chip timing."""

from __future__ import annotations

import pandas as pd
import streamlit as st

import config as cfg
from appkit import settings as app_settings
from appkit.context import AppContext, get_context
from appkit.team import MyTeam, load_my_team
from fpl import planner
from ui import components as ui
from views.onboarding import render_onboarding


@st.cache_data(ttl=cfg.CACHE_TTL_SECONDS, show_spinner="Planning transfers…", max_entries=16)
def _plans(
    squad_ids: tuple[int, ...],
    _pool: pd.DataFrame,
    bank: float,
    ft: int,
    gws: tuple[int, ...],
    bench_weight: float,
    beam: int,
    allow_hits: bool,
    settings_key: str,
) -> list[planner.MultiPlan]:
    """Cached beam search (``settings_key`` = settings JSON; ``_pool`` is unhashed for speed)."""
    squad = _pool[_pool["id"].isin(squad_ids)]
    return planner.plan_transfers(
        squad, _pool, bank, ft, list(gws), bench_weight, beam_width=beam, allow_hits=allow_hits
    )


@st.cache_data(ttl=cfg.CACHE_TTL_SECONDS, show_spinner="Solving a Free Hit squad for each gameweek…", max_entries=8)
def _free_hit(
    _players: pd.DataFrame, squad_ids: tuple[int, ...], gws: tuple[int, ...], budget: float, settings_key: str
) -> pd.DataFrame:
    return planner.free_hit_table(_players, _players[_players["id"].isin(squad_ids)], list(gws), budget)


def _plan_table(plan: planner.MultiPlan, ctx: AppContext) -> pd.DataFrame:
    by_id = ctx.by_id
    rows = []
    for a in plan.actions:
        move = (
            " + ".join(by_id.loc[i, "name"] for i in a.out_ids)
            + " → "
            + " + ".join(by_id.loc[i, "name"] for i in a.in_ids)
            if a.n
            else "Roll (bank the transfer)"
        )
        rows.append(
            {
                "GW": a.gw,
                "Move": move,
                "FT before": a.ft_before,
                "Hit": -a.hit if a.hit else 0,
                "XI xP": round(a.points, 1),
                "Bank after": a.bank_after,
            }
        )
    return pd.DataFrame(rows)


def _transfer_planner(ctx: AppContext, team: MyTeam) -> None:
    ui.section("Transfer plan", "banking free transfers vs using them, with hits")
    with st.container(border=True):
        c1, c2, c3, c4 = st.columns(4)
        horizon = c1.slider("Gameweeks to plan", 2, 5, 4)
        ft = c2.number_input("Free transfers now", 1, cfg.MAX_FREE_TRANSFERS, max(1, team.free_transfers_est))
        bank = c3.number_input("Bank (£m)", 0.0, 100.0, float(team.bank), 0.1, format="%.1f")
        allow_hits = c4.toggle("Allow hits", value=True, help=f"A hit costs {cfg.TRANSFER_HIT} points per extra move.")
        beam = 3
    gws = tuple(ctx.upcoming_gws[:horizon])
    plans = _plans(
        tuple(int(i) for i in team.squad["id"]),
        ctx.players,
        float(bank),
        int(ft),
        gws,
        ctx.settings.bench_weight,
        beam,
        allow_hits,
        ctx.settings.to_json(),
    )
    if not plans:
        ui.empty_state("🧭", "No plan", "Predictions aren't available for these gameweeks yet.")
        return
    base = planner.baseline_value(plans)
    best = plans[0]
    ui.kpis(
        [
            {
                "label": f"Best plan · {len(gws)} GWs",
                "value": f"{best.value:.1f} xP",
                "delta": f"{best.value - base:+.1f} vs rolling every week" if base is not None else None,
                "neutral": False,
            },
            {"label": "Transfers", "value": str(best.transfers)},
            {"label": "Hits", "value": f"-{best.hits}" if best.hits else "0"},
            {"label": "Free transfers left after", "value": str(best.ft)},
        ],
        key="plan",
    )
    distinct = [pl for pl in plans if any(a.n for a in pl.actions)][:3]
    tabs = st.tabs([f"Plan {i + 1} · {pl.value:.1f} xP" for i, pl in enumerate(distinct)] or ["Plan"])
    for tab, pl in zip(tabs, distinct, strict=False):
        with tab:
            st.dataframe(
                _plan_table(pl, ctx),
                hide_index=True,
                width="stretch",
                column_config={
                    "Bank after": st.column_config.NumberColumn(format="£%.1f"),
                    "XI xP": st.column_config.NumberColumn(format="%.1f"),
                },
            )
    st.caption(
        "Beam search over the next gameweeks: each week every kept plan may roll, make the best single moves or "
        "the best pairs (scored on the remaining weeks). Values are best-XI xP with captain doubled; selling "
        "prices are approximated by current prices."
    )


def _chip_planner(ctx: AppContext, team: MyTeam) -> None:
    ui.section("Chip planner", "best gameweek for each chip you still have")
    avail = planner.chip_availability(team.history, ctx.gw.next)
    gws = [g for g in ctx.upcoming_gws[:5] if f"xp_{g}" in ctx.players.columns]
    table = planner.chip_table(team.squad, gws, ctx.team_fix)
    st.markdown(
        "Available this half: "
        + (" · ".join(f"**{planner.CHIPS[c]}**" for c, ok in avail.items() if ok) or "none")
        + "  \nUsed: "
        + (" · ".join(planner.CHIPS[c] for c, ok in avail.items() if not ok) or "none")
    )
    run_fh = avail.get("freehit") and st.toggle("Estimate Free Hit gains (solves one squad per GW, ~5-15 s)")
    fh = (
        _free_hit(ctx.players, tuple(int(i) for i in team.squad["id"]), tuple(gws), team.value, ctx.settings.to_json())
        if run_fh
        else None
    )
    recs = planner.recommend_chips(table, fh, avail)
    if recs:
        cols = st.columns(len(recs))
        for c, r in zip(cols, recs, strict=True):
            with c, st.container(border=True):
                st.markdown(f"**{r['chip']}**")
                st.markdown(f"### {'GW' + str(r['gw']) if r['gw'] else 'When it pays'}")
                st.caption(r["why"])
    st.dataframe(
        table.rename(
            columns={
                "gw": "GW",
                "xi_xp": "XI xP",
                "bench_xp": "Bench xP",
                "captain": "Best captain",
                "captain_xp": "Captain xP",
                "doubles": "Your doubles",
                "blanks": "Your blanks",
            }
        ),
        hide_index=True,
        width="stretch",
    )
    if fh is not None and not fh.empty:
        st.dataframe(
            fh.rename(
                columns={"gw": "GW", "free_hit_xp": "Free Hit XI xP", "your_xi_xp": "Your XI xP", "gain": "Gain"}
            ),
            hide_index=True,
            width="stretch",
        )
    st.caption(
        f"Chip rules assumed: two of each chip per season, one set for GW1-{planner.HALF_SPLIT_GW} and one for "
        f"GW{planner.HALF_SPLIT_GW + 1}-38. Projections only reach {len(gws)} GWs ahead, so a big double "
        "gameweek further out won't show yet."
    )


def render() -> None:
    ctx = get_context()
    ui.page_header("Planner & Chips", "Plan transfers 3-5 weeks ahead and time your chips", ctx.gw)
    if app_settings.team_id() is None:
        render_onboarding()
        return
    team = load_my_team(ctx)
    if team is None:
        return
    _transfer_planner(ctx, team)
    _chip_planner(ctx, team)
