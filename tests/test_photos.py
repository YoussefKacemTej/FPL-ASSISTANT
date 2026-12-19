"""ui.photos: CDN fallback order, placeholder, and offline safety."""

from __future__ import annotations

from typing import Any

import pytest
import requests

import config as cfg
from ui import photos


class _Resp:
    def __init__(self, status: int) -> None:
        self.status_code = status


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    photos._cache.clear()


def _fake_head(statuses: dict[str, int]) -> Any:
    def head(_self: Any, _method: str, url: str, **_kw: Any) -> _Resp:
        return _Resp(statuses.get(url, 403))

    return head


def test_new_cdn_preferred(monkeypatch: pytest.MonkeyPatch) -> None:
    new, old = photos.candidates("116535")
    monkeypatch.setattr(requests.Session, "request", _fake_head({new: 200, old: 403}))
    photos.resolve(["116535.jpg"])
    assert photos.url("116535.jpg") == new == cfg.PHOTO_URLS[0].format(code="116535")


def test_legacy_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    new, old = photos.candidates("42")
    monkeypatch.setattr(requests.Session, "request", _fake_head({new: 403, old: 200}))
    photos.resolve(["42"])
    assert photos.url("42") == old


def test_placeholder_when_missing_everywhere(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(requests.Session, "request", _fake_head({}))
    photos.resolve(["7"])
    assert photos.url("7") == cfg.PHOTO_PLACEHOLDER


def test_offline_uses_primary_and_does_not_cache() -> None:
    # conftest's no_network guard makes every request raise.
    photos.resolve(["99"])
    assert photos.url("99") == photos.candidates("99")[0]
    assert "99" not in photos._cache


def test_server_error_is_not_treated_as_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    new, _ = photos.candidates("5")
    monkeypatch.setattr(requests.Session, "request", _fake_head({new: 503}))
    photos.resolve(["5"])
    assert "5" not in photos._cache
