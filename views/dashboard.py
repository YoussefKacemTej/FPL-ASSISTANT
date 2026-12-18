"""Dashboard: onboarding, the gameweek action centre, top picks and captaincy."""

from __future__ import annotations

import logging
from datetime import UTC, datetime

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import config as cfg
from appkit import pages
from appkit import settings as app_settings
from appkit.context import AppContext, get_context
from appkit.store import history_store
from appkit.team import MyTeam, load_my_team
from fpl import explain, history, planner
from fpl.model import SCORE_EXPLANATION
from fpl.optimizer import best_xi, suggest_transfers
from fpl.types import Horizon
from ui import components as ui
from views.onboarding import render_onboarding

log = logging.getLogger(__name__)
POSITION_NAMES = {"GK": "Goalkeepers", "DEF": "Defenders", "MID": "Midfielders", "FWD": "Forwards"}


def _autosave(ctx: AppContext) -> None:
    """Save this GW's predictions once per session (feeds Model History)."""
    target = ctx.gw.next
    if target is None or st.session_state.get(f"autosaved_{target}"):
        return
    st.session_state[f"autosaved_{target}"] = True
    try:
        written = history_store().save(history.snapshot(ctx.players, target))
        if written:
            st.toast(f"Saved GW{target} predictions to history ({written} players).", icon=":material/save:")
    except Exception as exc:  # history I/O must never break the dashboard
        log.warning("autosave failed: %s", exc)
        st.toast("Couldn't save this week's predictions to history.", icon=":material/warning:")


# --------------------------------------------------------------------------- #
# Action centre
# --------------------------------------------------------------------------- #
def _step(n: int, title: str, detail: str) -> None:
    st.html(
        f'<div class="step"><div class="n">{n}</div><div><div class="t">{title}</div>'
        f'<div class="d">{detail}</div></div></div>'
    )


@st.fragment(run_every="60s")
def _deadline_step(ctx: AppContext) -> None:
    """Re-renders every minute without rerunning the page."""
    dl = ctx.gw.next_deadline
    if dl is None:
        _step(1, "No upcoming deadline", "The season is over, see you in August.")
        return
    left = ui.fmt_countdown(dl)
    hours = (dl - datetime.now(UTC)).total_seconds() / 3600
    urgency = " · <b>less than a day left</b>" if 0 < hours < 24 else ""
    _step(1, f"Deadline {ui.fmt_deadline(dl)}", f"{left} to go{urgency}")


def _action_centre(ctx: AppContext, team: MyTeam) -> None:
    from html import escape

    sq = team.squad
    p = ctx.players
    with st.container(border=True):
        top, right = st.columns([5, 2], vertical_alignment="center")
        top.markdown(f"#### This gameweek for **{team.entry.get('name', 'your team')}**")
        with right:
            pages.link("my-team", "Open My Team")

        _deadline_step(ctx)

        # 2. Squad alerts
        out = sq[(sq["availability"] < 0.75) | sq["blank_next"].astype(bool)]
        if out.empty:
            _step(2, "Squad alerts", "Everyone is fit and has a fixture.")
        else:
            items = []
            for _, r in out.iterrows():
                text, _cls = ui.status_text(r["status"], r["chance_of_playing_next_round"])
                reason = "blank GW" if r["blank_next"] else text.lower()
                items.append(f"<b>{escape(r['name'])}</b> ({reason})")
            _step(2, f"Squad alerts ({len(out)})", ", ".join(items))

        # 3. Transfers (1 move, rank over 5 GWs) with hit maths
        cols = ["id", "name", "team_short", "position", "team", "price", "pred_next", "pred_next5", "availability"]
        plans = suggest_transfers(
            sq[cols], p[cols], team.bank, team.free_transfers_est, 1, "next5", ctx.settings.bench_weight, top_n=1
        )
        if plans and plans[0].net("next5") >= 0.5:
            plan = plans[0]
            by_id = ctx.by_id
            ins, outs = by_id.loc[list(plan.in_ids)], by_id.loc[list(plan.out_ids)]
            why = escape(explain.transfer_because(plan.net("next5"), "5 GWs", ins, outs))
            hit = f" · costs {plan.hit} pts" if plan.hit else f" · uses 1 of {team.free_transfers_est} free"
            _step(3, f"Transfer: {escape(outs['name'].iloc[0])} → {escape(ins['name'].iloc[0])}{hit}", why)
        else:
            nxt = planner.next_free_transfers(team.free_transfers_est, 0)
            _step(
                3,
                "Transfer: roll it",
                f"No single move gains 0.5+ xP over 5 GWs. You'd have {nxt} free transfers next week.",
            )

        # 4. Captain & 5. bench (on the current squad)
        lu = best_xi(sq, "pred_next")
        by = sq.set_index("id")
        cap, vice = by.loc[lu.captain], by.loc[lu.vice]
        _step(
            4,
            f"Captain {escape(cap['name'])}, vice {escape(vice['name'])}",
            f"{cap['pred_next']:.1f} xP vs {vice['pred_next']:.1f} xP · {escape(explain.because(cap, 2))}",
        )
        bench = [escape(by.loc[i, "name"]) for i in lu.bench]
        _step(5, "Bench order", " → ".join(bench) + f" ({lu.bench_points:.1f} xP on the bench)")

        # 6. Chips (quick heuristic; the planner page has the full table)
        avail = planner.chip_availability(team.history, ctx.gw.next)
        doubles = int(sq["double_next"].astype(bool).sum())
        blanks = int(sq["blank_next"].astype(bool).sum())
        hint = "Save your chips this week."
        if doubles >= 4 and avail["bboost"]:
            hint = f"{doubles} of your players have a double: consider <b>Bench Boost</b>."
        elif blanks >= 4 and avail["freehit"]:
            hint = f"{blanks} of your players blank: consider <b>Free Hit</b>."
        elif bool(cap["double_next"]) and avail["3xc"]:
            hint = f"{escape(cap['name'])} has a double: consider <b>Triple Captain</b>."
        left_chips = [planner.CHIPS[c] for c, ok in avail.items() if ok]
        _step(6, "Chips", f"{hint} Available: {', '.join(left_chips) or 'none'}.")
        a, b, c = st.columns(3)
        with a:
            pages.link("transfers", "All transfer options")
        with b:
            pages.link("planner", "Plan 3-5 weeks ahead")
        with c:
            pages.link("compare", "Compare players")


# --------------------------------------------------------------------------- #
# Charts & lists
# --------------------------------------------------------------------------- #
def _captain_chart(caps: pd.DataFrame) -> go.Figure:
    """Ranked bars: the top option in the series colour, the rest muted (emphasis, not colour-per-team)."""
    pal = ui.pal()
    caps = caps.sort_values("pred_next")
    colours = [pal.muted] * (len(caps) - 1) + [pal.series]
    labels = caps["name"] + "  ·  " + caps["next_opp"]
    fig = go.Figure(
        go.Bar(
            x=caps["pred_next"],
            y=labels,
            orientation="h",
            marker_color=colours,
            customdata=caps[["team_name", "price", "selected_by_percent", "why"]],
            hovertemplate="<b>%{y}</b><br>%{customdata[0]}<br>xP %{x:.2f}"
            "<br>£%{customdata[1]:.1f}m · owned %{customdata[2]:.1f}%<br>%{customdata[3]}<extra></extra>",
        )
    )
    top = caps.iloc[-1]
    fig.add_annotation(
        x=top["pred_next"],
        y=labels.iloc[-1],
        text=f"<b>{top['pred_next']:.1f}</b>",
        showarrow=False,
        xanchor="left",
        xshift=6,
        font=dict(color=pal.ink),
    )
    fig.update_layout(
        height=40 + 34 * len(caps),
        margin=dict(l=8, r=30, t=8, b=8),
        xaxis=dict(title="Predicted points next GW", showgrid=True),
        yaxis=dict(showgrid=False, tickfont=dict(color=pal.ink, size=12)),
    )
    return fig


@st.fragment
def _top_picks(p: pd.DataFrame) -> None:
    """Horizon toggle reruns only this block."""
    head, ctrl = st.columns([3, 1], vertical_alignment="bottom")
    with ctrl:
        label = st.segmented_control(
            "Rank by",
            [h.label for h in Horizon],
            default=Horizon.NEXT_GW.label,
            key="dash_horizon",
            label_visibility="collapsed",
        )
    horizon = Horizon.from_label(label)
    with head:
        ui.section("Top picks by position", f"ranked by predicted points · {horizon.short}")
    cb = app_settings.colour_blind_fdr()
    cols = st.columns(4, gap="medium")
    for c, pos in zip(cols, cfg.POSITIONS, strict=True):
        with c:
            ui.sub_heading(POSITION_NAMES[pos])
            top = p[(p["position"] == pos) & (p["availability"] >= 0.5)].nlargest(5, horizon.column)
            ui.cards(top, horizon.column, "xP" if horizon is Horizon.NEXT_GW else "xP5", colour_blind=cb)


def render() -> None:
    ctx = get_context()
    p = ctx.players
    gw = ctx.gw
    dgw = int(p.groupby("team")["double_next"].first().sum())
    bgw = int(p.groupby("team")["blank_next"].first().sum())
    ui.page_header("Dashboard", "Your gameweek at a glance", gw, extra_chips=[("Doubles / blanks", f"{dgw} / {bgw}")])

    if gw.is_season_over:
        ui.empty_state("🏁", "Season complete", "Predictions return when next season's fixtures are published.")
        return
    if p["data_weight"].iloc[0] < 1:
        st.info(
            f"Early season: predictions are blended {p['data_weight'].iloc[0]:.0%} model / "
            f"{1 - p['data_weight'].iloc[0]:.0%} FPL ep_next until GW{cfg.BLEND_FULL_AT_GW} is complete.",
            icon=":material/info:",
        )

    if app_settings.team_id() is None:
        render_onboarding()
    else:
        welcome = st.session_state.pop("onb_welcome", None)
        if welcome:
            st.toast(f"Loaded {welcome}.", icon=":material/check_circle:")
        team = load_my_team(ctx)
        if team is not None:
            _action_centre(ctx, team)

    fit = p[p["availability"] >= 0.75]
    cap = fit.nlargest(1, "pred_next").iloc[0]
    val = fit[fit["mins_rel"] >= 0.6].nlargest(1, "pred_per_m").iloc[0]
    diff = fit[fit["ownership_tag"] == "Differential"].nlargest(1, "pred_next5")
    riser = p.nlargest(1, "net_transfers").iloc[0]
    items = [
        {
            "label": "Top captain",
            "value": cap["name"],
            "delta": f"{cap['pred_next']:.1f} xP · {cap['next_opp']}",
            "help": cap["why"] or None,
        },
        {"label": "Best value (5 GWs)", "value": val["name"], "delta": f"{val['pred_per_m']:.2f} xP per £m"},
    ]
    if not diff.empty:
        d = diff.iloc[0]
        items.append(
            {
                "label": "Top differential",
                "value": d["name"],
                "delta": f"{d['pred_next5']:.1f} xP5 · {d['selected_by_percent']:.1f}% owned",
            }
        )
    items.append(
        {"label": "Most transferred in", "value": riser["name"], "delta": f"{int(riser['net_transfers']):+,} this GW"}
    )
    ui.kpis(items, key="dash")

    _top_picks(p)

    ui.section("Captaincy", "players at least 75% likely to play")
    caps = fit.nlargest(10, "pred_next")
    left, right = st.columns([3, 2], gap="large")
    with left:
        top3 = caps.head(3)
        summary = (
            f"{top3.iloc[0]['name']} leads with {top3.iloc[0]['pred_next']:.1f} xP, ahead of "
            f"{top3.iloc[1]['name']} ({top3.iloc[1]['pred_next']:.1f}) and {top3.iloc[2]['name']} "
            f"({top3.iloc[2]['pred_next']:.1f})."
        )
        table = caps[["name", "team_short", "next_opp", "pred_next", "why"]].rename(
            columns={"name": "Player", "team_short": "Team", "next_opp": "Fixture", "pred_next": "xP", "why": "Why"}
        )
        ui.chart(_captain_chart(caps), summary, table)
    with right:
        cb = app_settings.colour_blind_fdr()
        html = ""
        for i, (_, r) in enumerate(caps.head(3).iterrows()):
            role = ["Captain", "Vice-captain", "Alternative"][i]
            html += ui.player_card(
                r, r["pred_next"] * 2, "as C", title=f"{role}: {r['name']}", why=r["why"], colour_blind=cb
            )
        if not diff.empty:
            d = diff.iloc[0]
            html += ui.player_card(
                d, d["pred_next"] * 2, "as C", title=f"Differential: {d['name']}", why=d["why"], colour_blind=cb
            )
        st.html(html)
        st.caption("Points as captain = predicted points × 2.")

    v1, v2 = st.columns(2, gap="large")
    with v1:
        ui.section("Best value", "xP over 5 GWs per £m, nailed starters")
        best = fit[fit["mins_rel"] >= 0.6].nlargest(10, "pred_per_m")
        st.dataframe(
            best[["name", "team_short", "position", "price", "pred_next5", "pred_per_m"]],
            hide_index=True,
            width="stretch",
            column_config=ui.player_column_config()
            | {
                "pred_per_m": st.column_config.ProgressColumn(
                    "xP5 / £m",
                    format="%.2f",
                    min_value=0,
                    max_value=float(best["pred_per_m"].max()),
                    color=ui.pal().series,
                )
            },
        )
    with v2:
        ui.section("Price movers", "net transfers this gameweek")
        movers = p.reindex(p["net_transfers"].abs().sort_values(ascending=False).index).head(10)
        st.dataframe(
            movers[["name", "team_short", "price", "net_transfers", "price_momentum"]],
            hide_index=True,
            width="stretch",
            column_config=ui.player_column_config()
            | {
                "price_momentum": st.column_config.TextColumn("Signal"),
                "net_transfers": st.column_config.NumberColumn("Net transfers", format="compact"),
            },
        )

    with st.expander("How scores are built", icon=":material/help:"):
        st.markdown(SCORE_EXPLANATION)
    _autosave(ctx)
