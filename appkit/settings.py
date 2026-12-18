"""Session state for user choices, mirrored in the URL so links can be shared.

One place owns every piece of per-user state:

=================  ==========================  ==============================
state key          URL query param             meaning
=================  ==========================  ==============================
``team_id``        ``team``                    FPL entry id ('' if none)
``preset``         ``preset``                  model preset name
``settings_json``  ``m`` (compact diff token)  full :class:`ModelSettings`
``cb_fdr``         ``fdr=cb``                  colour-blind-safe FDR palette
``watchlist``      ``watch`` (comma ids)       watched player ids
=================  ==========================  ==============================

Query params are read once per session (``init_state``) and re-written on
every run (``sync_query_params``) so they survive page switches.
"""

from __future__ import annotations

import contextlib
import logging
import os

import streamlit as st

import config as cfg
from fpl.model import ModelSettings

log = logging.getLogger(__name__)

_INIT = "_state_initialised"
SAMPLE_TEAM_ID = 1  # a long-standing public entry, handy for a test drive
MAX_TEAM_ID = 50_000_000


def _secret_team_id() -> str:
    """FPL_TEAM_ID from secrets or the environment ('' if neither)."""
    value = os.environ.get("FPL_TEAM_ID", "")
    with contextlib.suppress(FileNotFoundError, KeyError, st.errors.StreamlitSecretNotFoundError):
        value = str(st.secrets.get("FPL_TEAM_ID", value))  # no secrets.toml is fine
    return value


def validate_team_id(raw: object) -> tuple[int | None, str | None]:
    """Parse a team id typed by a user. Returns (id, error message)."""
    text = str(raw or "").strip()
    if not text:
        return None, None
    # Accept a pasted URL like .../entry/1234567/event/15
    if "/entry/" in text:
        text = text.split("/entry/", 1)[1].split("/", 1)[0]
    if not text.isdigit():
        return None, "A team ID is a number, e.g. 1234567. Find it in your Points page URL."
    value = int(text)
    if not 0 < value < MAX_TEAM_ID:
        return None, "That number is out of range for an FPL team ID."
    return value, None


def init_state() -> None:
    """Populate session state from the URL / secrets once per session."""
    ss = st.session_state
    if ss.get(_INIT):
        return
    qp = st.query_params
    team, _ = validate_team_id(qp.get("team") or _secret_team_id())
    ss["team_id"] = str(team) if team else ""
    preset = qp.get("preset", cfg.DEFAULT_PRESET)
    preset = preset if preset in cfg.PRESETS else cfg.DEFAULT_PRESET
    settings = ModelSettings.from_preset(preset)
    if qp.get("m"):
        try:
            settings = ModelSettings.from_query(qp["m"])
            preset = settings.matches_preset() or "custom"
        except ValueError:
            log.warning("ignoring malformed settings token in URL")
    ss["preset"] = preset
    ss["settings_json"] = settings.to_json()
    ss["cb_fdr"] = qp.get("fdr") == "cb"
    watch = [int(x) for x in str(qp.get("watch", "")).split(",") if x.strip().isdigit()]
    ss["watchlist"] = watch
    ss[_INIT] = True


def sync_query_params() -> None:
    """Write the current state back to the URL (only non-default values)."""
    ss = st.session_state
    wanted: dict[str, str] = {}
    if ss.get("team_id"):
        wanted["team"] = str(ss["team_id"])
    preset = ss.get("preset", cfg.DEFAULT_PRESET)
    if preset == "custom":
        token = get_settings().to_query()
        if token:
            wanted["m"] = token
    elif preset != cfg.DEFAULT_PRESET:
        wanted["preset"] = preset
    if ss.get("cb_fdr"):
        wanted["fdr"] = "cb"
    if ss.get("watchlist"):
        wanted["watch"] = ",".join(str(i) for i in ss["watchlist"])
    current = {k: st.query_params.get(k) for k in st.query_params}
    if current != wanted:
        st.query_params.from_dict(wanted)


# --------------------------------------------------------------------------- #
# Accessors
# --------------------------------------------------------------------------- #
def team_id() -> int | None:
    value, _ = validate_team_id(st.session_state.get("team_id", ""))
    return value


def set_team_id(value: int | None) -> None:
    st.session_state["team_id"] = str(value) if value else ""


def get_settings() -> ModelSettings:
    raw = st.session_state.get("settings_json")
    return ModelSettings.from_json(raw) if raw else ModelSettings()


def set_settings(settings: ModelSettings, preset: str | None = None) -> None:
    """Replace the model settings; ``preset`` None means 'detect or custom'."""
    st.session_state["settings_json"] = settings.to_json()
    st.session_state["preset"] = preset or settings.matches_preset() or "custom"


def apply_preset(name: str) -> None:
    set_settings(ModelSettings.from_preset(name), name)


def preset_label(name: str) -> str:
    return cfg.PRESETS[name]["label"] if name in cfg.PRESETS else "Custom"


def use_last_season() -> bool:
    return bool(st.session_state.get("use_last_season", True))


def colour_blind_fdr() -> bool:
    return bool(st.session_state.get("cb_fdr", False))


# ---- watchlist ------------------------------------------------------------ #
def watchlist() -> list[int]:
    return list(st.session_state.get("watchlist", []))


def toggle_watch(player_id: int) -> bool:
    """Add or remove a player. Returns True if now watched."""
    ids = watchlist()
    if player_id in ids:
        ids.remove(player_id)
        st.session_state["watchlist"] = ids
        return False
    st.session_state["watchlist"] = [*ids, int(player_id)]
    return True


# ---- comparison basket ---------------------------------------------------- #
MAX_COMPARE = 4


def compare_ids() -> list[int]:
    return list(st.session_state.get("compare_ids", []))


def add_to_compare(player_id: int) -> None:
    ids = [i for i in compare_ids() if i != player_id]
    st.session_state["compare_ids"] = [*ids, int(player_id)][-MAX_COMPARE:]
