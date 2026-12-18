"""Dashboard: gameweek overview, top picks per position, captain options."""

from __future__ import annotations

import plotly.graph_objects as go
import streamlit as st

import config as cfg
from fpl import history
from fpl.context import get_context
from fpl.model import SCORE_EXPLANATION
from fpl.utils import INK, INK_2, SERIES_1, cards, page_header, player_card, section


def _autosave(ctx) -> None:
    """Save this GW's predictions once (feeds the History Tracker)."""
    target = ctx.gw.next
    if target is None or st.session_state.get(f"autosaved_{target}"):
        return
    try:
        written = history.save_predictions(ctx.players, target)
        if written:
            st.toast(f"Saved GW{target} predictions to history ({written} players).", icon="💾")
    except Exception as exc:  # never break the dashboard over history I/O
        st.toast(f"Could not save history: {exc}", icon="⚠️")
    st.session_state[f"autosaved_{target}"] = True


def _captain_chart(caps) -> go.Figure:
    """Ranked bars: the top option in brand purple, the rest muted (emphasis, not colour-per-team)."""
    caps = caps.sort_values("pred_next")
    colours = ["#d9cfdd"] * (len(caps) - 1) + [SERIES_1]
    labels = caps["name"] + "  ·  " + caps["next_opp"]
    fig = go.Figure(
        go.Bar(
            x=caps["pred_next"],
            y=labels,
            orientation="h",
            marker_color=colours,
            customdata=caps[["team_name", "price", "selected_by_percent"]],
            hovertemplate="<b>%{y}</b><br>%{customdata[0]}<br>xP %{x:.2f}"
            "<br>£%{customdata[1]:.1f}m · owned %{customdata[2]:.1f}%<extra></extra>",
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
        font=dict(color=INK),
    )
    fig.update_layout(
        height=40 + 34 * len(caps),
        margin=dict(l=8, r=30, t=8, b=8),
        xaxis=dict(title="Predicted points next GW", showgrid=True),
        yaxis=dict(showgrid=False, tickfont=dict(color=INK, size=12)),
    )
    return fig


def render() -> None:
    ctx = get_context()
    p = ctx.players
    gw = ctx.gw
    dgw = int(p.groupby("team")["double_next"].first().sum())
    bgw = int(p.groupby("team")["blank_next"].first().sum())
    page_header(
        "Dashboard",
        "Top picks, captaincy and value for the next deadline",
        gw,
        extra_chips=[("Doubles / blanks", f"{dgw} / {bgw}")],
    )

    if p["data_weight"].iloc[0] < 1:
        st.info(
            f"Early season: predictions are blended {p['data_weight'].iloc[0]:.0%} model / "
            f"{1 - p['data_weight'].iloc[0]:.0%} FPL ep_next until GW{cfg.BLEND_FULL_AT_GW} is complete."
        )

    fit = p[p["availability"] >= 0.75]
    cap = fit.nlargest(1, "pred_next").iloc[0]
    val = fit[fit["mins_rel"] >= 0.6].nlargest(1, "pred_per_m").iloc[0]
    diff = fit[fit["ownership_tag"] == "Differential"].nlargest(1, "pred_next5")
    riser = p.nlargest(1, "net_transfers").iloc[0]
    m = st.columns(4)
    m[0].metric(
        "Top captain",
        cap["name"],
        f"{cap['pred_next']:.1f} xP · {cap['next_opp']}",
        delta_color="off",
        delta_arrow="off",
        border=True,
    )
    m[1].metric(
        "Best value (5 GWs)",
        val["name"],
        f"{val['pred_per_m']:.2f} xP per £m",
        delta_color="off",
        delta_arrow="off",
        border=True,
    )
    if not diff.empty:
        d = diff.iloc[0]
        m[2].metric(
            "Top differential",
            d["name"],
            f"{d['pred_next5']:.1f} xP · {d['selected_by_percent']:.1f}% owned",
            delta_color="off",
            delta_arrow="off",
            border=True,
        )
    m[3].metric(
        "Most transferred in",
        riser["name"],
        f"{riser['net_transfers']:+,} this GW",
        delta_color="off",
        delta_arrow="off",
        border=True,
    )

    head, ctrl = st.columns([3, 1], vertical_alignment="bottom")
    with ctrl:
        horizon = (
            st.segmented_control(
                "Rank by",
                ["Next GW", "Next 5 GWs"],
                default="Next GW",
                key="dash_horizon",
                label_visibility="collapsed",
            )
            or "Next GW"
        )
    col = "pred_next" if horizon == "Next GW" else "pred_next5"
    with head:
        section("Top picks by position", f"ranked by predicted points · {horizon.lower()}")
    cols = st.columns(4, gap="medium")
    names = {"GK": "Goalkeepers", "DEF": "Defenders", "MID": "Midfielders", "FWD": "Forwards"}
    for c, pos in zip(cols, cfg.POSITIONS):
        with c:
            st.markdown(
                f"<div style='font-weight:700;color:{INK_2};font-size:.8rem;text-transform:uppercase;"
                f"letter-spacing:.08em;margin-bottom:6px'>{names[pos]}</div>",
                unsafe_allow_html=True,
            )
            cards(p[(p["position"] == pos) & (p["availability"] >= 0.5)].nlargest(5, col), col)

    section("Captaincy", "players at least 75% likely to play")
    caps = fit.nlargest(10, "pred_next")
    left, right = st.columns([3, 2], gap="large")
    with left, st.container(border=True):
        st.plotly_chart(_captain_chart(caps), width="stretch", config={"displayModeBar": False})
    with right:
        html = ""
        for i, (_, r) in enumerate(caps.head(3).iterrows()):
            role = ["Captain", "Vice-captain", "Alternative"][i]
            html += player_card(r, r["pred_next"] * 2, "pts as C", title=f"{role}: {r['name']}")
        if not diff.empty:
            d = diff.iloc[0]
            html += player_card(d, d["pred_next"] * 2, "pts as C", title=f"Differential: {d['name']}")
        st.html(html)
        st.caption("Points as captain = predicted points × 2.")

    v1, v2 = st.columns(2, gap="large")
    with v1:
        section("Best value", "xP over 5 GWs per £m, nailed starters")
        best = fit[fit["mins_rel"] >= 0.6].nlargest(10, "pred_per_m")
        st.dataframe(
            best[["name", "team_short", "position", "price", "pred_next5", "pred_per_m"]],
            hide_index=True,
            width="stretch",
            column_config={
                "name": "Player",
                "team_short": "Team",
                "position": "Pos",
                "pred_per_m": st.column_config.ProgressColumn(
                    "xP5 / £m", format="%.2f", min_value=0, max_value=float(best["pred_per_m"].max()), color="#37003c"
                ),
                "pred_next5": st.column_config.NumberColumn("xP 5GW", format="%.1f"),
                "price": st.column_config.NumberColumn("£m", format="%.1f"),
            },
        )
    with v2:
        section("Price movers", "net transfers this gameweek")
        movers = p.reindex(p["net_transfers"].abs().sort_values(ascending=False).index).head(10)
        st.dataframe(
            movers[["name", "team_short", "price", "net_transfers", "price_momentum"]],
            hide_index=True,
            width="stretch",
            column_config={
                "name": "Player",
                "team_short": "Team",
                "price_momentum": "Signal",
                "net_transfers": st.column_config.NumberColumn("Net transfers", format="compact"),
                "price": st.column_config.NumberColumn("£m", format="%.1f"),
            },
        )

    with st.expander("How scores are built"):
        st.markdown(SCORE_EXPLANATION)
    _autosave(ctx)
