"""My Team: squad scores, weak spots, best XI, captaincy and bench order."""

from __future__ import annotations

import pandas as pd
import streamlit as st

import config as cfg
from fpl.context import get_context
from fpl.optimizer import best_xi
from fpl.utils import page_header, pitch, player_column_config, section, with_badges
from views.common import load_my_team


def weak_spot_flags(row: pd.Series) -> list[str]:
    """Reasons a player might need replacing."""
    flags = []
    chance = row["chance_of_playing_next_round"]
    if row["status"] in ("i", "s", "u", "n") or row["availability"] == 0:
        flags.append({"i": "🚑 Injured", "s": "🟥 Suspended"}.get(row["status"], "⛔ Unavailable"))
    elif row["status"] == "d" or (pd.notna(chance) and chance < cfg.FLAG_DOUBTFUL_CHANCE):
        flags.append(f"⚠️ Doubtful ({0 if pd.isna(chance) else int(chance)}%)")
    if row["blank_next"]:
        flags.append("🚫 Blank GW")
    elif pd.notna(row["fdr3"]) and row["fdr3"] >= cfg.FLAG_BAD_FIXTURE_FDR:
        flags.append(f"📅 Tough fixtures ({row['fdr3']:.1f})")
    if row["form5"] < cfg.FLAG_LOW_FORM and row["apps5"] >= 2:
        flags.append(f"📉 Low form ({row['form5']:.1f})")
    if row["mins_rel"] < cfg.FLAG_ROTATION:
        flags.append(f"🔄 Rotation risk ({row['mins_rel']:.0%})")
    if row["double_next"]:
        flags.append("✨ Double GW")
    return flags


def render() -> None:
    ctx = get_context()
    team = load_my_team(ctx, show_prompt=False)
    if team is None:
        page_header("My Team", "Your squad, best XI, captaincy and weak spots", ctx.gw)
        st.info("Enter your FPL team ID in the sidebar to load your squad.", icon=":material/arrow_back:")
        return
    squad = team.squad.copy()
    e = team.entry
    manager = f"{e.get('player_first_name', '')} {e.get('player_last_name', '')}".strip()
    page_header(
        e.get("name", "My Team"),
        f"{manager} · squad as of the GW{team.picks_gw} deadline"
        + (f" · chip played: {team.active_chip}" if team.active_chip else ""),
        ctx.gw,
    )

    c = st.columns(5)
    c[0].metric("Overall rank", f"{e.get('summary_overall_rank') or 0:,}", border=True)
    c[1].metric("Total points", e.get("summary_overall_points", 0), border=True)
    c[2].metric("Bank", f"£{team.bank:.1f}m", border=True)
    c[3].metric(
        "Squad value", f"£{team.value:.1f}m", border=True, help="Current prices + bank (selling prices may be lower)."
    )
    c[4].metric("Free transfers (est.)", team.free_transfers_est, border=True)

    head, ctrl = st.columns([3, 1], vertical_alignment="bottom")
    with ctrl:
        horizon = (
            st.segmented_control(
                "Optimise for",
                ["Next GW", "Next 5 GWs"],
                default="Next GW",
                key="team_horizon",
                label_visibility="collapsed",
            )
            or "Next GW"
        )
    col = "pred_next" if horizon == "Next GW" else "pred_next5"
    lineup = best_xi(squad, col)
    by_id = squad.set_index("id")
    cap, vice = by_id.loc[lineup.captain], by_id.loc[lineup.vice]
    with head:
        section(f"Suggested XI · {lineup.formation}", f"{lineup.xi_points:.1f} xP incl. captain · {horizon.lower()}")

    left, right = st.columns([3, 2], gap="large")
    with left:
        pitch(squad, lineup.xi, lineup.bench, lineup.captain, lineup.vice, col)
    with right:
        section("Armband")
        st.success(
            f"**Captain: {cap['name']}**, {cap['pred_next']:.1f} xP next GW ({cap['next_opp']})", icon=":material/star:"
        )
        st.info(
            f"**Vice: {vice['name']}**, {vice['pred_next']:.1f} xP ({vice['next_opp']})", icon=":material/star_half:"
        )
        current_cap = squad.loc[squad["is_captain"], "name"]
        if not current_cap.empty and current_cap.iloc[0] != cap["name"]:
            st.caption(f"Your captain at the last deadline: {current_cap.iloc[0]}")

        section("Weak spots")
        squad["flags"] = squad.apply(lambda r: " ".join(weak_spot_flags(r)), axis=1)
        weak = squad[squad["flags"].str.contains("🚑|🟥|⛔|⚠️|🚫|📅|📉|🔄")]
        if weak.empty:
            st.success("No obvious weak spots. Nice squad!", icon=":material/check_circle:")
        else:
            with st.container(border=True):
                for _, r in weak.sort_values(col).iterrows():
                    st.markdown(
                        f"**{r['name']}** <span style='color:#666'>{r['team_short']} · "
                        f"{r['position']}</span><br>{r['flags']}",
                        unsafe_allow_html=True,
                    )
            st.caption("See **Transfer Suggestions** for replacements.")

    section("Full squad")
    squad["role"] = squad["id"].map(
        lambda i: (
            "Captain" if i == lineup.captain else "Vice" if i == lineup.vice else "XI" if i in lineup.xi else "Bench"
        )
    )
    show = with_badges(squad.sort_values(["role", col], ascending=[True, False]))
    cols = [
        "status_icon",
        "badge",
        "name",
        "team_short",
        "position",
        "role",
        "price",
        "pred_next",
        "pred_next5",
        "form5",
        "mins_rel",
        "availability",
        "fdr3",
        "next5_str",
        "selected_by_percent",
        "flags",
    ]
    cc = player_column_config() | {
        "role": st.column_config.TextColumn("Role"),
        "flags": st.column_config.TextColumn("Flags"),
    }
    st.dataframe(show[cols], hide_index=True, width="stretch", column_config=cc)
