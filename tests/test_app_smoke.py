"""UI smoke tests: every page renders with/without a team ID and when the API fails."""

from __future__ import annotations

import pytest
from streamlit.testing.v1 import AppTest

from appkit.pages import SPECS
from fpl.api import FPLClient, GameUpdating, NetworkError
from tests.conftest import ROOT
from tests.fake_api import fake_get_json, make_raiser

PAGES = [s.key for s in SPECS]
pytestmark = pytest.mark.slow


def _run(page: str, team: str = "", **state: object) -> AppTest:
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120)
    at.session_state["_test_page"] = page
    if team:
        at.query_params["team"] = team
    for k, v in state.items():
        at.session_state[k] = v
    return at.run()


@pytest.fixture
def offline_api(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(FPLClient, "get_json", fake_get_json)


@pytest.mark.usefixtures("offline_api")
@pytest.mark.parametrize("page", PAGES)
@pytest.mark.parametrize("team", ["", "1"])
def test_page_renders(page: str, team: str) -> None:
    at = _run(page, team)
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["team_id"] == team


@pytest.mark.parametrize("page", PAGES)
@pytest.mark.parametrize("exc", [GameUpdating("updating"), NetworkError("down")])
def test_page_survives_api_errors(monkeypatch: pytest.MonkeyPatch, page: str, exc: Exception) -> None:
    from appkit import cache

    cache.clear()
    monkeypatch.setattr(FPLClient, "get_json", make_raiser(exc))
    at = _run(page, "1")
    assert not at.exception, [e.value for e in at.exception]
    assert any(b.label == "Try again" for b in at.button)
    cache.clear()


@pytest.mark.usefixtures("offline_api")
def test_compare_with_players_selected() -> None:
    at = _run("compare", compare_ids=[499, 452, 137])
    assert not at.exception, [e.value for e in at.exception]


@pytest.mark.usefixtures("offline_api")
def test_watchlist_with_players() -> None:
    at = _run("watchlist", watchlist=[499, 452])
    assert not at.exception, [e.value for e in at.exception]


@pytest.mark.usefixtures("offline_api")
def test_preset_switch_changes_settings() -> None:
    at = _run("dashboard")
    at.selectbox(key="preset_choice").set_value("form").run()
    assert not at.exception
    assert at.session_state["preset"] == "form"
    assert at.query_params["preset"] in ("form", ["form"])


@pytest.mark.usefixtures("offline_api")
def test_league_page_with_manual_id() -> None:
    at = _run("league", "1")
    at.text_input[1].set_value("99").run()
    assert not at.exception, [e.value for e in at.exception]
