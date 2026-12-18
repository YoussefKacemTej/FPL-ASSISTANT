"""Compare 2-4 players side by side: xP by GW, fixtures, form, minutes, price, breakdown."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from appkit import settings as app_settings
from appkit.context import get_context
from appkit.team import player_label
from fpl.model import score_breakdown
from ui import components as ui

# Up to four players need distinguishable colours; position (dash) is a second
# channel so identity never rests on colour alone.
SERIES = ["#37003c", "#e90052", "#0f7b8a", "#b26b00"]
SERIES_DARK = ["#d7a6e3", "#ff7a9a", "#5fd3e0", "#ffc65c"]
DASHES = ["solid", "dash", "dot", "dashdot"]


def render() -> None:
    ctx = get_context()
    p = ctx.players
    ui.page_header("Compare Players", "Side by side: projections, fixtures, form, minutes and why", ctx.gw)
    ids = p.sort_values("pred_next5", ascending=False)["id"].tolist()
    default = [i for i in app_settings.compare_ids() if i in set(ids)]
    chosen = st.multiselect(
        "Players (2-4)",
        ids,
        default=default,
        max_selections=app_settings.MAX_COMPARE,
        format_func=lambda i: player_label(p, i),
        placeholder="Pick players, or select rows in the Player Explorer",
    )
    st.session_state["compare_ids"] = list(chosen)
    if len(chosen) < 2:
        ui.empty_state("⚖", "Pick at least two players", "Use the box above or the Compare button in the Explorer.")
        return

    rows = p.set_index("id").loc[chosen].reset_index()
    cb = app_settings.colour_blind_fdr()
    colours = SERIES_DARK if ui.theme_mode() == "dark" else SERIES
    cols = st.columns(len(rows))
    for c, (i, r) in zip(cols, rows.iterrows(), strict=True):
        with c:
            st.html(
                ui.player_card(r, r["pred_next5"], "xP5", why=r["why"], colour_blind=cb)
                + f'<div style="height:4px;border-radius:2px;background:{colours[i]}" aria-hidden="true"></div>'
            )

    ui.section("Predicted points by gameweek")
    gws = [g for g in ctx.upcoming_gws[:5] if f"xp_{g}" in rows.columns]
    fig = go.Figure()
    for i, r in rows.iterrows():
        tf = ctx.team_fix[ctx.team_fix["team"] == r["team"]]
        opp = [
            " + ".join(
                f"{x.opp_short} ({'H' if x.is_home else 'A'}, FDR {x.fdr})" for x in tf[tf["gw"] == g].itertuples()
            )
            or "BLANK"
            for g in gws
        ]
        fig.add_scatter(
            x=[f"GW{g}" for g in gws],
            y=[r[f"xp_{g}"] for g in gws],
            name=r["name"],
            mode="lines+markers",
            line=dict(color=colours[i], dash=DASHES[i]),
            customdata=opp,
            hovertemplate=f"<b>{r['name']}</b> %{{x}}: %{{y:.2f}} xP<br>%{{customdata}}<extra></extra>",
        )
    fig.update_layout(height=340, yaxis_title="xP", hovermode="x unified", margin=dict(l=8, r=8, t=36, b=8))
    best = rows.loc[rows["pred_next5"].idxmax()]
    table = pd.DataFrame({"GW": gws} | {r["name"]: [round(r[f"xp_{g}"], 2) for g in gws] for _, r in rows.iterrows()})
    ui.chart(fig, f"Over the next {len(gws)} GWs {best['name']} projects highest ({best['pred_next5']:.1f} xP).", table)

    ui.section("Head to head")
    metrics = {
        "Price (£m)": ("price", "{:.1f}", False),
        "xP next GW": ("pred_next", "{:.2f}", True),
        "xP next 5": ("pred_next5", "{:.1f}", True),
        "xP5 per £m": ("pred_per_m", "{:.2f}", True),
        "Form (last 5)": ("form5", "{:.1f}", True),
        "Minutes %": ("mins_rel", "{:.0%}", True),
        "Chance of playing": ("availability", "{:.0%}", True),
        "xGI / 90": ("xgi90", "{:.2f}", True),
        "Clean-sheet rate": ("cs_rate", "{:.2f}", True),
        "Avg FDR next 5": ("fdr5", "{:.2f}", False),
        "Ownership %": ("selected_by_percent", "{:.1f}", False),
        "Total points": ("total_points", "{:.0f}", True),
        "Next 5": ("next5_str", "{}", None),
        "Why": ("why", "{}", None),
    }
    out = {"Metric": list(metrics)}
    for _, r in rows.iterrows():
        vals = []
        for col, fmt, _hb in metrics.values():
            v = r[col]
            vals.append(fmt.format(v) if v is not None and not (isinstance(v, float) and pd.isna(v)) else "–")
        out[r["name"]] = vals
    # Mark the best value per numeric row with ★ (text, not just colour)
    for m_i, (col, _fmt, hb) in enumerate(metrics.values()):
        if hb is None:
            continue
        series = rows[col].astype(float)
        if series.isna().all():
            continue
        win = series.idxmax() if hb else series.idxmin()
        out[rows.loc[win, "name"]][m_i] += " ★"
    st.dataframe(pd.DataFrame(out), hide_index=True, width="stretch")
    st.caption("★ = best of the group (lowest for price, fixture difficulty and ownership).")

    ui.section("What drives each score")
    bcols = st.columns(len(rows))
    for c, (i, r) in zip(bcols, rows.iterrows(), strict=True):
        bd = score_breakdown(r, ctx.settings.weights).head(6)
        f = go.Figure(
            go.Bar(
                x=bd["contribution"],
                y=bd["metric"],
                orientation="h",
                marker_color=colours[i],
                hovertemplate="%{y}: %{x:.3f}<extra></extra>",
            )
        )
        f.update_layout(
            height=260,
            margin=dict(l=8, r=8, t=30, b=8),
            title=f"{r['name']} · quality {r['quality']:.2f}",
            yaxis=dict(autorange="reversed", showgrid=False),
            xaxis=dict(range=[0, 0.35]),
        )
        with c:
            ui.chart(f, f"Top driver: {bd.iloc[0]['metric']}.", key=f"cmp_bd_{r['id']}")
