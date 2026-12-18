"""Page registry: grouped navigation and links between pages.

Pages are built once per run by :func:`navigation` (called from app.py) and
looked up by key with :func:`page` so any view can ``st.page_link`` to another.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import streamlit as st
from streamlit.navigation.page import StreamlitPage


@dataclass(frozen=True)
class PageSpec:
    key: str
    title: str
    icon: str
    module: str  # views.<module>.render
    section: str
    default: bool = False


SPECS: list[PageSpec] = [
    PageSpec("dashboard", "Dashboard", ":material/space_dashboard:", "dashboard", "This week", default=True),
    PageSpec("my-team", "My Team", ":material/groups:", "my_team", "This week"),
    PageSpec("transfers", "Transfers", ":material/swap_horiz:", "transfers", "This week"),
    PageSpec("explorer", "Player Explorer", ":material/manage_search:", "explorer", "Research"),
    PageSpec("compare", "Compare Players", ":material/compare_arrows:", "compare", "Research"),
    PageSpec("watchlist", "Watchlist", ":material/visibility:", "watchlist", "Research"),
    PageSpec("fixtures", "Fixture Ticker", ":material/calendar_month:", "fixture_ticker", "Research"),
    PageSpec("planner", "Planner & Chips", ":material/route:", "planner", "Planning"),
    PageSpec("optimal-squad", "Optimal Squad", ":material/auto_awesome:", "optimal_squad", "Planning"),
    PageSpec("league", "Mini-league", ":material/leaderboard:", "league", "Planning"),
    PageSpec("history", "Model History", ":material/insights:", "history_tracker", "Planning"),
]

_PAGES: dict[str, StreamlitPage] = {}


def _render(module: str) -> Callable[[], None]:
    def run() -> None:
        import importlib

        importlib.import_module(f"views.{module}").render()

    run.__name__ = f"render_{module}"
    return run


def navigation() -> StreamlitPage:
    """Build the grouped navigation and return the selected page."""
    grouped: dict[str, list[StreamlitPage]] = {}
    # Tests pick the landing page via session state (AppTest can't switch to callable pages).
    default_key = st.session_state.get("_test_page") or next(s.key for s in SPECS if s.default)
    for spec in SPECS:
        page_obj = st.Page(
            _render(spec.module), title=spec.title, icon=spec.icon, url_path=spec.key, default=spec.key == default_key
        )
        _PAGES[spec.key] = page_obj
        grouped.setdefault(spec.section, []).append(page_obj)
    return st.navigation(grouped)


def page(key: str) -> StreamlitPage:
    """The page object for ``key`` (for ``st.page_link`` / ``st.switch_page``)."""
    return _PAGES[key]


def link(key: str, label: str | None = None, icon: str | None = None) -> None:
    """A page link that keeps the URL state (team, preset…) - it lives in session state."""
    spec = next(s for s in SPECS if s.key == key)
    st.page_link(page(key), label=label or spec.title, icon=icon or spec.icon)
