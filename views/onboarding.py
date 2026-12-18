"""First-run panel: how to find your team ID, validation and a sample team."""

from __future__ import annotations

import streamlit as st

from appkit import cache
from appkit import settings as app_settings
from fpl.api import FPLAPIError, NotFound


def _check_and_set(raw: str) -> None:
    value, err = app_settings.validate_team_id(raw)
    if err or value is None:
        st.session_state["onb_error"] = err or "Enter your team ID first."
        return
    try:
        entry = cache.get_entry(value)
    except NotFound:
        st.session_state["onb_error"] = f"No FPL team with ID {value}. Double-check the number in your URL."
        return
    except FPLAPIError as exc:
        st.session_state["onb_error"] = f"Couldn't check right now ({exc.title}). Try again in a minute."
        return
    st.session_state["onb_error"] = None
    st.session_state["onb_welcome"] = entry.get("name", "")
    app_settings.set_team_id(value)


def render_onboarding() -> None:
    """Shown on the Dashboard when no team ID is set."""
    with st.container(border=True):
        left, right = st.columns([3, 2], gap="large", vertical_alignment="center")
        with left:
            st.markdown("### Get your transfers and captain in under a minute")
            st.markdown(
                "1. Open **fantasy.premierleague.com** and go to **Points**.\n"
                "2. Copy the number after `/entry/` in the address bar (or paste the whole link).\n"
                "3. Paste it below. We only send it to the official FPL API."
            )
            st.html(
                '<div class="urlbar" aria-label="Example address">'
                "fantasy.premierleague.com/entry/<mark>1234567</mark>/event/15</div>"
            )
        with right:
            with st.form("onboarding", border=False):
                raw = st.text_input("Your team ID or Points page link", placeholder="1234567")
                go = st.form_submit_button("Load my team", type="primary", icon=":material/login:", width="stretch")
            if go:
                _check_and_set(raw)
                if not st.session_state.get("onb_error"):
                    st.rerun()
            if st.session_state.get("onb_error"):
                st.error(st.session_state["onb_error"], icon=":material/error:")
            st.button(
                "Try with a sample team",
                icon=":material/play_circle:",
                width="stretch",
                on_click=app_settings.set_team_id,
                args=(app_settings.SAMPLE_TEAM_ID,),
                help="Loads public team #1 so you can see every feature before entering your own.",
            )
            st.caption("No team? Everything except My Team, Transfers and Mini-league works without one.")
