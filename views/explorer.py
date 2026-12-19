"""Player Explorer: filters, saved views, column picker, details, compare & watch."""

from __future__ import annotations

import json
import logging
from html import escape

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

import config as cfg
from appkit import cache, pages
from appkit import settings as app_settings
from appkit.context import AppContext, get_context
from fpl import history
from fpl.api import FPLAPIError
from fpl.model import SCORE_EXPLANATION, score_breakdown
from ui import components as ui

log = logging.getLogger(__name__)

ALL_COLS = [
    "status_label",
    "photo",
    "badge",
    "name",
    "team_short",
    "position",
    "price",
    "pred_next",
    "pred_next5",
    "why",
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
DEFAULT_COLS = [
    "status_label",
    "photo",
    "badge",
    "name",
    "team_short",
    "position",
    "price",
    "pred_next",
    "pred_next5",
    "why",
    "form5",
    "mins_rel",
    "xgi90",
    "fdr5",
    "selected_by_percent",
    "price_momentum",
]
FILTER_KEYS = ["ex_pos", "ex_teams", "ex_price", "ex_mins", "ex_tags", "ex_search", "ex_avail", "ex_cols", "ex_sort"]
VIEWS_FILE = history.DATA_DIR / "explorer_views.json"
SORT_LABELS = {
    "pred_next": "xP next GW",
    "pred_next5": "xP next 5 GWs",
    "pred_per_m": "xP5 per £m",
    "form5": "Form",
    "xgi90": "xGI/90",
    "total_points": "Total points",
    "selected_by_percent": "Ownership",
    "net_transfers": "Net transfers",
}
BUILTIN_VIEWS: dict[str, dict] = {
    "Differentials under £7m": {
        "ex_tags": ["Differential"],
        "ex_price": (3.5, 7.0),
        "ex_sort": "pred_next5",
        "ex_avail": True,
    },
    "Budget defenders": {"ex_pos": ["DEF"], "ex_price": (3.5, 5.0), "ex_sort": "pred_per_m", "ex_avail": True},
    "Premium attackers": {"ex_pos": ["MID", "FWD"], "ex_price": (9.0, 16.0), "ex_sort": "pred_next5"},
}


# --------------------------------------------------------------------------- #
# Saved views (local JSON; on Streamlit Cloud they last until the app restarts)
# --------------------------------------------------------------------------- #
def _load_views() -> dict[str, dict]:
    try:
        return json.loads(VIEWS_FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _save_views(views: dict[str, dict]) -> None:
    VIEWS_FILE.parent.mkdir(parents=True, exist_ok=True)
    VIEWS_FILE.write_text(json.dumps(views, indent=1), encoding="utf-8")


def _apply_view(view: dict, price_range: tuple[float, float]) -> None:
    ss = st.session_state
    defaults = _defaults(price_range)
    for k in FILTER_KEYS:
        value = view.get(k, defaults[k])
        if k == "ex_price":
            lo, hi = value
            value = (max(price_range[0], float(lo)), min(price_range[1], float(hi)))
        ss[k] = list(value) if isinstance(value, list) else value


def _defaults(price_range: tuple[float, float]) -> dict:
    return {
        "ex_pos": list(cfg.POSITIONS),
        "ex_teams": [],
        "ex_price": price_range,
        "ex_mins": 90,
        "ex_tags": [],
        "ex_search": "",
        "ex_avail": False,
        "ex_cols": list(DEFAULT_COLS),
        "ex_sort": "pred_next",
    }


def _current_view() -> dict:
    ss = st.session_state
    return {k: (list(ss[k]) if isinstance(ss.get(k), tuple) else ss.get(k)) for k in FILTER_KEYS}


# --------------------------------------------------------------------------- #
# Filters
# --------------------------------------------------------------------------- #
def _filters(p: pd.DataFrame) -> pd.DataFrame:
    ss = st.session_state
    lo, hi = float(p["price"].min()), float(p["price"].max())
    for k, v in _defaults((lo, hi)).items():
        ss.setdefault(k, v)

    saved = _load_views()
    names = list(BUILTIN_VIEWS) + [n for n in saved if n not in BUILTIN_VIEWS]
    v1, v2, v3 = st.columns([2, 2, 1], vertical_alignment="bottom")
    choice = v1.selectbox("Saved views", names, index=None, placeholder="Load a saved view…", key="ex_view_pick")
    if choice and ss.get("ex_view_loaded") != choice:
        _apply_view(BUILTIN_VIEWS.get(choice) or saved[choice], (lo, hi))
        ss["ex_view_loaded"] = choice
        st.rerun(scope="fragment")
    new_name = v2.text_input("Save current filters as", placeholder="e.g. My shortlist", key="ex_view_name")
    if v3.button("Save view", icon=":material/bookmark_add:", width="stretch", disabled=not new_name):
        saved[new_name] = _current_view()
        _save_views(saved)
        st.toast(f"Saved view “{new_name}”.", icon=":material/bookmark:")

    c1, c2, c3, c4, c5 = st.columns([1.2, 1.6, 1.4, 1, 1.4])
    pos = c1.multiselect("Position", cfg.POSITIONS, key="ex_pos")
    teams = c2.multiselect("Team", sorted(p["team_short"].unique()), key="ex_teams")
    price = c3.slider("Price (£m)", lo, hi, step=0.1, key="ex_price")
    min_mins = c4.number_input("Min. season minutes", 0, 4000, step=90, key="ex_mins")
    tags = c5.multiselect("Ownership", ["Template", "Popular", "Balanced", "Differential"], key="ex_tags")
    c6, c7 = st.columns([3, 1], vertical_alignment="bottom")
    search = c6.text_input("Search player", placeholder="e.g. Saka", key="ex_search")
    available_only = c7.toggle("Available only", key="ex_avail")

    f = p[p["position"].isin(pos or cfg.POSITIONS) & p["price"].between(*price) & (p["minutes"] >= min_mins)]
    if teams:
        f = f[f["team_short"].isin(teams)]
    if tags:
        f = f[f["ownership_tag"].isin(tags)]
    if search:
        mask = (
            f["web_name"].str.contains(search, case=False, na=False, regex=False)
            | f["second_name"].str.contains(search, case=False, na=False, regex=False)
            | f["first_name"].str.contains(search, case=False, na=False, regex=False)
        )
        f = f[mask]
    if available_only:
        f = f[f["availability"] >= 0.75]
    return f


# --------------------------------------------------------------------------- #
# Player detail
# --------------------------------------------------------------------------- #
def _history_chart(g: pd.DataFrame) -> go.Figure:
    """Small multiples sharing the GW axis: points, xGI and minutes each get their own scale."""
    pal = ui.pal()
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
        marker_color=pal.series,
        row=1,
        col=1,
        customdata=g[["opponent", "minutes"]],
        hovertemplate="GW%{x} vs %{customdata[0]}: %{y} pts (%{customdata[1]} min)<extra></extra>",
    )
    fig.add_scatter(
        x=g["round"],
        y=g["xgi"],
        mode="lines+markers",
        line=dict(color=pal.series),
        row=2,
        col=1,
        hovertemplate="GW%{x}: %{y:.2f} xGI<extra></extra>",
    )
    fig.add_bar(
        x=g["round"],
        y=g["minutes"],
        marker_color=pal.muted,
        row=3,
        col=1,
        hovertemplate="GW%{x}: %{y} min<extra></extra>",
    )
    fig.update_yaxes(range=[0, 190], tickvals=[0, 90, 180], row=3, col=1)
    fig.update_xaxes(title_text="Gameweek", dtick=2, row=3, col=1)
    fig.update_annotations(font=dict(size=12, color=pal.ink_2), x=0, xanchor="left")
    fig.update_layout(height=460, showlegend=False, margin=dict(l=8, r=8, t=28, b=8), hovermode="x")
    return fig


def player_detail(row: pd.Series, ctx: AppContext) -> None:
    """Profile, form charts, upcoming fixtures and score breakdown for one player."""
    cb = app_settings.colour_blind_fdr()
    name = escape(f"{row['first_name']} {row['second_name']}")
    status = ui.status_badge(row["status"], row["chance_of_playing_next_round"])
    st.html(
        f'<div class="pcard" style="--team:{ui.team_colour(row["team_short"])};padding:14px 16px;margin-top:18px">'
        f'<div class="ph" role="img" aria-label="Photo of {name}" style="width:72px;height:72px;'
        f'background-image:url(&quot;{ui.photo_url(row["photo_code"])}&quot;)"></div>'
        f'<div class="bd"><h2 class="nm" style="font-size:1.35rem;margin:0;padding:0">'
        f"{ui.badge_img(row['team_code'], 22, row['team_name'])}{name}{status}</h2>"
        f'<div class="sb" style="font-size:.88rem;margin-top:4px">{escape(row["team_name"])} · {row["position"]} · '
        f"£{row['price']:.1f}m · owned by {row['selected_by_percent']:.1f}% "
        f"{ui.ownership_chip(row['ownership_tag'])} · {escape(row['price_momentum'])}</div>"
        f'<div class="why">{escape(row["why"] or "")}</div></div>'
        f'<div class="xp" style="font-size:1rem;padding:6px 14px">{row["pred_next"]:.1f}<small>xP next</small></div>'
        f"</div>"
    )
    a, b, _ = st.columns([1, 1, 3])
    watched = int(row["id"]) in app_settings.watchlist()
    if a.button("Unwatch" if watched else "Watch", icon=":material/visibility:", key=f"w_{row['id']}", width="stretch"):
        app_settings.toggle_watch(int(row["id"]))
        st.rerun()
    if b.button("Compare", icon=":material/compare_arrows:", key=f"c_{row['id']}", width="stretch"):
        app_settings.add_to_compare(int(row["id"]))
        st.switch_page(pages.page("compare"))

    ui.kpis(
        [
            {"label": "xP next 5 GWs", "value": f"{row['pred_next5']:.1f}"},
            {"label": "Form (last 5)", "value": f"{row['form5']:.1f}"},
            {"label": "Minutes played", "value": f"{row['mins_rel']:.0%}", "help": "Of possible minutes, last 5 GWs"},
            {"label": "Chance of playing", "value": f"{row['availability']:.0%}"},
            {"label": "xGI / 90", "value": f"{row['xgi90']:.2f}"},
        ],
        key="detail",
    )
    if row.get("news"):
        st.warning(row["news"], icon=":material/medical_services:")

    try:
        summary = cache.get_element_summary(int(row["id"]))
    except FPLAPIError as exc:
        st.error(f"{exc.title}: {exc}")
        return

    left, right = st.columns([3, 2], gap="large")
    with left:
        ui.section("Season so far")
        hist = pd.DataFrame(summary.get("history", []))
        if hist.empty:
            ui.empty_state("🕒", "No matches yet", "This player hasn't featured this season.")
        else:
            hist["expected_goal_involvements"] = pd.to_numeric(hist["expected_goal_involvements"], errors="coerce")
            short = ctx.teams.set_index("id")["short_name"]
            hist["opponent"] = hist["opponent_team"].map(short).fillna("?") + hist["was_home"].map(
                {True: " (H)", False: " (a)"}
            )
            g = (
                hist.groupby("round")
                .agg(
                    points=("total_points", "sum"),
                    minutes=("minutes", "sum"),
                    xgi=("expected_goal_involvements", "sum"),
                    opponent=("opponent", " + ".join),
                )
                .reset_index()
            )
            last5 = g.tail(5)
            ui.chart(
                _history_chart(g),
                f"{len(g)} gameweeks played; last 5: {int(last5['points'].sum())} points, "
                f"{last5['xgi'].sum():.2f} xGI, {int(last5['minutes'].sum())} minutes.",
                g.rename(columns={"round": "GW", "points": "Pts", "minutes": "Min", "xgi": "xGI", "opponent": "Opp"}),
            )
    with right:
        ui.section("Upcoming fixtures")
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
            fx.style.map(lambda v: ui.fdr_cell_style(v, cb), subset=["FDR"]).format(
                {"xP": "{:.2f}", "FDR": "{:.0f}"}, na_rep="–"
            ),
            hide_index=True,
            width="stretch",
            height=330,
        )

    ui.section("Why this score?", f"contribution of each metric to the quality score ({row['quality']:.2f})")
    bd = score_breakdown(row, ctx.settings.weights)
    pal = ui.pal()
    fig = go.Figure(
        go.Bar(
            x=bd["contribution"],
            y=bd["metric"],
            orientation="h",
            marker_color=pal.series,
            customdata=bd[["raw", "normalised", "weight"]],
            hovertemplate="<b>%{y}</b><br>raw %{customdata[0]:.2f}<br>normalised %{customdata[1]:.2f}"
            "<br>weight %{customdata[2]:.0%}<extra></extra>",
        )
    )
    fig.update_layout(
        height=40 + 30 * len(bd),
        margin=dict(l=8, r=8, t=8, b=8),
        yaxis=dict(autorange="reversed", showgrid=False, tickfont=dict(color=pal.ink)),
        xaxis_title="Contribution to quality (0-1)",
    )
    top = bd.iloc[0]
    ui.chart(
        fig,
        f"Biggest driver: {top['metric']} (normalised {top['normalised']:.2f} within {row['position']}s, "
        f"weight {top['weight']:.0%}).",
        bd.round(3),
    )


# --------------------------------------------------------------------------- #
# Page
# --------------------------------------------------------------------------- #
@st.fragment
def _body(ctx: AppContext) -> None:
    with st.container(border=True):
        f = _filters(ctx.players)
    ss = st.session_state
    a, b, c = st.columns([2, 4, 1.4], vertical_alignment="bottom")
    sort_col = a.selectbox("Sort by", list(SORT_LABELS), format_func=SORT_LABELS.get, key="ex_sort")
    with b:
        st.multiselect(
            "Columns",
            ALL_COLS,
            key="ex_cols",
            format_func=lambda c: ui.player_column_config().get(c, {}).get("label") or c,
        )
    cols = [c for c in ALL_COLS if c in (ss.get("ex_cols") or DEFAULT_COLS)]
    if "name" not in cols:
        cols.insert(0, "name")
    f = ui.with_badges(f.sort_values(sort_col, ascending=False))
    c.download_button(
        "Download CSV",
        f[[x for x in cols if x not in ("badge", "photo")]].to_csv(index=False),
        "fpl_players.csv",
        "text/csv",
        icon=":material/download:",
        width="stretch",
    )
    st.caption(f"**{len(f)}** players match · select rows to open, compare or watch")
    event = st.dataframe(
        f[cols],
        hide_index=True,
        width="stretch",
        height=520,
        column_config=ui.player_column_config(),
        on_select="rerun",
        selection_mode="multi-row",
        key="explorer_table",
    )
    selected = list(event.selection.rows) if event and hasattr(event, "selection") else []
    if selected:
        ids = [int(f.iloc[i]["id"]) for i in selected]
        x, y, _ = st.columns([1.3, 1.3, 3])
        if x.button(
            f"Compare selected ({min(len(ids), app_settings.MAX_COMPARE)})",
            icon=":material/compare_arrows:",
            width="stretch",
            disabled=len(ids) < 2,
        ):
            st.session_state["compare_ids"] = ids[: app_settings.MAX_COMPARE]
            st.switch_page(pages.page("compare"))
        if y.button(f"Watch selected ({len(ids)})", icon=":material/visibility:", width="stretch"):
            for pid in ids:
                if pid not in app_settings.watchlist():
                    app_settings.toggle_watch(pid)
            st.toast(f"Watching {len(ids)} player(s).", icon=":material/visibility:")
        player_detail(f.iloc[selected[-1]], ctx)


def render() -> None:
    ctx = get_context()
    ui.page_header("Player Explorer", "Every player, every metric. Filter, sort and select rows.", ctx.gw)
    _body(ctx)
    with st.expander("How scores are built", icon=":material/help:"):
        st.markdown(SCORE_EXPLANATION)
