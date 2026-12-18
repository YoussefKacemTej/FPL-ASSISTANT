"""Display helpers: theme CSS, hero header, player cards, pitch, chart template."""

from __future__ import annotations

from datetime import UTC, datetime
from html import escape

import pandas as pd
import plotly.graph_objects as go
import plotly.io as pio
import streamlit as st

import config as cfg

# --------------------------------------------------------------------------- #
# Design tokens (one place for every colour the UI and charts use)
# --------------------------------------------------------------------------- #
INK = "#191919"  # primary text
INK_2 = "#666666"  # secondary text: axis ticks, legends, captions
GRID = "#e7e7e7"  # hairline gridlines
AXIS = "#c2c2c2"  # baselines
SURFACE = "#ffffff"  # chart / card surface
SERIES_1 = cfg.FPL_PURPLE  # the one series colour (brand purple)
MUTED = "#9a9a9a"  # comparison / context series
FONT = "Inter, system-ui, -apple-system, 'Segoe UI', sans-serif"


def register_plotly_template() -> None:
    """A quiet Plotly template: hairline grid, secondary-ink axes, brand series."""
    tpl = go.layout.Template()
    tpl.layout = go.Layout(
        font=dict(family=FONT, size=13, color=INK),
        paper_bgcolor=SURFACE,
        plot_bgcolor=SURFACE,
        colorway=[SERIES_1, MUTED, "#257de0"],
        title=dict(font=dict(size=15, color=INK), x=0, xanchor="left", pad=dict(l=4)),
        xaxis=dict(
            gridcolor=GRID,
            linecolor=AXIS,
            zeroline=False,
            ticks="",
            tickfont=dict(color=INK_2),
            title=dict(font=dict(color=INK_2, size=12)),
        ),
        yaxis=dict(
            gridcolor=GRID,
            linecolor=AXIS,
            zeroline=False,
            ticks="",
            tickfont=dict(color=INK_2),
            title=dict(font=dict(color=INK_2, size=12)),
        ),
        legend=dict(
            font=dict(color=INK_2, size=12),
            orientation="h",
            y=1.02,
            yanchor="bottom",
            x=0,
            xanchor="left",
            bgcolor="rgba(0,0,0,0)",
        ),
        hoverlabel=dict(bgcolor="#ffffff", bordercolor=GRID, font=dict(family=FONT, color=INK, size=12)),
        margin=dict(l=8, r=8, t=40, b=8),
        bargap=0.35,
    )
    tpl.data.bar = [go.Bar(marker=dict(line=dict(width=0), cornerradius=4))]
    tpl.data.scatter = [go.Scatter(line=dict(width=2), marker=dict(size=9, line=dict(width=2, color=SURFACE)))]
    pio.templates["fpl"] = tpl
    pio.templates.default = "fpl"


# --------------------------------------------------------------------------- #
# Global CSS
# --------------------------------------------------------------------------- #
_CSS = f"""
<style>
.block-container {{ padding-top: 4.2rem; padding-bottom: 3rem; max-width: 1500px; }}
h1, h2, h3 {{ letter-spacing: -0.01em; }}

/* Hero header */
.hero {{
  position: relative; overflow: hidden; border-radius: 18px; padding: 22px 28px; margin-bottom: 18px;
  color: #fff; background: linear-gradient(115deg, #2a0030 0%, {cfg.FPL_PURPLE} 45%, #6b1476 100%);
  display: flex; justify-content: space-between; align-items: center; gap: 24px; flex-wrap: wrap;
}}
.hero::after {{
  content: ""; position: absolute; right: -60px; top: -40px; width: 260px; height: 260px;
  background: radial-gradient(circle, rgba(0,255,133,.22) 0%, rgba(0,255,133,0) 65%);
}}
.hero .t {{ font-size: 1.9rem; font-weight: 800; line-height: 1.1; margin: 0; color: #fff; }}
.hero .s {{ color: rgba(255,255,255,.72); font-size: .95rem; margin-top: 6px; }}
.hero .chips {{ display: flex; gap: 10px; flex-wrap: wrap; position: relative; z-index: 1; }}
.chip {{
  background: rgba(255,255,255,.10); border: 1px solid rgba(255,255,255,.16); border-radius: 12px;
  padding: 8px 14px; min-width: 110px;
}}
.chip .l {{ font-size: .68rem; text-transform: uppercase; letter-spacing: .08em; color: rgba(255,255,255,.65); }}
.chip .v {{ font-size: 1.15rem; font-weight: 700; color: #fff; margin-top: 2px; }}
.chip .v.g {{ color: {cfg.FPL_GREEN}; font-variant-numeric: tabular-nums; }}

/* Section titles */
.sec {{ display:flex; align-items:baseline; gap:10px; margin: 18px 0 8px; }}
.sec .bar {{ width: 4px; height: 18px; border-radius: 2px; background: {cfg.FPL_GREEN}; align-self:center; }}
.sec .h {{ font-size: 1.12rem; font-weight: 700; color: {INK}; }}
.sec .c {{ font-size: .85rem; color: {INK_2}; }}

/* Metric tiles */
div[data-testid="stMetric"] {{ background: #fff; }}
div[data-testid="stMetricLabel"] p {{
  font-size: .72rem !important; text-transform: uppercase; letter-spacing: .07em; color: {INK_2} !important;
}}

/* Player cards */
.pcard {{
  display: flex; align-items: center; gap: 8px; background: #fff; border: 1px solid #ece7ef;
  border-radius: 12px; padding: 8px 10px; margin-bottom: 8px;
  box-shadow: inset 4px 0 0 var(--team, #888);
}}
.pcard .rk {{ width: 12px; text-align: center; font-weight: 700; color: {INK_2}; font-size: .8rem; }}
.pcard .ph {{ width: 36px; height: 36px; border-radius: 50%; flex: none; background-color: #f3eef5;
              background-size: cover; background-position: top center; }}
.pcard .bd {{ flex: 1; min-width: 0; }}
.pcard .nm {{ font-weight: 650; font-size: .88rem; color: {INK}; white-space: nowrap; overflow: hidden;
              text-overflow: ellipsis; display:flex; align-items:center; gap:6px; }}
.pcard .nm img {{ width: 16px; height: 16px; }}
.pcard .sb {{ font-size: .76rem; color: {INK_2}; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.xp {{ background: {cfg.FPL_PURPLE}; color: {cfg.FPL_GREEN}; border-radius: 999px; padding: 3px 9px; flex: none;
       font-weight: 700; font-size: .82rem; white-space: nowrap; font-variant-numeric: tabular-nums; }}
.xp small {{ color: rgba(255,255,255,.7); font-weight: 500; margin-left: 3px; }}
.tag {{ display:inline-block; font-size:.68rem; padding:1px 7px; border-radius:999px; background:#f3eef5;
        color:{cfg.FPL_PURPLE}; font-weight:600; }}
.tag.diff {{ background:#e3fff1; color:#006c10; }}
.tag.temp {{ background:#ffe9f0; color:#a0003a; }}

/* Pitch */
.pitch, .bench {{ max-width: 980px; margin-left: auto; margin-right: auto; }}
.pitch {{
  border-radius: 18px; padding: 18px 10px 8px; position: relative;
  background: repeating-linear-gradient(180deg, #1b8a4a 0 56px, #1f9552 56px 112px);
  box-shadow: inset 0 0 0 2px rgba(255,255,255,.25);
}}
.pitch::before {{ content:""; position:absolute; left:50%; top:0; width:160px; height:60px; transform:translateX(-50%);
  border:2px solid rgba(255,255,255,.25); border-top:none; border-radius:0 0 10px 10px; }}
.pitch .row {{ display:flex; justify-content:space-evenly; margin-bottom: 14px; position: relative; }}
.slot {{ width: 112px; text-align:center; position: relative; }}
.slot .ph {{ width: 60px; height: 76px; margin: 0 auto; background-size: contain; background-repeat: no-repeat;
              background-position: bottom center; filter: drop-shadow(0 4px 6px rgba(0,0,0,.25));
              border-radius: 8px 8px 0 0; background-color: rgba(255,255,255,.12); }}
.slot .plate {{ background:#fff; border-radius: 8px 8px 0 0; padding: 3px 4px; font-weight: 700; font-size: .78rem;
                color:{INK}; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }}
.slot .meta {{ background:{cfg.FPL_PURPLE}; color:#fff; border-radius: 0 0 8px 8px; padding: 2px 4px; font-size:.72rem;
               display:flex; justify-content:space-between; gap:4px; }}
.slot .meta b {{ color:{cfg.FPL_GREEN}; font-variant-numeric: tabular-nums; }}
.slot .arm {{ position:absolute; top:-2px; right:18px; width:22px; height:22px; border-radius:50%; font-size:.72rem;
              font-weight:800; display:flex; align-items:center; justify-content:center;
              background:{INK}; color:#fff; box-shadow:0 0 0 2px #fff; }}
.slot .arm.c {{ background:{cfg.FPL_GREEN}; color:{cfg.FPL_PURPLE}; }}
.slot .flag {{ position:absolute; top:-2px; left:18px; font-size:.9rem; }}
.bench {{ margin-top:10px; background:#e9f3ed; border-radius: 14px; padding: 12px 8px 4px;
          display:flex; justify-content:space-evenly; }}
.bench .lbl {{ font-size:.68rem; text-transform:uppercase; letter-spacing:.08em; color:#2d6b45; font-weight:700;
               margin-bottom:4px; }}

/* Sidebar brand */
.brand {{ display:flex; align-items:center; gap:10px; margin: 0 0 6px; }}
.brand .logo {{ width:36px; height:36px; border-radius:10px; background:{cfg.FPL_GREEN}; color:{cfg.FPL_PURPLE};
                display:flex; align-items:center; justify-content:center; font-weight:900; font-size:1.05rem; }}
.brand .nm {{ font-weight:800; font-size:1.05rem; color:#fff; line-height:1.1; }}
.brand .sb {{ font-size:.72rem; color:rgba(255,255,255,.6); }}
</style>
"""


def inject_css() -> None:
    """Global CSS + Plotly template. Call once per run (from app.py)."""
    st.html(_CSS)
    register_plotly_template()


# --------------------------------------------------------------------------- #
# Headers
# --------------------------------------------------------------------------- #
def fmt_countdown(deadline: datetime | None) -> str:
    """Human countdown like ``2d 04h 13m`` (or ``passed``)."""
    if deadline is None:
        return "–"
    delta = deadline - datetime.now(UTC)
    if delta.total_seconds() <= 0:
        return "passed"
    days, rem = divmod(int(delta.total_seconds()), 86400)
    hours, rem = divmod(rem, 3600)
    return f"{days}d {hours:02d}h {rem // 60:02d}m"


def page_header(title: str, subtitle: str = "", gw=None, extra_chips: list[tuple[str, str]] | None = None) -> None:
    """Purple hero banner with gameweek chips and a live, ticking deadline countdown."""
    chips = list(extra_chips or [])
    script = ""
    if gw is not None:
        chips.insert(
            0, ("Gameweek", f"GW{gw.next}" if gw.next else (f"GW{gw.current}" if gw.current else "Pre-season"))
        )
        if gw.next_deadline is not None:
            local = gw.next_deadline.strftime("%a %d %b · %H:%M UTC")
            chips.insert(1, ("Deadline", local))
            chips.insert(2, ("Time left", f'<span id="fpl-cd">{fmt_countdown(gw.next_deadline)}</span>'))
            script = f"""
            <script>
              (function() {{
                const end = new Date("{gw.next_deadline.isoformat()}").getTime();
                if (window.__fplCd) clearInterval(window.__fplCd);
                function tick() {{
                  const el = document.getElementById('fpl-cd'); if (!el) return;
                  let s = Math.floor((end - Date.now()) / 1000);
                  if (s <= 0) {{ el.textContent = 'passed'; return; }}
                  const d = Math.floor(s/86400); s %= 86400; const h = Math.floor(s/3600); s %= 3600;
                  const m = Math.floor(s/60); s %= 60;
                  el.textContent = `${{d}}d ${{String(h).padStart(2,'0')}}h ${{String(m).padStart(2,'0')}}m ${{String(s).padStart(2,'0')}}s`;
                }}
                tick(); window.__fplCd = setInterval(tick, 1000);
              }})();
            </script>"""
    chip_html = "".join(
        f'<div class="chip"><div class="l">{escape(label)}</div>'
        f'<div class="v{" g" if label == "Time left" else ""}">{value}</div></div>'
        for label, value in chips
    )
    st.html(
        f'<div class="hero"><div><div class="t">{escape(title)}</div><div class="s">{escape(subtitle)}</div></div>'
        f'<div class="chips">{chip_html}</div></div>{script}',
        unsafe_allow_javascript=bool(script),
    )


def section(title: str, caption: str = "") -> None:
    """Section title with a small green accent bar."""
    st.html(
        f'<div class="sec"><span class="bar"></span><span class="h">{escape(title)}</span>'
        f'<span class="c">{escape(caption)}</span></div>'
    )


# --------------------------------------------------------------------------- #
# Player visuals
# --------------------------------------------------------------------------- #
def team_colour(short_name: str) -> str:
    """Primary club colour for a team short name (grey if unknown)."""
    return cfg.TEAM_COLOURS.get(short_name, "#888888")


def badge_url(team_code: int) -> str:
    return cfg.BADGE_URL.format(code=int(team_code))


def photo_url(photo_code: str) -> str:
    return cfg.PHOTO_URL.format(code=photo_code)


def ownership_chip(tag: str) -> str:
    cls = {"Differential": "diff", "Template": "temp"}.get(tag, "")
    return f'<span class="tag {cls}">{escape(tag)}</span>'


def player_card(
    r: pd.Series,
    value: float,
    value_label: str = "xP",
    sub: str | None = None,
    rank: int | None = None,
    title: str | None = None,
) -> str:
    """Compact card: rank, headshot, name + badge, sub-line, xP pill. Returns HTML."""
    sub = sub if sub is not None else f"£{r['price']:.1f} · {escape(r['next_opp'])}"
    rk = f'<div class="rk">{rank}</div>' if rank is not None else ""
    name = escape(title or r["name"])
    return (
        f'<div class="pcard" style="--team:{team_colour(r["team_short"])}">{rk}'
        f'<div class="ph" style="background-image:url({photo_url(r["photo_code"])})"></div>'
        f'<div class="bd"><div class="nm"><img src="{badge_url(r["team_code"])}" alt="">{name}</div>'
        f'<div class="sb">{sub}</div></div>'
        f'<div class="xp">{value:.1f}{f"<small>{escape(value_label)}</small>" if value_label else ""}</div></div>'
    )


def cards(rows: pd.DataFrame, col: str, value_label: str = "", ranked: bool = True) -> None:
    """Render a vertical list of player cards."""
    st.html(
        "".join(
            player_card(r, r[col], value_label, rank=i + 1 if ranked else None)
            for i, (_, r) in enumerate(rows.iterrows())
        )
    )


def _slot(r: pd.Series, col: str, armband: str = "") -> str:
    arm = f'<div class="arm {"c" if armband == "C" else ""}">{armband}</div>' if armband else ""
    flag = ""
    if r["availability"] < 1:
        flag = f'<div class="flag" title="{escape(str(r.get("news") or ""))}">{"🟡" if r["availability"] >= 0.5 else "🔴"}</div>'
    return (
        f'<div class="slot">{arm}{flag}<div class="ph" style="background-image:url({photo_url(r["photo_code"])})"></div>'
        f'<div class="plate">{escape(r["name"])}</div>'
        f'<div class="meta"><span>{escape(r["next_opp"])}</span><b>{r[col]:.1f}</b></div></div>'
    )


def pitch(squad: pd.DataFrame, xi: list[int], bench: list[int], captain: int, vice: int, col: str) -> None:
    """Render a starting XI on a pitch, with the ordered bench underneath."""
    by_id = squad.set_index("id", drop=False)
    rows = []
    for pos in cfg.POSITIONS:
        line = squad[squad["id"].isin(xi) & (squad["position"] == pos)].sort_values(col, ascending=False)
        rows.append(
            '<div class="row">'
            + "".join(
                _slot(r, col, "C" if r["id"] == captain else "V" if r["id"] == vice else "") for _, r in line.iterrows()
            )
            + "</div>"
        )
    bench_html = "".join(
        f'<div><div class="lbl">{"GK" if i == 0 and by_id.loc[pid, "position"] == "GK" else f"Sub {i}"}</div>'
        f"{_slot(by_id.loc[pid], col)}</div>"
        for i, pid in enumerate(bench)
    )
    st.html(f'<div class="pitch">{"".join(rows)}</div><div class="bench">{bench_html}</div>')


# --------------------------------------------------------------------------- #
# Tables
# --------------------------------------------------------------------------- #
def fdr_cell_style(value: float | None) -> str:
    """CSS for a pandas Styler cell coloured by (adjusted) FDR."""
    if value is None or pd.isna(value):
        return "background-color:#ececec;color:#555"
    level = int(min(5, max(1, round(value))))
    return f"background-color:{cfg.FDR_COLOURS[level]};color:{cfg.FDR_TEXT_COLOURS[level]}"


def status_icon(status: str, chance: float | None) -> str:
    """Emoji for availability status."""
    if status == "a" and (chance is None or pd.isna(chance) or chance >= 100):
        return "🟢"
    if status == "d" or (chance is not None and not pd.isna(chance) and chance >= 50):
        return "🟡"
    return "🔴"


def player_column_config() -> dict:
    """Shared st.dataframe column configuration (formats + tooltips)."""
    cc = st.column_config
    return {
        "badge": cc.ImageColumn("", width="small"),
        "name": cc.TextColumn("Player"),
        "team_short": cc.TextColumn("Team"),
        "position": cc.TextColumn("Pos"),
        "price": cc.NumberColumn("£m", format="%.1f"),
        "pred_next": cc.NumberColumn(
            "xP next", format="%.2f", help="Predicted points next GW (see 'How scores are built')."
        ),
        "pred_next5": cc.NumberColumn("xP 5GW", format="%.1f", help="Predicted points over the next 5 GWs."),
        "quality": cc.ProgressColumn(
            "Quality",
            min_value=0,
            max_value=1,
            format="%.2f",
            color="#37003c",
            help="Weighted 0-1 score of the player's metrics within position.",
        ),
        "form5": cc.NumberColumn("Form", format="%.1f", help="Avg points over last 5 appearances."),
        "mins_rel": cc.ProgressColumn(
            "Mins %",
            min_value=0,
            max_value=1,
            format="percent",
            color="#37003c",
            help="Share of possible minutes played over last 5 GWs.",
        ),
        "availability": cc.ProgressColumn(
            "Avail", min_value=0, max_value=1, format="percent", color="#37003c", help="Chance of playing next GW."
        ),
        "xg90": cc.NumberColumn("xG/90", format="%.2f"),
        "xa90": cc.NumberColumn("xA/90", format="%.2f"),
        "xgi90": cc.NumberColumn("xGI/90", format="%.2f"),
        "xgc90": cc.NumberColumn("xGC/90", format="%.2f"),
        "cs_rate": cc.NumberColumn("CS rate", format="%.2f"),
        "saves90": cc.NumberColumn("Saves/90", format="%.2f"),
        "dc90": cc.NumberColumn("DefCon/90", format="%.1f"),
        "bps90": cc.NumberColumn("BPS/90", format="%.1f"),
        "bonus90": cc.NumberColumn("Bonus/90", format="%.2f"),
        "ict90": cc.NumberColumn("ICT/90", format="%.1f"),
        "ep_next": cc.NumberColumn("FPL ep", format="%.1f", help="FPL's official ep_next."),
        "fdr3": cc.NumberColumn("FDR 3", format="%.2f", help="Avg home/away-adjusted FDR next 3 GWs."),
        "fdr5": cc.NumberColumn("FDR 5", format="%.2f", help="Avg home/away-adjusted FDR next 5 GWs."),
        "pts_per_m": cc.NumberColumn("Pts/£m", format="%.1f"),
        "pred_per_m": cc.NumberColumn("xP5/£m", format="%.2f"),
        "selected_by_percent": cc.NumberColumn("Own %", format="%.1f"),
        "ownership_tag": cc.TextColumn("Ownership"),
        "price_momentum": cc.TextColumn("Price", help="Based on net transfers this GW."),
        "net_transfers": cc.NumberColumn("Net tx", format="compact"),
        "next_opp": cc.TextColumn("Next"),
        "next5_str": cc.TextColumn("Next 5"),
        "total_points": cc.NumberColumn("Pts", format="%d"),
        "status_icon": cc.TextColumn("", width="small"),
        "news": cc.TextColumn("News"),
    }


def with_badges(df: pd.DataFrame) -> pd.DataFrame:
    """Add a ``badge`` image-url column and a ``status_icon`` column."""
    df = df.copy()
    df["badge"] = df["team_code"].apply(badge_url)
    df["status_icon"] = [status_icon(s, c) for s, c in zip(df["status"], df["chance_of_playing_next_round"])]
    return df
