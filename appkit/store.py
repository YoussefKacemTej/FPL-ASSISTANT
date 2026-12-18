"""Pick the prediction-history store from secrets (SQLite by default)."""

from __future__ import annotations

import logging

import streamlit as st

from fpl.history import HistoryStore, SQLiteStore, SQLStore
from fpl.watch import WatchStore

log = logging.getLogger(__name__)


def _history_url() -> str | None:
    try:
        section = st.secrets.get("history", {})
        return section.get("url") if hasattr(section, "get") else None
    except (FileNotFoundError, st.errors.StreamlitSecretNotFoundError):
        return None


@st.cache_resource(show_spinner=False)
def history_store() -> HistoryStore:
    """SQLStore when ``[history] url`` is set in secrets, else the local SQLite file."""
    url = _history_url()
    if url:
        try:
            log.info("using remote history store")
            return SQLStore(url)
        except Exception as exc:  # driver missing, bad URL, network: fall back but say so
            log.error("remote history store unavailable (%s); falling back to SQLite", exc)
    return SQLiteStore()


def store_kind() -> str:
    return "remote database" if isinstance(history_store(), SQLStore) else "local SQLite file (data/history.db)"


@st.cache_resource(show_spinner=False)
def watch_store() -> WatchStore:
    return WatchStore()
