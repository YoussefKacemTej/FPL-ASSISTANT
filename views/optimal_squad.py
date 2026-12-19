"""Optimal Squad: PuLP-optimised 15-man squad for a Wildcard or Free Hit."""

from __future__ import annotations

import streamlit as st

import config as cfg
from appkit.context import get_context
from appkit.team import load_my_team, player_label
from fpl.optimizer import best_xi, optimise_squad
from ui import components as ui


def render() -> None:
    ctx = get_context()
    p = ctx.players
    ui.page_header("Optimal Squad", "Wildcard or Free Hit: the best 15 by linear optimisation", ctx.gw)

    team = load_my_team(ctx, quiet=True)
    with st.container(border=True):
        c1, c2, c3 = st.columns(3, gap="large")
        mode = c1.segmented_control("Chip", ["Wildcard", "Free Hit"], default="Wildcard", key="opt_mode") or "Wildcard"
        c1.caption("Wildcard maximises the next 5 GWs; Free Hit only the next GW.")
        score_col = "pred_next5" if mode == "Wildcard" else "pred_next"
        budget_options = ["£100.0m"] + ([f"My value (£{team.value:.1f}m)"] if team else []) + ["Custom"]
        budget_choice = c2.radio("Budget", budget_options, horizontal=True)
        if budget_choice == "Custom":
            budget = c2.number_input("Custom budget (£m)", 80.0, 120.0, cfg.DEFAULT_BUDGET, 0.1)
        elif budget_choice.startswith("My value") and team:
            budget = team.value
        else:
            budget = cfg.DEFAULT_BUDGET
        min_avail = c3.slider("Min. chance of playing", 0.0, 1.0, 0.75, 0.05)
        bench_weight = c3.slider(
            "Bench weight",
            0.0,
            0.5,
            ctx.settings.bench_weight,
            0.05,
            help="Value of a bench point relative to a starter point.",
        )
        ids = p.sort_values("pred_next5", ascending=False)["id"].tolist()
        i1, i2 = st.columns(2, gap="large")
        include = i1.multiselect("Must include", ids, format_func=lambda i: player_label(p, i), max_selections=15)
        exclude = i2.multiselect("Exclude", ids, format_func=lambda i: player_label(p, i))
        run = st.button("Optimise squad", type="primary", icon=":material/auto_awesome:")
    st.caption(
        "2 GK · 5 DEF · 5 MID · 3 FWD, max 3 per club, within budget. The starting XI and captain are "
        "chosen inside the model, so the money goes where points are scored."
    )

    params = (score_col, budget, bench_weight, tuple(include), tuple(exclude), min_avail, ctx.settings.to_json())
    if run:
        with st.spinner("Solving…"):
            st.session_state["opt_result"] = (
                params,
                optimise_squad(p, score_col, budget, bench_weight, include, exclude, min_avail),
            )
    stored = st.session_state.get("opt_result")
    if stored is None:
        ui.empty_state("🧮", "Ready when you are", "Set your options above and press Optimise squad.")
        return
    if stored[0] != params:
        st.warning(
            "Settings changed since the last run. Press **Optimise squad** to refresh.", icon=":material/refresh:"
        )
    score_col, budget = stored[0][0], stored[0][1]
    res = stored[1]
    if res.status != "Optimal" or len(res.squad) != 15:
        ui.empty_state("⚠", "No feasible squad", f"The solver reported “{res.status}”. Loosen the constraints.")
        return

    squad = res.squad
    lineup = best_xi(squad, score_col)
    horizon = "5 GWs" if score_col == "pred_next5" else "next GW"
    items = [
        {"label": "Squad cost", "value": f"£{res.cost:.1f}m", "delta": f"£{budget - res.cost:.1f}m left"},
        {
            "label": f"XI xP · {horizon}",
            "value": f"{lineup.xi_points:.1f}",
            "help": "Starting XI incl. captain (double points).",
        },
        {"label": "Formation", "value": lineup.formation},
    ]
    if team:
        mine = best_xi(team.squad, score_col)
        items.append(
            {
                "label": "vs your current XI",
                "value": f"{mine.xi_points:.1f}",
                "delta": f"{lineup.xi_points - mine.xi_points:+.1f} xP",
                "neutral": False,
            }
        )
    ui.kpis(items, key="opt")

    ui.section("Optimal XI", f"captain and vice chosen for {horizon}")
    ui.pitch(squad, lineup.xi, lineup.bench, lineup.captain, lineup.vice, score_col)

    ui.section("Squad list")
    show = ui.with_badges(squad.sort_values(["element_type", score_col], ascending=[True, False]))
    st.dataframe(
        show[
            [
                "photo",
                "badge",
                "name",
                "team_short",
                "position",
                "price",
                "pred_next",
                "pred_next5",
                "why",
                "next5_str",
                "selected_by_percent",
                "ownership_tag",
            ]
        ],
        hide_index=True,
        width="stretch",
        column_config=ui.player_column_config(),
    )
