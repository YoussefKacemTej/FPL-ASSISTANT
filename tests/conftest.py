"""Shared fixtures: recorded FPL payloads and a pipeline built from them.

The ``no_network`` autouse fixture makes any real HTTP call fail the test.
"""

from __future__ import annotations

import gzip
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
# Keep tests away from the real data/ folder (history.db, saved views).
os.environ.setdefault("FPL_DATA_DIR", tempfile.mkdtemp(prefix="fpl-test-"))

from fpl import data, model, pipeline  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"


def load_fixture(name: str) -> Any:
    with gzip.open(FIXTURES / f"{name}.json.gz", "rt", encoding="utf-8") as fh:
        return json.load(fh)


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail loudly if anything tries to use the network."""
    import requests

    def boom(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("tests must not hit the network")

    monkeypatch.setattr(requests.Session, "request", boom)


@pytest.fixture(scope="session")
def bootstrap() -> dict:
    return load_fixture("bootstrap")


@pytest.fixture(scope="session")
def fixtures_df() -> pd.DataFrame:
    return data.parse_fixtures(load_fixture("fixtures"))


@pytest.fixture(scope="session")
def gw_info(bootstrap: dict) -> data.GameweekInfo:
    return data.gameweek_info(bootstrap)


@pytest.fixture(scope="session")
def live_df(gw_info: data.GameweekInfo) -> pd.DataFrame:
    frames = [data.parse_live(load_fixture(f"live_{g}"), g) for g in pipeline.recent_gws(gw_info)]
    return pd.concat(frames, ignore_index=True)


@pytest.fixture(scope="session")
def prediction(bootstrap: dict, fixtures_df: pd.DataFrame, live_df: pd.DataFrame) -> pipeline.Prediction:
    return pipeline.build_players(bootstrap, fixtures_df, live_df, model.ModelSettings())


@pytest.fixture(scope="session")
def players(prediction: pipeline.Prediction) -> pd.DataFrame:
    return prediction.players


@pytest.fixture(scope="session")
def picks() -> dict:
    return load_fixture("picks")


@pytest.fixture(scope="session")
def my_squad(players: pd.DataFrame, picks: dict) -> pd.DataFrame:
    pick_df = pd.DataFrame(picks["picks"]).rename(columns={"element": "id", "position": "pick_slot"})
    return players.merge(pick_df[["id", "pick_slot", "is_captain", "is_vice_captain", "multiplier"]], on="id")
