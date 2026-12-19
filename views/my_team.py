"""My Team: squad scores, weak spots, best XI, captaincy and bench order."""

from __future__ import annotations

import pandas as pd
import streamlit as st

import config as cfg
from appkit import pages
from appkit.context import get_context
from appkit.team import load_my_team
from fpl import explain
from fpl.optimizer import best_xi
from fpl.types import Horizon
from ui import components as ui
from views.onboarding import render_onboarding

# Material icons + words: state is never conveyed by an icon or colour alone.
FLAG_ICONS = {
    "injured": ":material/personal_injury:",
    "suspended": ":material/block:",
    "unavailable": ":material/do_not_disturb_on:",
    "doubtful": ":material/help:",
    "blank": ":material/event_busy:",
    "fixtures": ":material/terrain:",
    "form": ":material/trending_down:",
    "rotation": ":material/autorenew:",
    "double": ":material/event_repeat:",
}
PROBLEM_FLAGS = {"injured", "suspended", "unavailable", "doubtful", "blank", "fixtures", "form", "rotation"}


def weak_spot_flags(row: pd.Series) -> list[tuple[str, str]]:
    """(kind, text) reasons a player might need replacing."""
    flags: list[tuple[str, str]] = []
    chance = row["chance_of_playing_next_round"]
    if row["status"] in ("i", "s", "u", "n") or row["availability"] == 0:
        kind = {"i": "injured", "s": "suspended"}.get(row["status"], "unavailable")
        flags.append((kind, kind.capitalize()))
    elif row["status"] == "d" or (pd.notna(chance) and chance < cfg.FLAG_DOUBTFUL_CHANCE):
        flags.append(("doubtful", f"Doubtful ({0 if pd.isna(chance) else int(chance)}%)"))
    if row["blank_next"]:
        flags.append(("blank", "Blank GW"))
    elif pd.notna(row["fdr3"]) and row["fdr3"] >= cfg.FLAG_BAD_FIXTURE_FDR:
        flags.append(("fixtures", f"Tough fixtures ({row['fdr3']:.1f})"))
    if row["form5"] < cfg.FLAG_LOW_FORM and row["apps5"] >= 2:
        flags.append(("form", f"Low form ({row['form5']:.1f})"))
    if row["mins_rel"] < cfg.FLAG_ROTATION:
        flags.append(("rotation", f"Rotation risk ({row['mins_rel']:.0%})"))
    if row["double_next"]:
        flags.append(("double", "Double GW"))
    return flags


def flags_text(flags: list[tuple[str, str]]) -> str:
    return " · ".join(text for _, text in flags)


def render() -> None:
    ctx = get_context()
    team = load_my_team(ctx, quiet=True) if ctx.gw.current else None
    if team is None:
        ui.page_header("My Team", "Your squad, best XI, captaincy and weak spots", ctx.gw)
        from appkit import settings as app_settings

        if app_settings.team_id() is None:
            render_onboarding()
        else:
            load_my_team(ctx)  # draws the right empty/error state
        return

    squad = team.squad.copy()
    e = team.entry
    ui.page_header(
        e.get("name", "My Team"),
        f"{team.manager} · squad as of the GW{team.picks_gw} deadline"
        + (f" · chip played: {team.active_chip}" if team.active_chip else ""),
        ctx.gw,
        kicker="My Team",
    )
    ui.kpis(
        [
            {"label": "Overall rank", "value": f"{e.get('summary_overall_rank') or 0:,}"},
            {"label": "Total points", "value": f"{e.get('summary_overall_points', 0):,}"},
            {"label": "Bank", "value": f"£{team.bank:.1f}m"},
            {
                "label": "Squad value",
                "value": f"£{team.value:.1f}m",
                "help": "Current prices + bank (selling prices may be lower).",
            },
            {
                "label": "Free transfers",
                "value": str(team.free_transfers_est),
                "help": "Replayed from your transfer history; one-off FPL top-ups aren't visible.",
            },
        ],
        key="team",
    )

    head, ctrl = st.columns([3, 1], vertical_alignment="bottom")
    with ctrl:
        label = st.segmented_control(
            "Optimise for",
            [h.label for h in Horizon],
            default=Horizon.NEXT_GW.label,
            key="team_horizon",
            label_visibility="collapsed",
        )
    horizon = Horizon.from_label(label)
    col = horizon.column
    lineup = best_xi(squad, col)
    by_id = squad.set_index("id")
    cap, vice = by_id.loc[lineup.captain], by_id.loc[lineup.vice]
    with head:
        ui.section(f"Suggested XI · {lineup.formation}", f"{lineup.xi_points:.1f} xP incl. captain · {horizon.short}")

    left, right = st.columns([3, 2], gap="large")
    with left:
        ui.pitch(squad, lineup.xi, lineup.bench, lineup.captain, lineup.vice, col)
    with right:
        ui.section("Armband")
        st.success(
            f"**Captain: {cap['name']}**, {cap['pred_next']:.1f} xP next GW ({cap['next_opp']}). "
            f"{explain.because(cap, 2)}",
            icon=":material/stars:",
        )
        st.info(
            f"**Vice: {vice['name']}**, {vice['pred_next']:.1f} xP ({vice['next_opp']})", icon=":material/star_half:"
        )
        current_cap = squad.loc[squad["is_captain"], "name"]
        if not current_cap.empty and current_cap.iloc[0] != cap["name"]:
            st.caption(f"Your captain at the last deadline: {current_cap.iloc[0]}")

        ui.section("Weak spots")
        flags = {int(r["id"]): weak_spot_flags(r) for _, r in squad.iterrows()}
        weak = squad[[any(k in PROBLEM_FLAGS for k, _ in flags[int(i)]) for i in squad["id"]]]
        if weak.empty:
            st.success("No obvious weak spots. Nice squad!", icon=":material/check_circle:")
        else:
            with st.container(border=True):
                for _, r in weak.sort_values(col).iterrows():
                    items = "  ".join(f"{FLAG_ICONS[k]} {t}" for k, t in flags[int(r["id"])])
                    st.markdown(f"**{r['name']}** · {r['team_short']} {r['position']}  \n{items}")
            pages.link("transfers", "Find replacements")

    ui.section("Full squad")
    squad["role"] = squad["id"].map(
        lambda i: (
            "Captain" if i == lineup.captain else "Vice" if i == lineup.vice else "XI" if i in lineup.xi else "Bench"
        )
    )
    squad["flags"] = [flags_text(flags[int(i)]) for i in squad["id"]]
    show = ui.with_badges(squad.sort_values(["role", col], ascending=[True, False]))
    cols = [
        "status_label",
        "photo",
        "badge",
        "name",
        "team_short",
        "position",
        "role",
        "price",
        "pred_next",
        "pred_next5",
        "why",
        "form5",
        "mins_rel",
        "fdr3",
        "next5_str",
        "selected_by_percent",
        "flags",
    ]
    cc = ui.player_column_config() | {
        "role": st.column_config.TextColumn("Role"),
        "flags": st.column_config.TextColumn("Flags"),
    }
    st.dataframe(show[cols], hide_index=True, width="stretch", column_config=cc, height=35 * (len(show) + 1) + 3)
