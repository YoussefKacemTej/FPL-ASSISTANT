"""History Tracker: saved weekly predictions vs actual points."""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

import config as cfg
from fpl import data, history
from fpl.context import get_context
from fpl.utils import AXIS, INK_2, MUTED, SERIES_1, page_header, section


def render() -> None:
    ctx = get_context()
    page_header("History Tracker", "How accurate is the model? Saved predictions vs actual points", ctx.gw)
    st.caption(
        "The Dashboard saves a snapshot of the model's predictions for each upcoming GW "
        f"to `{history.DB_PATH.relative_to(history.DB_PATH.parent.parent)}`. "
        "Once the GW finishes, they're compared with what actually happened."
    )

    c1, c2, c3 = st.columns([1, 1, 2], vertical_alignment="center")
    target = ctx.gw.next
    if target and c1.button(f"Save GW{target} predictions", icon=":material/save:"):
        n = history.save_predictions(ctx.players, target, overwrite=True)
        st.success(f"Saved {n} predictions for GW{target}.")

    preds = history.load_predictions()
    if not preds.empty:
        c2.download_button(
            "Export CSV",
            preds.to_csv(index=False),
            "fpl_predictions_history.csv",
            "text/csv",
            icon=":material/download:",
        )
    upload = c3.file_uploader("Import CSV (e.g. after redeploying on Streamlit Cloud)", type="csv")
    if upload is not None and not st.session_state.get(f"imported_{upload.file_id}"):
        try:
            n = history.import_csv(pd.read_csv(upload))
            st.session_state[f"imported_{upload.file_id}"] = True
            st.success(f"Imported {n} rows.")
            preds = history.load_predictions()
        except ValueError as exc:
            st.error(str(exc))

    if preds.empty:
        st.info("No predictions saved yet - open the Dashboard before a deadline and come back after the GW.")
        return

    saved = sorted(preds["target_gw"].unique())
    finished = [g for g in saved if g in ctx.gw.finished]
    pending = [g for g in saved if g not in ctx.gw.finished]
    st.write(
        f"Saved GWs: {', '.join(map(str, saved))}"
        + (f" · awaiting results: {', '.join(map(str, pending))}" if pending else "")
    )
    if not finished:
        st.info("None of the saved gameweeks have finished yet.")
        return

    try:
        actuals = pd.concat(
            [data.get_event_live(int(g))[["id", "gw", "total_points", "minutes"]] for g in finished], ignore_index=True
        )
    except data.FPLAPIError as exc:
        st.error(str(exc))
        return
    joined, summary = history.evaluate(preds[preds["target_gw"].isin(finished)], actuals)

    section("Model accuracy", f"{len(finished)} finished gameweek{'s' if len(finished) != 1 else ''}")
    m = st.columns(4)
    m[0].metric(
        "Avg error (MAE)",
        f"{summary['mae'].mean():.2f} pts",
        border=True,
        help="Mean absolute error over relevant players.",
    )
    m[1].metric(
        "Rank correlation",
        f"{summary['spearman'].mean():.2f}",
        border=True,
        help="Spearman: 1 = perfect ordering, 0 = random.",
    )
    m[2].metric(
        "Top picks avg",
        f"{summary['top_picks_avg'].mean():.2f} pts",
        f"{summary['top_picks_avg'].mean() - summary['starters_avg'].mean():+.2f} vs avg starter",
        border=True,
    )
    m[3].metric(
        "Captain pick avg",
        f"{summary['captain_pts'].mean():.1f} pts",
        f"best possible {summary['best_pts'].mean():.1f}",
        delta_color="off",
        delta_arrow="off",
        border=True,
    )

    left, right = st.columns(2, gap="large")
    with left:
        section("Model picks vs average starter")
        fig = go.Figure()
        for col, name, colour in [("top_picks_avg", "Top picks", SERIES_1), ("starters_avg", "Avg starter", MUTED)]:
            fig.add_scatter(
                x=summary["gw"],
                y=summary[col],
                name=name,
                mode="lines+markers",
                line=dict(color=colour),
                hovertemplate=f"{name}: %{{y:.2f}} pts<extra></extra>",
            )
            # Direct label at the line end instead of a legend
            fig.add_annotation(
                x=summary["gw"].iloc[-1],
                y=summary[col].iloc[-1],
                text=name,
                showarrow=False,
                xanchor="left",
                xshift=10,
                font=dict(color=INK_2, size=12),
            )
        fig.update_layout(
            height=340,
            showlegend=False,
            hovermode="x unified",
            margin=dict(l=8, r=90, t=8, b=8),
            xaxis=dict(title="Gameweek", dtick=1),
            yaxis=dict(title="Actual points (avg)"),
        )
        with st.container(border=True):
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
    with right:
        section("Captain pick vs best player")
        fig = go.Figure()
        fig.add_bar(
            x=summary["gw"],
            y=summary["captain_pts"],
            name="Captain pick",
            marker_color=SERIES_1,
            customdata=summary["captain"],
            hovertemplate="%{customdata}: %{y} pts<extra></extra>",
        )
        fig.add_bar(
            x=summary["gw"],
            y=summary["best_pts"],
            name="Best player",
            marker_color=MUTED,
            hovertemplate="Best: %{y} pts<extra></extra>",
        )
        fig.update_layout(
            height=340,
            barmode="group",
            bargap=0.3,
            bargroupgap=0.08,
            margin=dict(l=8, r=8, t=8, b=8),
            legend=dict(y=1.0),
            xaxis=dict(title="Gameweek", dtick=1),
            yaxis=dict(title="Points"),
        )
        with st.container(border=True):
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})

    head, ctrl = st.columns([3, 1], vertical_alignment="bottom")
    gw_pick = ctrl.selectbox("Gameweek", finished[::-1])
    with head:
        section(f"GW{gw_pick}: predicted vs actual", "one panel per position · dotted line = perfect prediction")
    g = joined[(joined["target_gw"] == gw_pick) & ((joined["pred_next"] >= 1) | (joined["minutes"] > 0))]
    fig = px.scatter(
        g,
        x="pred_next",
        y="actual",
        facet_col="position",
        category_orders={"position": cfg.POSITIONS},
        hover_name="name",
        labels={"pred_next": "Predicted", "actual": "Actual"},
        color_discrete_sequence=[SERIES_1],
    )
    fig.update_traces(marker=dict(size=9, opacity=0.6, line=dict(width=1.5, color="#ffffff")))
    hi = float(max(g["pred_next"].max(), g["actual"].max(), 1))
    for i in range(1, len(cfg.POSITIONS) + 1):
        fig.add_shape(type="line", x0=0, y0=0, x1=hi, y1=hi, line=dict(dash="dot", color=AXIS, width=1.5), row=1, col=i)
    fig.for_each_annotation(lambda a: a.update(text=a.text.split("=")[-1], font=dict(color=INK_2, size=12)))
    fig.update_layout(height=340, margin=dict(l=8, r=8, t=30, b=8))
    with st.container(border=True):
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})

    t1, t2 = st.columns(2, gap="large")
    with t1:
        section("Per-gameweek summary")
        st.dataframe(
            summary.rename(
                columns={
                    "gw": "GW",
                    "players": "Players",
                    "mae": "MAE",
                    "bias": "Bias",
                    "spearman": "Rank corr.",
                    "top_picks_avg": "Top picks",
                    "starters_avg": "Starters",
                    "captain": "Captain pick",
                    "captain_pts": "Capt. pts",
                    "best_pts": "Best pts",
                }
            ).round(2),
            hide_index=True,
            width="stretch",
        )
    with t2:
        section(f"GW{gw_pick} top picks", "predicted vs actual")
        tp = joined[(joined["target_gw"] == gw_pick) & (joined["is_top_pick"] == 1)].sort_values(
            ["position", "rank_pos"]
        )
        st.dataframe(
            tp[["position", "rank_pos", "name", "team_short", "pred_next", "actual", "minutes"]],
            hide_index=True,
            width="stretch",
            column_config={
                "position": "Pos",
                "rank_pos": "Rank",
                "name": "Player",
                "team_short": "Team",
                "pred_next": st.column_config.NumberColumn("Predicted", format="%.1f"),
                "actual": "Actual",
                "minutes": "Min",
            },
        )
