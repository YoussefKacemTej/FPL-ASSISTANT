"""FPL Assistant - entry point.

Run with:  streamlit run app.py

This file only wires things together: page config, theme, session/URL
state, the sidebar (team ID, model preset, advanced settings) and the
grouped navigation. Pages live in ``views/``.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from urllib.parse import urlencode

import pandas as pd
import streamlit as st

import config as cfg
from appkit import cache, pages
from appkit import settings as app_settings
from fpl.model import ModelSettings
from ui import components as ui

logging.basicConfig(
    level=os.environ.get("FPL_LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
ASSETS = Path(__file__).resolve().parent / "assets"

st.set_page_config(page_title="FPL Assistant", page_icon=str(ASSETS / "icon.svg"), layout="wide")
st.logo(str(ASSETS / "logo.svg"), size="large", icon_image=str(ASSETS / "icon.svg"))
ui.inject_theme()
app_settings.init_state()


# --------------------------------------------------------------------------- #
# Advanced settings dialog
# --------------------------------------------------------------------------- #
def _seed_advanced(s: ModelSettings) -> None:
    """Copy settings into the dialog's widget keys (so it opens on current values)."""
    ss = st.session_state
    for pos in cfg.POSITIONS:
        for feat in cfg.FEATURES:
            ss[f"adv_w_{pos}_{feat}"] = float(s.weights[pos][feat])
        ss[f"adv_fw_{pos}"] = float(s.fixture_weight[pos])
        ss[f"adv_up_{pos}"] = float(s.upside[pos])
    for name in cfg.DEFAULT_GLOBAL:
        ss[f"adv_g_{name}"] = float(getattr(s, name))


def _draft_from_widgets() -> ModelSettings:
    ss = st.session_state
    s = ModelSettings()
    for pos in cfg.POSITIONS:
        for feat in cfg.FEATURES:
            s.weights[pos][feat] = float(ss[f"adv_w_{pos}_{feat}"])
        s.fixture_weight[pos] = float(ss[f"adv_fw_{pos}"])
        s.upside[pos] = float(ss[f"adv_up_{pos}"])
    for name in cfg.DEFAULT_GLOBAL:
        setattr(s, name, float(ss[f"adv_g_{name}"]))
    return s


def _top10_diff(current: pd.DataFrame, draft: pd.DataFrame) -> pd.DataFrame:
    """How the top 10 by next-GW xP moves between two settings."""
    cur = current.nlargest(10, "pred_next")[["id", "name", "pred_next"]].reset_index(drop=True)
    cur["was"] = cur.index + 1
    new = draft.nlargest(10, "pred_next")[["id", "name", "pred_next"]].reset_index(drop=True)
    new["rank"] = new.index + 1
    merged = new.merge(cur[["id", "was", "pred_next"]], on="id", how="left", suffixes=("", "_was"))
    merged["move"] = [
        "new" if pd.isna(w) else ("–" if w == r else f"{'▲' if w > r else '▼'}{abs(int(w - r))}")
        for w, r in zip(merged["was"], merged["rank"], strict=True)
    ]
    merged["Δ xP"] = (merged["pred_next"] - merged["pred_next_was"]).round(2)
    return merged[["rank", "name", "pred_next", "Δ xP", "move"]]


@st.dialog("Advanced model settings", width="large", icon=":material/tune:")
def advanced_dialog() -> None:
    from appkit.context import build_for

    st.caption(
        "Relative weight of each metric per position (normalised automatically). The preview on the "
        "right updates as you move a slider; nothing changes until you press **Apply**."
    )
    left, right = st.columns([3, 2], gap="large")
    with left:
        tabs = st.tabs([*cfg.POSITIONS, "Global"])
        for tab, pos in zip(tabs, cfg.POSITIONS, strict=False):
            with tab:
                for feat, meta in cfg.FEATURES.items():
                    st.slider(meta["label"], 0.0, 0.5, step=0.01, key=f"adv_w_{pos}_{feat}")
                st.slider(
                    "Fixture weight",
                    0.0,
                    0.8,
                    step=0.05,
                    key=f"adv_fw_{pos}",
                    help="How much the opponent drives the per-match score vs player quality.",
                )
                st.slider(
                    "Upside (pts above appearance)",
                    1.0,
                    10.0,
                    step=0.5,
                    key=f"adv_up_{pos}",
                    help="Points a perfect player in the easiest fixture scores above the 2 for playing.",
                )
        with tabs[-1]:
            st.slider("Home advantage (FDR)", 0.0, 1.0, step=0.05, key="adv_g_home_advantage")
            st.slider(
                "Minutes penalty exponent",
                0.0,
                3.0,
                step=0.1,
                key="adv_g_minutes_exponent",
                help="minutes factor = reliability ^ exponent",
            )
            st.slider("Recency weight (last 5 GWs vs season)", 0.0, 1.0, step=0.05, key="adv_g_recency_weight")
            st.slider("Bench weight (optimiser)", 0.0, 0.5, step=0.05, key="adv_g_bench_weight")
    draft = _draft_from_widgets()
    current = app_settings.get_settings()
    with right:
        st.markdown("**What changes: top 10 next GW**")
        if not draft.diff(current):
            st.caption("No changes yet.")
        else:
            with st.spinner("Recomputing…"):
                diff = _top10_diff(build_for(current).players, build_for(draft).players)
            st.dataframe(
                diff,
                hide_index=True,
                width="stretch",
                column_config={
                    "rank": "#",
                    "name": "Player",
                    "pred_next": st.column_config.NumberColumn("xP", format="%.2f"),
                    "Δ xP": st.column_config.NumberColumn(format="%+.2f"),
                },
            )
        st.download_button(
            "Export settings (JSON)",
            draft.to_json(),
            "fpl_model_settings.json",
            "application/json",
            icon=":material/download:",
            width="stretch",
        )
        up = st.file_uploader("Import settings JSON", type="json", key="adv_import")
        if up is not None and st.session_state.get("adv_import_done") != up.file_id:
            try:
                _seed_advanced(ModelSettings.from_json(up.getvalue().decode("utf-8")))
                st.session_state["adv_import_done"] = up.file_id
                st.rerun(scope="fragment")
            except (ValueError, json.JSONDecodeError, TypeError) as exc:
                st.error(f"That file isn't a settings export: {exc}")
    a, b, c = st.columns(3)
    if a.button("Apply", type="primary", width="stretch", icon=":material/check:"):
        app_settings.set_settings(draft)
        st.rerun()
    if b.button("Reset to defaults", width="stretch"):
        _seed_advanced(ModelSettings())
        st.rerun(scope="fragment")
    if c.button("Cancel", width="stretch"):
        st.rerun()


def _on_preset_change() -> None:
    name = st.session_state.get("preset_choice")
    if name in cfg.PRESETS:
        app_settings.apply_preset(name)


def _on_team_change() -> None:
    value, err = app_settings.validate_team_id(st.session_state.get("team_input", ""))
    st.session_state["team_error"] = err
    app_settings.set_team_id(value)


def share_url() -> str:
    params = {k: st.query_params.get(k) for k in st.query_params}
    base = (getattr(st.context, "url", None) or "http://localhost:8501/").split("?")[0]
    return base + ("?" + urlencode(params) if params else "")


# --------------------------------------------------------------------------- #
# Sidebar
# --------------------------------------------------------------------------- #
def sidebar() -> None:
    ss = st.session_state
    with st.sidebar:
        if ss.get("team_input_synced") != ss.get("team_id"):
            # Keep the box in step when the team is set elsewhere (onboarding, URL)
            ss["team_input"] = ss.get("team_id", "")
            ss["team_input_synced"] = ss.get("team_id")
        st.text_input(
            "My FPL team ID",
            key="team_input",
            on_change=_on_team_change,
            placeholder="e.g. 1234567",
            help="The number in your FPL Points page URL: fantasy.premierleague.com/entry/**1234567**/event/…",
        )
        if ss.get("team_error"):
            st.error(ss["team_error"], icon=":material/error:")

        current = ss.get("preset", cfg.DEFAULT_PRESET)
        ss["preset_choice"] = current if current in cfg.PRESETS else None
        st.selectbox(
            "Model preset",
            list(cfg.PRESETS),
            key="preset_choice",
            format_func=app_settings.preset_label,
            on_change=_on_preset_change,
            placeholder="Custom settings",
        )
        st.caption(cfg.PRESETS[current]["help"] if current in cfg.PRESETS else "Custom weights (Advanced settings).")
        if st.button("Advanced settings", icon=":material/tune:", width="stretch"):
            _seed_advanced(app_settings.get_settings())
            advanced_dialog()

        with st.expander("Display & data", icon=":material/settings:"):
            st.toggle(
                "Colour-blind-safe fixture colours",
                key="cb_fdr",
                help="Blue→orange instead of green→red. Difficulty numbers are always shown too.",
            )
            st.checkbox(
                "Blend last season early in the season",
                value=True,
                key="use_last_season",
                help="Before GW6, pad this season's stats with last season's (one-off ~30s download).",
            )
            if st.button("Refresh FPL data", icon=":material/refresh:", width="stretch"):
                cache.clear()
                st.rerun()
            st.caption("Share this exact view (team, preset, watchlist):")
            st.code(share_url(), language=None, wrap_lines=True)
        st.caption("Data: official FPL API · cached 1 h")


selected = pages.navigation()
sidebar()
app_settings.sync_query_params()
selected.run()
