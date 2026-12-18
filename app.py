"""FPL Assistant - entry point.

Run with:  streamlit run app.py

The sidebar (team ID + model settings) is defined here so it is shared by
every page; pages live in ``views/`` and are wired with ``st.navigation``.
"""

from __future__ import annotations

import os
from pathlib import Path

import streamlit as st

import config as cfg
from fpl.utils import inject_css
from views import dashboard, explorer, fixture_ticker, history_tracker, my_team, optimal_squad, transfers

ASSETS = Path(__file__).resolve().parent / "assets"

st.set_page_config(page_title="FPL Assistant", page_icon=str(ASSETS / "icon.svg"), layout="wide")
st.logo(str(ASSETS / "logo.svg"), size="large", icon_image=str(ASSETS / "icon.svg"))
inject_css()


def _reset_settings() -> None:
    """Delete all model-setting widget keys so they fall back to defaults."""
    for key in list(st.session_state.keys()):
        if key.startswith(("w_", "fw_", "up_", "g_")):
            del st.session_state[key]


def sidebar() -> None:
    """Team ID input and the 'Model settings' expander."""
    with st.sidebar:
        default_id = os.environ.get("FPL_TEAM_ID", "")
        try:
            default_id = st.secrets.get("FPL_TEAM_ID", default_id)
        except Exception:  # no secrets file - that's fine
            pass
        if "team_id" not in st.session_state:
            st.session_state["team_id"] = str(default_id)
        st.text_input(
            "My FPL team ID",
            key="team_id",
            help="The number in your FPL URL: fantasy.premierleague.com/entry/**1234567**/event/…",
        )

        with st.expander("⚙️ Model settings", expanded=False):
            st.caption("Relative weight of each metric per position (normalised automatically).")
            tabs = st.tabs(cfg.POSITIONS)
            for tab, pos in zip(tabs, cfg.POSITIONS):
                with tab:
                    for feat, meta in cfg.FEATURES.items():
                        st.slider(meta["label"], 0.0, 0.5, cfg.DEFAULT_WEIGHTS[pos][feat], 0.01, key=f"w_{pos}_{feat}")
                    st.slider(
                        "Fixture weight",
                        0.0,
                        0.8,
                        cfg.DEFAULT_FIXTURE_WEIGHT[pos],
                        0.05,
                        key=f"fw_{pos}",
                        help="How much the opponent drives the per-match score vs player quality.",
                    )
                    st.slider(
                        "Upside (pts above appearance)",
                        1.0,
                        10.0,
                        cfg.DEFAULT_UPSIDE[pos],
                        0.5,
                        key=f"up_{pos}",
                        help="Points a perfect player in the easiest fixture scores above the 2 for playing.",
                    )
            st.markdown("**Global**")
            st.slider(
                "Home advantage (FDR)", 0.0, 1.0, cfg.DEFAULT_GLOBAL["home_advantage"], 0.05, key="g_home_advantage"
            )
            st.slider(
                "Minutes penalty exponent",
                0.0,
                3.0,
                cfg.DEFAULT_GLOBAL["minutes_exponent"],
                0.1,
                key="g_minutes_exponent",
                help="minutes factor = reliability ^ exponent",
            )
            st.slider(
                "Recency weight (last 5 GWs vs season)",
                0.0,
                1.0,
                cfg.DEFAULT_GLOBAL["recency_weight"],
                0.05,
                key="g_recency_weight",
            )
            st.slider(
                "Bench weight (optimiser)", 0.0, 0.5, cfg.DEFAULT_GLOBAL["bench_weight"], 0.05, key="g_bench_weight"
            )
            st.checkbox(
                "Blend last season early in the season",
                value=True,
                key="use_last_season",
                help="Before GW6, pad this season's stats with last season's (one-off ~30s download).",
            )
            st.button("Reset to defaults", on_click=_reset_settings)

        if st.button("🔄 Refresh FPL data", width="stretch"):
            st.cache_data.clear()
            st.rerun()
        st.caption("Data: official FPL API · cached 1h")


sidebar()

pages = [
    st.Page(dashboard.render, title="Dashboard", icon="🏠", url_path="dashboard", default=True),
    st.Page(explorer.render, title="Player Explorer", icon="🔎", url_path="explorer"),
    st.Page(my_team.render, title="My Team", icon="👕", url_path="my-team"),
    st.Page(transfers.render, title="Transfer Suggestions", icon="🔁", url_path="transfers"),
    st.Page(fixture_ticker.render, title="Fixture Ticker", icon="📅", url_path="fixtures"),
    st.Page(optimal_squad.render, title="Optimal Squad", icon="🧮", url_path="optimal-squad"),
    st.Page(history_tracker.render, title="History Tracker", icon="📈", url_path="history"),
]
st.navigation(pages).run()
