"""Player Explorer: filterable table of all metrics with a player detail view."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

import config as cfg
from fpl import data
from fpl.context import get_context
from fpl.model import SCORE_EXPLANATION, score_breakdown
from fpl.utils import (
    INK,
    INK_2,
    MUTED,
    SERIES_1,
    badge_url,
    fdr_cell_style,
    ownership_chip,
    page_header,
    photo_url,
    player_column_config,
    section,
    team_colour,
    with_badges,
)

TABLE_COLS = [
    "status_icon",
    "badge",
    "name",
    "team_short",
    "position",
    "price",
    "pred_next",
    "pred_next5",
    "quality",
    "form5",
    "mins_rel",
    "availability",
    "xg90",
    "xa90",
    "xgi90",
    "xgc90",
    "cs_rate",
    "saves90",
    "dc90",
    "bps90",
    "ict90",
    "ep_next",
    "fdr3",
    "fdr5",
    "next5_str",
    "pts_per_m",
    "pred_per_m",
    "selected_by_percent",
    "ownership_tag",
    "price_momentum",
    "net_transfers",
    "total_points",
    "news",
]


def _filters(p: pd.DataFrame) -> pd.DataFrame:
    c1, c2, c3, c4, c5 = st.columns([1.2, 1.6, 1.4, 1, 1.4])
    pos = c1.multiselect("Position", cfg.POSITIONS, default=cfg.POSITIONS)
    teams = c2.multiselect("Team", sorted(p["team_short"].unique()))
    lo, hi = float(p["price"].min()), float(p["price"].max())
    price = c3.slider("Price (£m)", lo, hi, (lo, hi), 0.1)
    min_mins = c4.number_input("Min. season minutes", 0, 4000, 90, 90)
    tags = c5.multiselect("Ownership", ["Template", "Popular", "Balanced", "Differential"])
    c6, c7 = st.columns([3, 1])
    search = c6.text_input("Search player", placeholder="e.g. Saka")
    available_only = c7.toggle("Available only", value=False)

    f = p[p["position"].isin(pos) & p["price"].between(*price) & (p["minutes"] >= min_mins)]
    if teams:
        f = f[f["team_short"].isin(teams)]
    if tags:
        f = f[f["ownership_tag"].isin(tags)]
    if search:
        mask = (
            f["web_name"].str.contains(search, case=False, na=False)
            | f["second_name"].str.contains(search, case=False, na=False)
            | f["first_name"].str.contains(search, case=False, na=False)
        )
        f = f[mask]
    if available_only:
        f = f[f["availability"] >= 0.75]
    return f


def _history_chart(g: pd.DataFrame) -> go.Figure:
    """Small multiples sharing the GW axis: points, xGI and minutes each get their own scale."""
    fig = make_subplots(
        rows=3,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.09,
        row_heights=[0.45, 0.3, 0.25],
        subplot_titles=("Points", "Expected goal involvement (xGI)", "Minutes"),
    )
    fig.add_bar(
        x=g["round"],
        y=g["points"],
        marker_color=SERIES_1,
        row=1,
        col=1,
        hovertemplate="GW%{x}: %{y} pts<extra></extra>",
    )
    fig.add_scatter(
        x=g["round"],
        y=g["xgi"],
        mode="lines+markers",
        line=dict(color=SERIES_1),
        row=2,
        col=1,
        hovertemplate="GW%{x}: %{y:.2f} xGI<extra></extra>",
    )
    fig.add_bar(
        x=g["round"], y=g["minutes"], marker_color=MUTED, row=3, col=1, hovertemplate="GW%{x}: %{y} min<extra></extra>"
    )
    fig.update_yaxes(range=[0, 190], tickvals=[0, 90, 180], row=3, col=1)
    fig.update_xaxes(title_text="Gameweek", dtick=2, row=3, col=1)
    fig.update_annotations(font=dict(size=12, color=INK_2), x=0, xanchor="left")
    fig.update_layout(height=460, showlegend=False, margin=dict(l=8, r=8, t=28, b=8), hovermode="x")
    return fig


def _player_detail(row: pd.Series, ctx) -> None:
    """Profile, form charts, upcoming fixtures and score breakdown for one player."""
    tag = ownership_chip(row["ownership_tag"])
    st.html(
        f'<div class="pcard" style="--team:{team_colour(row["team_short"])};padding:14px 16px;margin-top:18px">'
        f'<img class="ph" style="width:72px;height:72px" src="{photo_url(row["photo_code"])}" alt="">'
        f'<div class="bd"><div class="nm" style="font-size:1.35rem">'
        f'<img style="width:22px;height:22px" src="{badge_url(row["team_code"])}" alt="">'
        f"{row['first_name']} {row['second_name']}</div>"
        f'<div class="sb" style="font-size:.88rem;margin-top:4px">{row["team_name"]} · {row["position"]} · '
        f"£{row['price']:.1f}m · owned by {row['selected_by_percent']:.1f}% {tag} · {row['price_momentum']}</div></div>"
        f'<div class="xp" style="font-size:1rem;padding:6px 14px">{row["pred_next"]:.1f}<small>xP next</small></div>'
        f"</div>"
    )
    m = st.columns(5)
    m[0].metric("xP next 5 GWs", f"{row['pred_next5']:.1f}", border=True)
    m[1].metric("Form (last 5)", f"{row['form5']:.1f}", border=True)
    m[2].metric("Minutes played", f"{row['mins_rel']:.0%}", border=True, help="Of possible minutes, last 5 GWs")
    m[3].metric("Chance of playing", f"{row['availability']:.0%}", border=True)
    m[4].metric("xGI / 90", f"{row['xgi90']:.2f}", border=True)
    if row.get("news"):
        st.warning(row["news"])

    try:
        summary = data.get_element_summary(int(row["id"]))
    except data.FPLAPIError as exc:
        st.error(str(exc))
        return

    left, right = st.columns([3, 2], gap="large")
    with left:
        section("Season so far")
        hist = pd.DataFrame(summary.get("history", []))
        if hist.empty:
            st.info("No matches played this season yet.")
        else:
            hist["expected_goal_involvements"] = pd.to_numeric(hist["expected_goal_involvements"], errors="coerce")
            g = (
                hist.groupby("round")
                .agg(
                    points=("total_points", "sum"),
                    minutes=("minutes", "sum"),
                    xgi=("expected_goal_involvements", "sum"),
                )
                .reset_index()
            )
            with st.container(border=True):
                st.plotly_chart(_history_chart(g), width="stretch", config={"displayModeBar": False})
    with right:
        section("Upcoming fixtures")
        tf = ctx.team_fix[ctx.team_fix["team"] == row["team"]]
        rows = []
        for gw in ctx.upcoming_gws:
            g = tf[tf["gw"] == gw]
            if g.empty:
                rows.append({"GW": gw, "Opponent": "BLANK", "FDR": None, "xP": 0.0})
            for r in g.itertuples():
                rows.append(
                    {
                        "GW": gw,
                        "Opponent": f"{r.opp_short} ({'H' if r.is_home else 'A'})",
                        "FDR": r.fdr,
                        "xP": row.get(f"xp_{gw}", None),
                    }
                )
        fx = pd.DataFrame(rows)
        st.dataframe(
            fx.style.map(fdr_cell_style, subset=["FDR"]).format({"xP": "{:.2f}", "FDR": "{:.0f}"}, na_rep="–"),
            hide_index=True,
            width="stretch",
            height=330,
        )

    section("Why this score?", f"contribution of each metric to the quality score ({row['quality']:.2f})")
    bd = score_breakdown(row, ctx.settings.weights)
    fig = go.Figure(
        go.Bar(
            x=bd["contribution"],
            y=bd["metric"],
            orientation="h",
            marker_color=SERIES_1,
            customdata=bd[["raw", "normalised", "weight"]],
            hovertemplate="<b>%{y}</b><br>raw %{customdata[0]:.2f}<br>normalised "
            "%{customdata[1]:.2f}<br>weight %{customdata[2]:.0%}<extra></extra>",
        )
    )
    fig.update_layout(
        height=40 + 30 * len(bd),
        margin=dict(l=8, r=8, t=8, b=8),
        yaxis=dict(autorange="reversed", showgrid=False, tickfont=dict(color=INK)),
        xaxis_title="Contribution to quality (0-1)",
    )
    with st.container(border=True):
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})


def render() -> None:
    ctx = get_context()
    page_header("Player Explorer", "Every player, every metric. Filter, sort and click a row for details.", ctx.gw)
    with st.container(border=True):
        f = _filters(ctx.players)
    sort_labels = {
        "pred_next": "xP next GW",
        "pred_next5": "xP next 5 GWs",
        "pred_per_m": "xP5 per £m",
        "form5": "Form",
        "xgi90": "xGI/90",
        "total_points": "Total points",
        "selected_by_percent": "Ownership",
        "net_transfers": "Net transfers",
    }
    a, b, c = st.columns([2, 4, 1], vertical_alignment="bottom")
    sort_col = a.selectbox("Sort by", list(sort_labels), format_func=sort_labels.get)
    b.caption(f"**{len(f)}** players match · click a row to open the player")
    f = with_badges(f.sort_values(sort_col, ascending=False))
    c.download_button(
        "Download CSV",
        f[TABLE_COLS[2:]].to_csv(index=False),
        "fpl_players.csv",
        "text/csv",
        icon=":material/download:",
        width="stretch",
    )
    event = st.dataframe(
        f[TABLE_COLS],
        hide_index=True,
        width="stretch",
        height=520,
        column_config=player_column_config(),
        on_select="rerun",
        selection_mode="single-row",
        key="explorer_table",
    )
    with st.expander("How scores are built"):
        st.markdown(SCORE_EXPLANATION)

    selected = event.selection.rows if event and hasattr(event, "selection") else []
    if selected:
        _player_detail(f.iloc[selected[0]], ctx)
