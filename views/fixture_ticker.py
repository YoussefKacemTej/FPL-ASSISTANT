"""Fixture Ticker: colour-coded grid of upcoming fixture difficulty for all teams."""

from __future__ import annotations

from html import escape

import numpy as np
import pandas as pd
import streamlit as st

import config as cfg
from fpl.context import get_context
from fpl.metrics import fixture_label
from fpl.utils import INK, INK_2, badge_url, page_header, section

_CSS = f"""
<style>
.tk {{ width:100%; border-collapse:separate; border-spacing:4px; font-size:.8rem; }}
.tk th {{ color:{INK_2}; font-weight:600; font-size:.72rem; text-transform:uppercase; letter-spacing:.06em;
          padding:2px 4px; text-align:center; }}
.tk th.l, .tk td.team {{ text-align:left; }}
.tk td.team {{ white-space:nowrap; font-weight:700; color:{INK}; padding-right:8px; }}
.tk td.team img {{ width:20px; height:20px; vertical-align:middle; margin-right:8px; }}
.tk td.f {{ padding:0; height:38px; min-width:74px; }}
.tk .cell {{ display:flex; flex-direction:column; gap:2px; height:100%; }}
.tk .fx {{ flex:1; border-radius:7px; display:flex; align-items:center; justify-content:center; font-weight:650;
           letter-spacing:.02em; }}
.tk .fx.dbl {{ font-size:.7rem; }}
.tk .blank {{ background:#ececec; color:#8a8a8a; border-radius:7px; height:100%; display:flex;
              align-items:center; justify-content:center; font-weight:600; font-size:.72rem; }}
.tk td.avg {{ text-align:center; font-weight:700; color:{INK}; font-variant-numeric:tabular-nums; }}
.legend {{ display:flex; gap:6px; align-items:center; font-size:.78rem; color:{INK_2}; margin:6px 0 2px; }}
.legend span.sw {{ width:26px; height:16px; border-radius:4px; display:inline-flex; align-items:center;
                   justify-content:center; font-size:.7rem; font-weight:700; }}
</style>
"""


def _fx_box(label: str, fdr_value: float, small: bool) -> str:
    level = int(min(5, max(1, round(fdr_value))))
    return (
        f'<div class="fx{" dbl" if small else ""}" style="background:{cfg.FDR_COLOURS[level]};'
        f'color:{cfg.FDR_TEXT_COLOURS[level]}" title="FDR {fdr_value:.2f}">{escape(label)}</div>'
    )


def render() -> None:
    ctx = get_context()
    page_header("Fixture Ticker", "Who has the easiest run? Doubles stack, blanks are grey.", ctx.gw)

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

    rows = []
    for team_id, t in ctx.teams.set_index("id").iterrows():
        mine = tf[tf["team"] == team_id]
        cells = []
        for gw in gws:
            g = mine[mine["gw"] == gw]
            if g.empty:
                cells.append('<div class="blank">BLANK</div>')
            else:
                boxes = "".join(
                    _fx_box(fixture_label(r.opp_short, r.is_home), getattr(r, fdr_col), len(g) > 1)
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

    head = "".join(f"<th>GW{g}</th>" for g in gws)
    body = "".join(
        f'<tr><td class="team"><img src="{badge_url(r.code)}" alt="">{escape(r.short)}</td>'
        + "".join(f'<td class="f">{c}</td>' for c in r.cells)
        + f'<td class="avg">{"–" if pd.isna(r.avg_fdr) else f"{r.avg_fdr:.2f}"}</td></tr>'
        for r in df.itertuples()
    )
    legend = "".join(
        f'<span class="sw" style="background:{cfg.FDR_COLOURS[i]};color:{cfg.FDR_TEXT_COLOURS[i]}">{i}</span>'
        for i in range(1, 6)
    )
    with st.container(border=True):
        st.html(
            _CSS
            + f'<div class="legend">Easier {legend} Harder · upper case = home, lower case = away</div>'
            + f'<table class="tk"><thead><tr><th class="l">Team</th>{head}<th>Avg</th></tr></thead>'
            + f"<tbody>{body}</tbody></table>"
        )

    section("Summary", "the same data as a table")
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
                color="#37003c",
                help="Sum of fixture ease (0-1 each): doubles add, blanks don't.",
            ),
        },
    )
