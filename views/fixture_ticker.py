"""Fixture Ticker: colour-coded grid of upcoming fixture difficulty for all teams."""

from __future__ import annotations

from html import escape

import numpy as np
import pandas as pd
import streamlit as st

from appkit import settings as app_settings
from appkit.context import get_context
from fpl.metrics import fixture_label
from ui import components as ui
from ui import theme


def _box(label: str, fdr_value: float, small: bool, cb: bool) -> str:
    bg, fg = theme.fdr_colours(fdr_value, cb)
    level = int(min(5, max(1, round(fdr_value))))
    return (
        f'<div class="box{" dbl" if small else ""}" style="background:{bg};color:{fg}" '
        f'title="Difficulty {fdr_value:.2f}">{escape(label)}<i>{level}</i></div>'
    )


def render() -> None:
    ctx = get_context()
    ui.page_header("Fixture Ticker", "Who has the easiest run? Doubles stack, blanks are grey.", ctx.gw)
    cb = app_settings.colour_blind_fdr()

    with st.container(border=True):
        c1, c2, c3 = st.columns(3)
        n = c1.slider("Gameweeks", 3, max(3, len(ctx.upcoming_gws)), min(6, len(ctx.upcoming_gws)))
        adjusted = c2.toggle(
            "Home/away-adjusted FDR",
            value=True,
            help=f"Home fixtures count {ctx.settings.home_advantage} easier, away ones harder.",
        )
        sort_by = c3.selectbox("Sort by", ["Easiest run (doubles help, blanks hurt)", "Average FDR", "Team name"])

    gws = ctx.upcoming_gws[:n]
    tf = ctx.team_fix[ctx.team_fix["gw"].isin(gws)]
    fdr_col = "adj_fdr" if adjusted else "fdr"
    blank_bg, blank_fg = theme.BLANK_CELL

    rows = []
    for team_id, t in ctx.teams.set_index("id").iterrows():
        mine = tf[tf["team"] == team_id]
        cells = []
        for gw in gws:
            g = mine[mine["gw"] == gw]
            if g.empty:
                cells.append(f'<div class="blank" style="background:{blank_bg};color:{blank_fg}">BLANK</div>')
            else:
                boxes = "".join(
                    _box(fixture_label(r.opp_short, r.is_home), getattr(r, fdr_col), len(g) > 1, cb)
                    for r in g.itertuples()
                )
                cells.append(f'<div class="cell">{boxes}</div>')
        rows.append(
            {
                "short": t["short_name"],
                "name": t["name"],
                "code": t["code"],
                "cells": cells,
                "avg_fdr": mine[fdr_col].mean() if not mine.empty else np.nan,
                "ease_sum": mine["ease"].sum(),
                "doubles": int((mine.groupby("gw").size() >= 2).sum()),
                "blanks": int(sum(1 for gw in gws if (mine["gw"] == gw).sum() == 0)),
            }
        )
    df = pd.DataFrame(rows)
    if sort_by.startswith("Easiest"):
        df = df.sort_values("ease_sum", ascending=False)
    elif sort_by == "Average FDR":
        df = df.sort_values("avg_fdr")
    else:
        df = df.sort_values("name")

    head = "".join(f'<th scope="col">GW{g}</th>' for g in gws)
    body = "".join(
        f'<tr><td class="team" scope="row">{ui.badge_img(r.code, 20)}{escape(r.short)}</td>'
        + "".join(f'<td class="f">{c}</td>' for c in r.cells)
        + f'<td class="avg">{"–" if pd.isna(r.avg_fdr) else f"{r.avg_fdr:.2f}"}</td></tr>'
        for r in df.itertuples()
    )
    legend = "".join(
        f'<span class="sw" style="background:{theme.fdr_colours(i, cb)[0]};color:{theme.fdr_colours(i, cb)[1]}">{i}</span>'
        for i in range(1, 6)
    )
    best, worst = df.iloc[0], df.iloc[-1]
    with st.container(border=True):
        st.html(
            f'<div class="legend">Easier {legend} Harder · number = difficulty · upper case = home, lower case = away</div>'
            f'<div class="tk-wrap"><table class="tk" aria-label="Fixture difficulty by team and gameweek">'
            f'<thead><tr><th class="l" scope="col">Team</th>{head}<th scope="col">Avg</th></tr></thead>'
            f"<tbody>{body}</tbody></table></div>"
        )
        st.caption(
            f"Easiest run over GW{gws[0]}-{gws[-1]}: {best['name']} (avg {best['avg_fdr']:.2f}). "
            f"Hardest: {worst['name']} (avg {worst['avg_fdr']:.2f})."
        )

    ui.section("Summary", "the same data as a table")
    summary = df[["short", "name", "avg_fdr", "ease_sum", "doubles", "blanks"]].rename(
        columns={
            "short": "Team",
            "name": "Club",
            "avg_fdr": "Avg FDR",
            "ease_sum": "Ease score",
            "doubles": "Doubles",
            "blanks": "Blanks",
        }
    )
    st.dataframe(
        summary,
        hide_index=True,
        width="stretch",
        column_config={
            "Avg FDR": st.column_config.NumberColumn(format="%.2f"),
            "Ease score": st.column_config.ProgressColumn(
                min_value=0,
                max_value=float(max(summary["Ease score"].max(), 1)),
                format="%.2f",
                color=ui.pal().series,
                help="Sum of fixture ease (0-1 each): doubles add, blanks don't.",
            ),
        },
    )
