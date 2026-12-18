"""Replays recorded payloads in place of the real FPL API (for AppTest)."""

from __future__ import annotations

import re
from typing import Any

from fpl.api import FPLAPIError, NotFound
from tests.conftest import load_fixture

LEAGUE = {
    "league": {"id": 99, "name": "Test League"},
    "standings": {
        "results": [
            {"entry": 1, "entry_name": "Me", "player_name": "Me", "rank": 1, "total": 900},
            {"entry": 2, "entry_name": "Rival A", "player_name": "A", "rank": 2, "total": 890},
            {"entry": 3, "entry_name": "Rival B", "player_name": "B", "rank": 3, "total": 880},
        ]
    },
}


def fake_get_json(self: Any, path: str) -> Any:
    path = path.strip("/")
    if path == "bootstrap-static":
        return load_fixture("bootstrap")
    if path == "fixtures":
        return load_fixture("fixtures")
    if m := re.fullmatch(r"event/(\d+)/live", path):
        try:
            return load_fixture(f"live_{m.group(1)}")
        except FileNotFoundError as exc:
            raise NotFound(path) from exc
    if path.startswith("element-summary/"):
        return load_fixture("element_summary")
    if re.fullmatch(r"entry/\d+", path):
        return load_fixture("entry")
    if re.fullmatch(r"entry/\d+/history", path):
        return load_fixture("entry_history")
    if re.fullmatch(r"entry/\d+/event/\d+/picks", path):
        return load_fixture("picks")
    if path.startswith("leagues-classic/"):
        return LEAGUE
    raise NotFound(path)


def make_raiser(exc: FPLAPIError):
    def raiser(self: Any, path: str) -> Any:
        raise exc

    return raiser
