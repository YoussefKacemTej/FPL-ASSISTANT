"""Model History: saved weekly predictions vs actual points, per position and preset."""

from __future__ import annotations

import logging

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

import config as cfg
from appkit import cache
from appkit.context import AppContext, build_for, get_context
from appkit.store import history_store, store_kind
from fpl import history
from fpl.api import FPLAPIError
from fpl.model import ModelSettings
from ui import components as ui

log = logging.getLogger(__name__)


def _save_presets(ctx: AppContext, target: int) -> int:
    """Snapshot what every preset predicts for ``target`` (once), for the backtest."""
    store = history_store()
    have = store.saved()
    done = set(have.loc[have["target_gw"] == target, "preset"]) if not have.empty else set()
    written = 0
    for name in cfg.PRESETS:
        if name in done:
            continue
        players = build_for(ModelSettings.from_preset(name)).players
        written += store.save(history.snapshot(players, target, preset=name))
    return written


def _controls(ctx: AppContext) -> pd.DataFrame:
    store = history_store()
    c1, c2, c3 = st.columns([1.2, 1, 2], vertical_alignment="center")
    target = ctx.gw.next
    if target and c1.button(f"Save GW{target} predictions", icon=":material/save:"):
        n = store.save(history.snapshot(ctx.players, target), overwrite=True)
        st.toast(f"Saved {n} predictions for GW{target}.", icon=":material/save:")
    preds = store.load()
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
            n = store.import_rows(pd.read_csv(upload))
            st.session_state[f"imported_{upload.file_id}"] = True
            st.toast(f"Imported {n} rows.", icon=":material/upload:")
            preds = store.load()
        except ValueError as exc:
            st.error(str(exc))
    if target and not st.session_state.get(f"presets_saved_{target}"):
        with st.spinner("Saving each preset's predictions for the backtest (once per gameweek)…"):
            try:
                if _save_presets(ctx, target):
                    preds = store.load()
            except Exception as exc:  # history I/O must not break the page
                log.warning("preset snapshot failed: %s", exc)
        st.session_state[f"presets_saved_{target}"] = True
    return preds


def _trend_chart(summary: pd.DataFrame) -> go.Figure:
    pal = ui.pal()
    fig = go.Figure()
    for col, name, colour in [("top_picks_avg", "Top picks", pal.series), ("starters_avg", "Avg starter", pal.muted)]:
        fig.add_scatter(
            x=summary["gw"],
            y=summary[col],
            name=name,
            mode="lines+markers",
            line=dict(color=colour),
            hovertemplate=f"{name}: %{{y:.2f}} pts<extra></extra>",
        )
        fig.add_annotation(
            x=summary["gw"].iloc[-1],
            y=summary[col].iloc[-1],
            text=name,
            showarrow=False,
            xanchor="left",
            xshift=10,
            font=dict(color=pal.ink_2, size=12),
        )
    fig.update_layout(
        height=320,
        showlegend=False,
        hovermode="x unified",
        margin=dict(l=8, r=90, t=8, b=8),
        xaxis=dict(title="Gameweek", dtick=1),
        yaxis=dict(title="Actual points (avg)"),
    )
    return fig


def _calibration_chart(cal: pd.DataFrame) -> go.Figure:
    pal = ui.pal()
    hi = float(max(cal["predicted"].max(), cal["actual"].max(), 1)) * 1.1
    fig = go.Figure()
    fig.add_scatter(
        x=[0, hi],
        y=[0, hi],
        mode="lines",
        line=dict(dash="dot", color=pal.ink_2, width=1.5),
        hoverinfo="skip",
        name="Perfect",
    )
    fig.add_scatter(
        x=cal["predicted"],
        y=cal["actual"],
        mode="lines+markers",
        line=dict(color=pal.series),
        marker=dict(size=8 + cal["count"].clip(upper=200) / 20),
        customdata=cal[["bucket", "count"]],
        hovertemplate="Predicted %{customdata[0]}: avg %{x:.2f} → actual %{y:.2f} "
        "(%{customdata[1]} players)<extra></extra>",
        name="Model",
    )
    fig.update_layout(
        height=320,
        showlegend=False,
        margin=dict(l=8, r=8, t=8, b=8),
        xaxis=dict(title="Predicted points (bucket average)", range=[0, hi]),
        yaxis=dict(title="Actual points (average)", range=[0, hi]),
    )
    return fig


def render() -> None:
    ctx = get_context()
    ui.page_header("Model History", "How accurate is the model? Saved predictions vs actual points", ctx.gw)
    st.caption(
        f"The Dashboard saves a snapshot of the predictions for each upcoming GW to the {store_kind()}. "
        "This page also saves what each preset predicts, so presets can be compared once the GW is played."
    )
    preds = _controls(ctx)
    if preds.empty:
        ui.empty_state(
            "🗂",
            "No predictions saved yet",
            "Open the Dashboard before a deadline, then come back after the gameweek has been played.",
        )
        return

    saved = sorted(preds["target_gw"].unique())
    finished = [g for g in saved if g in ctx.gw.finished]
    pending = [g for g in saved if g not in ctx.gw.finished]
    st.write(
        f"Saved GWs: {', '.join(map(str, saved))}"
        + (f" · awaiting results: {', '.join(map(str, pending))}" if pending else "")
    )
    if not finished:
        ui.empty_state(
            "⏳",
            "Waiting for results",
            f"GW{pending[0]} predictions are saved. Accuracy appears here once that gameweek has finished.",
        )
        return

    try:
        actuals = pd.concat(
            [cache.get_event_live(int(g))[["id", "gw", "total_points", "minutes"]] for g in finished], ignore_index=True
        )
    except FPLAPIError as exc:
        ui.error_state(exc, key="hist_retry")
        return
    done = preds[preds["target_gw"].isin(finished)]
    joined_all, summary_all = history.evaluate(done, actuals)
    main = history.CURRENT if (summary_all["preset"] == history.CURRENT).any() else summary_all["preset"].iloc[0]
    summary = summary_all[summary_all["preset"] == main].sort_values("gw")
    joined = joined_all[joined_all["preset"] == main]

    ui.section("Model accuracy", f"{len(finished)} finished gameweek{'s' if len(finished) != 1 else ''}")
    ui.kpis(
        [
            {
                "label": "Avg error (MAE)",
                "value": f"{summary['mae'].mean():.2f} pts",
                "help": "Mean absolute error over players predicted 2+ or who played.",
            },
            {
                "label": "Rank correlation",
                "value": f"{summary['spearman'].mean():.2f}",
                "help": "Spearman: 1 = perfect ordering, 0 = random.",
            },
            {
                "label": "Top picks avg",
                "value": f"{summary['top_picks_avg'].mean():.2f} pts",
                "delta": f"{summary['top_picks_avg'].mean() - summary['starters_avg'].mean():+.2f} vs avg starter",
                "neutral": False,
            },
            {
                "label": "Captain pick avg",
                "value": f"{summary['captain_pts'].mean():.1f} pts",
                "delta": f"best possible {summary['best_pts'].mean():.1f}",
            },
        ],
        key="hist",
    )

    left, right = st.columns(2, gap="large")
    with left:
        ui.section("Model picks vs average starter")
        diff = summary["top_picks_avg"].mean() - summary["starters_avg"].mean()
        ui.chart(
            _trend_chart(summary),
            f"On average the model's top picks scored {diff:+.2f} points vs a typical 60-minute starter.",
            summary[["gw", "top_picks_avg", "starters_avg"]].round(2),
        )
    with right:
        ui.section("Calibration", "are 5-point predictions really worth 5 points?")
        cal = history.calibration(joined)
        if cal.empty:
            ui.empty_state("📉", "Not enough data yet", "Calibration needs a few finished gameweeks.")
        else:
            worst = cal.iloc[(cal["actual"] - cal["predicted"]).abs().argmax()]
            ui.chart(
                _calibration_chart(cal),
                f"Dots on the dotted line are perfectly calibrated. Largest gap: predictions around "
                f"{worst['predicted']:.1f} scored {worst['actual']:.1f} on average.",
                cal.round(2),
            )

    ui.section("Accuracy by position")
    by_pos = history.accuracy_by_position(joined)
    st.dataframe(
        by_pos.round(2),
        hide_index=True,
        width="stretch",
        column_config={
            "position": "Pos",
            "players": "Player-GWs",
            "mae": "MAE",
            "bias": "Bias",
            "spearman": "Rank corr.",
        },
    )

    presets = summary_all[summary_all["preset"] != history.CURRENT]
    ui.section("How the presets would have done", "same gameweeks, each preset's own predictions")
    if presets.empty:
        st.caption("Preset snapshots start from the first gameweek this page is opened before the deadline.")
    else:
        agg = (
            presets.groupby("preset")
            .agg(
                gws=("gw", "nunique"),
                mae=("mae", "mean"),
                spearman=("spearman", "mean"),
                top_picks=("top_picks_avg", "mean"),
                captain=("captain_pts", "mean"),
            )
            .reset_index()
        )
        agg["preset"] = agg["preset"].map(lambda n: cfg.PRESETS.get(n, {}).get("label", n))
        st.dataframe(
            agg.sort_values("spearman", ascending=False).round(2),
            hide_index=True,
            width="stretch",
            column_config={
                "preset": "Preset",
                "gws": "GWs",
                "mae": "MAE",
                "spearman": "Rank corr.",
                "top_picks": "Top picks avg",
                "captain": "Captain avg",
            },
        )

    head, ctrl = st.columns([3, 1], vertical_alignment="bottom")
    gw_pick = ctrl.selectbox("Gameweek", finished[::-1])
    with head:
        ui.section(f"GW{gw_pick}: predicted vs actual", "one panel per position · dotted line = perfect")
    g = joined[(joined["target_gw"] == gw_pick) & ((joined["pred_next"] >= 1) | (joined["minutes"] > 0))]
    pal = ui.pal()
    fig = px.scatter(
        g,
        x="pred_next",
        y="actual",
        facet_col="position",
        category_orders={"position": cfg.POSITIONS},
        hover_name="name",
        labels={"pred_next": "Predicted", "actual": "Actual"},
        color_discrete_sequence=[pal.series],
    )
    fig.update_traces(marker=dict(size=9, opacity=0.6, line=dict(width=1.5, color=pal.surface)))
    hi = float(max(g["pred_next"].max(), g["actual"].max(), 1))
    for i in range(1, len(cfg.POSITIONS) + 1):
        fig.add_shape(
            type="line", x0=0, y0=0, x1=hi, y1=hi, line=dict(dash="dot", color=pal.ink_2, width=1.5), row=1, col=i
        )
    fig.for_each_annotation(lambda a: a.update(text=a.text.split("=")[-1], font=dict(color=pal.ink_2, size=12)))
    fig.update_layout(height=340, margin=dict(l=8, r=8, t=30, b=8))
    row = summary[summary["gw"] == gw_pick].iloc[0]
    ui.chart(
        fig,
        f"GW{gw_pick}: MAE {row['mae']:.2f}, rank correlation {row['spearman']:.2f}; captain pick "
        f"{row['captain']} scored {row['captain_pts']:.0f}.",
        g[["name", "position", "pred_next", "actual", "minutes"]].sort_values("actual", ascending=False),
    )

    t1, t2 = st.columns(2, gap="large")
    with t1:
        ui.section("Per-gameweek summary")
        st.dataframe(
            summary.drop(columns=["preset"])
            .rename(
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
            )
            .round(2),
            hide_index=True,
            width="stretch",
        )
    with t2:
        ui.section(f"GW{gw_pick} top picks", "predicted vs actual")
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
