"""Reusable UI pieces: header band, sections, player cards, pitch, states, charts.

HTML is built from escaped strings and styled by ``ui/styles.css``; every
colour is a ``--fpl-*`` variable, so components follow light/dark mode.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from functools import cache
from html import escape
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import config as cfg
from fpl.api import FPLAPIError, GameUpdating
from fpl.data import GameweekInfo
from ui import photos, theme

log = logging.getLogger(__name__)
_CSS_PATH = Path(__file__).with_name("styles.css")


# --------------------------------------------------------------------------- #
# Theme injection
# --------------------------------------------------------------------------- #
@cache
def _stylesheet() -> str:
    return _CSS_PATH.read_text(encoding="utf-8")


def theme_mode() -> str:
    """'light' or 'dark' as reported by the browser (defaults to light)."""
    try:
        mode = st.context.theme.type
    except AttributeError:  # older Streamlit
        mode = None
    return mode if mode in theme.PALETTES else "light"


def inject_theme() -> None:
    """CSS variables for the active mode + the stylesheet + Plotly template. Once per run."""
    mode = theme_mode()
    theme.register_plotly_templates()
    theme.use_plotly_mode(mode)
    st.html(f"<style>{theme.css_variables(mode)}\n{_stylesheet()}</style>")


def pal() -> theme.Palette:
    return theme.palette(theme_mode())


# --------------------------------------------------------------------------- #
# Time
# --------------------------------------------------------------------------- #
def viewer_tz() -> ZoneInfo:
    """The browser's timezone (``st.context.timezone``), falling back to UTC."""
    try:
        name = st.context.timezone
        if name:
            return ZoneInfo(name)
    except (ZoneInfoNotFoundError, AttributeError, ValueError):
        log.info("unknown browser timezone; using UTC")
    return ZoneInfo("UTC")


def fmt_deadline(deadline: datetime | None, tz: ZoneInfo | None = None) -> str:
    """'Sat 19 Dec · 12:00' in the viewer's local time (with zone if UTC)."""
    if deadline is None:
        return "–"
    tz = tz or viewer_tz()
    local = deadline.astimezone(tz)
    suffix = " UTC" if tz.key == "UTC" else ""
    return local.strftime("%a %d %b · %H:%M") + suffix


def fmt_countdown(deadline: datetime | None, now: datetime | None = None) -> str:
    """Human countdown like ``2d 04h 13m`` (or ``passed``)."""
    if deadline is None:
        return "–"
    delta = deadline - (now or datetime.now(UTC))
    if delta.total_seconds() <= 0:
        return "passed"
    days, rem = divmod(int(delta.total_seconds()), 86400)
    hours, rem = divmod(rem, 3600)
    return f"{days}d {hours:02d}h {rem // 60:02d}m"


# --------------------------------------------------------------------------- #
# Headers & sections
# --------------------------------------------------------------------------- #
def page_header(
    title: str,
    subtitle: str = "",
    gw: GameweekInfo | None = None,
    extra_chips: Sequence[tuple[str, str]] | None = None,
    kicker: str = "FPL Assistant",
) -> None:
    """Header band with gameweek/deadline chips and a ticking countdown (client-side JS)."""
    chips = [(escape(label), escape(value)) for label, value in (extra_chips or [])]
    script = ""
    if gw is not None:
        label = f"GW{gw.next}" if gw.next else (f"GW{gw.current}" if gw.current else "Pre-season")
        chips.insert(0, ("Gameweek", label))
        if gw.next_deadline is not None:
            chips.insert(1, ("Deadline", escape(fmt_deadline(gw.next_deadline))))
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
        f'<div class="chip"><div class="l">{label}</div><div class="v{" g" if label == "Time left" else ""}">{value}</div></div>'
        for label, value in chips
    )
    st.html(
        f'<header class="hero" role="banner"><div><div class="kicker">{escape(kicker)}</div>'
        f'<h1>{escape(title)}</h1><div class="s">{escape(subtitle)}</div></div>'
        f'<div class="chips" aria-label="Gameweek status">{chip_html}</div></header>{script}',
        unsafe_allow_javascript=bool(script),
    )


def section(title: str, caption: str = "") -> None:
    """Section heading (semantic h2) with an optional caption."""
    cap = f'<span class="c">{escape(caption)}</span>' if caption else ""
    st.html(f'<div class="sec"><h2>{escape(title)}</h2>{cap}</div>')


def sub_heading(text: str) -> None:
    st.html(f'<h3 class="sub-h">{escape(text)}</h3>')


def kpis(items: Sequence[dict[str, Any]], key: str = "kpis") -> None:
    """A row of bordered metric tiles that wraps to two per line on phones.

    Each item: ``label``, ``value`` and optional ``delta``, ``help``, ``neutral`` (grey delta, no arrow).
    """
    with st.container(key=f"kpis_{key}"):
        cols = st.columns(len(items))
        for col, it in zip(cols, items, strict=True):
            neutral = it.get("neutral", True)
            col.metric(
                it["label"],
                it["value"],
                it.get("delta"),
                help=it.get("help"),
                border=True,
                delta_color="off" if neutral else "normal",
                delta_arrow="off" if neutral else "auto",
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
    """A photo URL that loads (new CDN, legacy CDN or a silhouette); see ``ui.photos``."""
    photos.resolve([photo_code])  # no-op when already known
    return photos.url(photo_code)


def badge_img(team_code: int, size: int = 16, alt: str = "") -> str:
    """Lazy-loaded club badge with explicit size (no layout shift)."""
    return (
        f'<img src="{badge_url(team_code)}" width="{size}" height="{size}" loading="lazy" '
        f'alt="{escape(alt)}" decoding="async">'
    )


def fdr_chip(label: str, fdr: float | None, colour_blind: bool = False) -> str:
    """Fixture chip coloured by difficulty, with the number printed (never colour alone)."""
    bg, fg = theme.fdr_colours(fdr, colour_blind)
    num = "" if fdr is None or pd.isna(fdr) else f"<i>{round(float(fdr))}</i>"
    return f'<span class="fx" style="background:{bg};color:{fg}" title="Difficulty {num or "-"}">{escape(label)}{num}</span>'


def status_badge(status: str, chance: float | None) -> str:
    """Text badge for availability ('' when fit)."""
    text, cls = status_text(status, chance)
    return f'<span class="st {cls}">{escape(text)}</span>' if cls else ""


def status_text(status: str, chance: float | None) -> tuple[str, str]:
    """(label, css class) for a player's availability; class '' means fit."""
    has_chance = chance is not None and not pd.isna(chance)
    if status == "i":
        return "Injured", "x"
    if status == "s":
        return "Suspended", "x"
    if status in ("u", "n"):
        return "Unavailable", "x"
    if status == "d" or (has_chance and float(chance) < 100):  # type: ignore[arg-type]
        return (f"{int(chance)}%" if has_chance else "Doubt"), "d"  # type: ignore[arg-type]
    return "Fit", ""


def ownership_chip(tag: str) -> str:
    cls = {"Differential": "diff", "Template": "temp"}.get(tag, "")
    return f'<span class="tag {cls}">{escape(tag)}</span>'


def _next_fixture_fdr(r: pd.Series) -> float | None:
    val = r.get("next_fdr")
    return None if val is None or pd.isna(val) else float(val)


def player_card(
    r: pd.Series,
    value: float,
    value_label: str = "xP",
    rank: int | None = None,
    title: str | None = None,
    why: str | None = None,
    colour_blind: bool = False,
) -> str:
    """Card: name (+badge) > xP pill > fixture chip > price · ownership, injury badge, team edge."""
    rk = f'<div class="rk" aria-hidden="true">{rank}</div>' if rank is not None else ""
    name = escape(title or r["name"])
    fixture = fdr_chip(str(r.get("next_opp", "")), _next_fixture_fdr(r), colour_blind)
    status = status_badge(r.get("status", "a"), r.get("chance_of_playing_next_round"))
    own = float(r.get("selected_by_percent", 0) or 0)
    why_html = f'<div class="why">{escape(why)}</div>' if why else ""
    label = f"<small>{escape(value_label)}</small>" if value_label else ""
    return (
        f'<div class="pcard" style="--team:{team_colour(r["team_short"])}">{rk}'
        f'<div class="ph" role="img" aria-label="" style="background-image:url(&quot;{photo_url(r["photo_code"])}&quot;)"></div>'
        f'<div class="bd"><div class="nm">{badge_img(r["team_code"], alt=r["team_short"])}'
        f'<span title="{name}">{name}</span>{status}</div>'
        f'<div class="sb">{fixture}<span>£{r["price"]:.1f} · {own:.0f}%</span></div>{why_html}</div>'
        f'<div class="xp" aria-label="{value:.1f} {escape(value_label or "points")}">{value:.1f}{label}</div></div>'
    )


def cards(
    rows: pd.DataFrame,
    col: str,
    value_label: str = "xP",
    ranked: bool = True,
    why: Iterable[str] | None = None,
    colour_blind: bool = False,
) -> None:
    """A vertical list of player cards."""
    reasons = list(why) if why is not None else [None] * len(rows)
    photos.resolve(rows["photo_code"])
    st.html(
        '<div class="pc-wrap">'
        + "".join(
            player_card(
                r, r[col], value_label, rank=i + 1 if ranked else None, why=reasons[i], colour_blind=colour_blind
            )
            for i, (_, r) in enumerate(rows.iterrows())
        )
        + "</div>"
    )


def _slot(r: pd.Series, col: str, armband: str = "") -> str:
    arm = (
        f'<div class="arm {"c" if armband == "C" else ""}" aria-label="{"Captain" if armband == "C" else "Vice-captain"}">{armband}</div>'
        if armband
        else ""
    )
    flag = ""
    if r["availability"] < 1:
        text, cls = status_text(r.get("status", "a"), r.get("chance_of_playing_next_round"))
        flag = f'<div class="flag"><span class="st {cls or "d"}" title="{escape(str(r.get("news") or ""))}">{escape(text)}</span></div>'
    return (
        f'<div class="slot">{arm}{flag}'
        f'<div class="ph" role="img" aria-label="" style="background-image:url(&quot;{photo_url(r["photo_code"])}&quot;)"></div>'
        f'<div class="plate" title="{escape(r["name"])}">{escape(r["name"])}</div>'
        f'<div class="meta"><span>{escape(str(r["next_opp"]))}</span><b>{r[col]:.1f}</b></div></div>'
    )


def pitch(squad: pd.DataFrame, xi: list[int], bench: list[int], captain: int, vice: int, col: str) -> None:
    """Starting XI on a pitch with the ordered bench underneath (scales down on phones)."""
    by_id = squad.set_index("id", drop=False)
    photos.resolve(squad["photo_code"])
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
    st.html(
        f'<div class="pitch" role="group" aria-label="Starting eleven">{"".join(rows)}</div>'
        f'<div class="bench" role="group" aria-label="Bench in order">{bench_html}</div>'
    )


# --------------------------------------------------------------------------- #
# States
# --------------------------------------------------------------------------- #
def empty_state(icon: str, title: str, body: str = "") -> None:
    """Designed empty state (icon is an emoji/char used decoratively, title says it in words)."""
    st.html(
        f'<div class="empty"><div class="ico" aria-hidden="true">{escape(icon)}</div>'
        f'<div class="t">{escape(title)}</div><div class="d">{escape(body)}</div></div>'
    )


SKELETON_HTML = (
    '<div class="skel" aria-busy="true" aria-label="Loading">'
    '<div class="b hero"></div><div class="b"></div><div class="b"></div><div class="b"></div><div class="b"></div>'
    '<div class="b tall"></div><div class="b tall"></div></div>'
)


def error_state(exc: FPLAPIError, key: str = "retry") -> bool:
    """Friendly API error panel with a retry button. Returns True if retry was pressed."""
    if isinstance(exc, GameUpdating):
        empty_state(
            "⏳",
            "The game is being updated",
            "FPL is processing the latest gameweek - scores, prices and fixtures are briefly unavailable. "
            "This usually takes a few minutes around deadlines and after the last match.",
        )
    else:
        empty_state("⚠", exc.title, str(exc))
    if exc.retryable:
        _, mid, _ = st.columns([2, 1, 2])
        return mid.button("Try again", key=key, icon=":material/refresh:", width="stretch")
    return False


# --------------------------------------------------------------------------- #
# Charts with text alternatives
# --------------------------------------------------------------------------- #
def chart(fig: go.Figure, summary: str, table: pd.DataFrame | None = None, key: str | None = None) -> None:
    """Plotly chart in a bordered card + a one-sentence summary + an optional data table toggle."""
    with st.container(border=True):
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False}, key=key)
        st.caption(summary)
        if table is not None and not table.empty:
            with st.expander("Show data", icon=":material/table:"):
                st.dataframe(table, hide_index=True, width="stretch")


# --------------------------------------------------------------------------- #
# Tables
# --------------------------------------------------------------------------- #
def fdr_cell_style(value: float | None, colour_blind: bool = False) -> str:
    """CSS for a pandas Styler cell coloured by (adjusted) FDR."""
    bg, fg = theme.fdr_colours(value, colour_blind)
    return f"background-color:{bg};color:{fg}"


def player_column_config() -> dict:
    """Shared st.dataframe column configuration (formats, tooltips, pinned name)."""
    cc = st.column_config
    accent = pal().series
    return {
        "photo": cc.ImageColumn("", width="small", help="Player photo"),
        "badge": cc.ImageColumn("Club", width="small", help="Club badge"),
        "name": cc.TextColumn("Player", pinned=True),
        "team_short": cc.TextColumn("Team"),
        "position": cc.TextColumn("Pos"),
        "status_label": cc.TextColumn("Status", help="Availability next GW: Fit, a % chance, Injured, Suspended…"),
        "price": cc.NumberColumn("£m", format="%.1f"),
        "pred_next": cc.NumberColumn("xP next", format="%.2f", help="Predicted points next GW."),
        "pred_next5": cc.NumberColumn("xP 5GW", format="%.1f", help="Predicted points over the next 5 GWs."),
        "quality": cc.ProgressColumn(
            "Quality",
            min_value=0,
            max_value=1,
            format="%.2f",
            color=accent,
            help="Weighted 0-1 score of the player's metrics within position.",
        ),
        "form5": cc.NumberColumn("Form", format="%.1f", help="Avg points over last 5 appearances."),
        "mins_rel": cc.ProgressColumn(
            "Mins %",
            min_value=0,
            max_value=1,
            format="percent",
            color=accent,
            help="Share of possible minutes played over last 5 GWs.",
        ),
        "availability": cc.ProgressColumn(
            "Avail", min_value=0, max_value=1, format="percent", color=accent, help="Chance of playing next GW."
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
        "news": cc.TextColumn("News"),
        "why": cc.TextColumn("Why", help="The main reasons behind the prediction."),
    }


def with_badges(df: pd.DataFrame) -> pd.DataFrame:
    """Add ``photo`` and ``badge`` (image urls) and ``status_label`` (text) columns."""
    df = df.copy()
    photos.resolve(df["photo_code"])
    df["photo"] = [photos.url(c) for c in df["photo_code"]]
    df["badge"] = (
        cfg.BADGE_URL.split("{code}")[0] + df["team_code"].astype(int).astype(str) + cfg.BADGE_URL.split("{code}")[1]
    )
    df["status_label"] = [
        status_text(s, c)[0] for s, c in zip(df["status"], df["chance_of_playing_next_round"], strict=True)
    ]
    return df
