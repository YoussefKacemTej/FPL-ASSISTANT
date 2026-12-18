"""Mini-league: rivals' ownership of your players, effective ownership and differentials."""

from __future__ import annotations

import streamlit as st

from appkit import cache
from appkit import settings as app_settings
from appkit.context import get_context
from appkit.team import load_my_team
from fpl import league
from fpl.api import FPLAPIError, NotFound
from ui import components as ui
from views.onboarding import render_onboarding


def render() -> None:
    ctx = get_context()
    ui.page_header("Mini-league", "Who owns what in your league, and where you can gain or lose ground", ctx.gw)
    if app_settings.team_id() is None:
        render_onboarding()
        return
    team = load_my_team(ctx)
    if team is None:
        return

    classic = [lg for lg in team.entry.get("leagues", {}).get("classic", []) if lg.get("league_type") == "x"]
    options = {lg["id"]: lg["name"] for lg in classic}
    with st.container(border=True):
        a, b, c = st.columns([3, 1.2, 1], vertical_alignment="bottom")
        choice = a.selectbox(
            "Your private classic leagues",
            list(options),
            format_func=options.get,
            index=None,
            placeholder="Pick a league…" if options else "No private leagues found",
        )
        manual = b.text_input("…or league ID", placeholder="e.g. 314")
        limit = c.number_input("Rivals", 5, 50, 20, 5, help="Top N of the league (one request each, cached 1 h).")
    league_id = int(manual) if manual.strip().isdigit() else choice
    if league_id is None:
        ui.empty_state("🏆", "Choose a league", "Pick one of your private leagues or type a classic league ID.")
        return

    try:
        standings = cache.get_league(int(league_id))
    except NotFound:
        ui.empty_state("🔎", "League not found", f"No classic league with ID {league_id}.")
        return
    except FPLAPIError as exc:
        ui.error_state(exc, key="league_retry")
        return
    rivals = league.rivals(standings, team.team_id, int(limit))
    if rivals.empty:
        ui.empty_state("👥", "No rivals yet", "This league has no other managers.")
        return
    picks = cache.get_many_picks(tuple(int(x) for x in rivals["entry"]), int(team.picks_gw))
    own = league.ownership(picks)
    df = league.compare(team.squad["id"].tolist(), team.captain_id, own, ctx.players)
    n = own.attrs.get("managers", len(rivals))

    name = standings.get("league", {}).get("name", f"League {league_id}")
    mine = df[df["mine"]]
    ui.kpis(
        [
            {"label": "League", "value": name[:28]},
            {
                "label": "Rivals analysed",
                "value": str(n),
                "help": f"GW{team.picks_gw} picks (public after the deadline)",
            },
            {
                "label": "Your differentials",
                "value": str(int((mine["owned_pct"] < 25).sum())),
                "help": "Your players owned by under 25% of these rivals.",
            },
            {
                "label": "Threats",
                "value": str(int((~df["mine"] & (df["eo"] >= 40)).sum())),
                "help": "Players you don't own with 40%+ effective ownership.",
            },
        ],
        key="league",
    )

    cfg_cols = ui.player_column_config() | {
        "owned_pct": st.column_config.ProgressColumn(
            "League own %", min_value=0, max_value=100, format="%.0f%%", color=ui.pal().series
        ),
        "eo": st.column_config.NumberColumn(
            "League EO %", format="%.0f", help="Effective ownership: captains count double, bench zero."
        ),
        "captain_pct": st.column_config.NumberColumn("Captained %", format="%.0f"),
        "swing": st.column_config.NumberColumn(
            "Your swing",
            format="%+.0f",
            help="Your EO minus the league's: share of his points you gain (+) or lose (-).",
        ),
        "xp_swing": st.column_config.NumberColumn(
            "xP swing", format="%+.2f", help="Expected points you gain/lose vs the average rival next GW."
        ),
        "label": st.column_config.TextColumn("Type"),
    }
    left, right = st.columns(2, gap="large")
    with left:
        ui.section("Your squad vs the league", "differentials gain you ground when they return")
        st.dataframe(
            mine.sort_values("xp_swing", ascending=False)[
                ["name", "team_short", "position", "pred_next", "owned_pct", "eo", "swing", "xp_swing", "label"]
            ],
            hide_index=True,
            width="stretch",
            column_config=cfg_cols,
        )
    with right:
        ui.section("Threats you don't own", "high league EO: they cost you when they return")
        threats = df[~df["mine"] & (df["eo"] > 0)].sort_values("xp_swing").head(15)
        st.dataframe(
            threats[["name", "team_short", "position", "pred_next", "owned_pct", "eo", "captain_pct", "xp_swing"]],
            hide_index=True,
            width="stretch",
            column_config=cfg_cols,
        )
    total = float(mine["xp_swing"].sum() + threats["xp_swing"].sum())
    st.caption(
        f"Projected next-GW swing vs the average of these {n} rivals: {total:+.1f} xP "
        "(positive = you're expected to gain ground). Based on their last public picks."
    )
    ui.section("Standings", f"top {len(rivals)} rivals")
    st.dataframe(
        rivals.rename(columns={"entry_name": "Team", "player_name": "Manager", "rank": "Rank", "total": "Points"}).drop(
            columns=["entry"]
        ),
        hide_index=True,
        width="stretch",
    )
