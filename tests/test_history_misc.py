"""History stores and evaluation, explanations, league, watchlist, API client, theme."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
import requests

from fpl import api, explain, history, league, watch
from tests.conftest import load_fixture
from ui import theme

# ---------------------------------------------------------------- history


def _actuals(players: pd.DataFrame, gw: int) -> pd.DataFrame:
    return pd.DataFrame({"id": players["id"], "gw": gw, "total_points": (players["pred_next"] * 0.9).round(),
                         "minutes": 90})  # fmt: skip


def test_sqlite_store_roundtrip(tmp_path: Path, players: pd.DataFrame) -> None:
    store = history.SQLiteStore(tmp_path / "h.db")
    snap = history.snapshot(players, 16)
    assert store.save(snap) == len(players)
    assert store.save(snap) == 0  # exists, no overwrite
    assert store.save(snap, overwrite=True) == len(players)
    assert store.save(history.snapshot(players, 16, preset="form")) == len(players)
    assert set(store.saved()["preset"]) == {"current", "form"}
    loaded = store.load()
    assert len(loaded) == 2 * len(players)
    assert loaded["is_captain_pick"].sum() == 2
    assert store.import_rows(loaded[loaded["preset"] == "form"]) == len(players)
    assert store.save(snap.iloc[:0]) == 0


def test_sqlite_migrates_v1(tmp_path: Path) -> None:
    import sqlite3

    path = tmp_path / "v1.db"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE predictions (target_gw INTEGER, player_id INTEGER, name TEXT, position TEXT, "
                     "team_short TEXT, price REAL, pred_next REAL, pred_next5 REAL, rank_pos INTEGER, "
                     "is_top_pick INTEGER, is_captain_pick INTEGER, saved_at TEXT, PRIMARY KEY (target_gw, player_id))")  # fmt: skip
        conn.execute("INSERT INTO predictions VALUES (14, 1, 'A', 'MID', 'AAA', 5.0, 3.0, 12.0, 1, 1, 1, 'x')")
    df = history.SQLiteStore(path).load()
    assert df["preset"].tolist() == ["current"] and df["target_gw"].tolist() == [14]


def test_sql_store_with_sqlalchemy(tmp_path: Path, players: pd.DataFrame) -> None:
    pytest.importorskip("sqlalchemy")
    store = history.SQLStore(f"sqlite:///{tmp_path / 'remote.db'}")
    snap = history.snapshot(players, 16)
    assert store.save(snap) == len(players) and store.save(snap) == 0
    assert store.save(snap, overwrite=True) == len(players)
    assert store.import_rows(store.load()) == len(players)
    assert store.saved()["target_gw"].tolist() == [16]


def test_import_validation() -> None:
    with pytest.raises(ValueError, match="missing"):
        history.normalise_import(pd.DataFrame({"target_gw": [1]}))


def test_evaluate_and_calibration(players: pd.DataFrame) -> None:
    preds = pd.concat([history.snapshot(players, 14), history.snapshot(players, 15)])
    actuals = pd.concat([_actuals(players, 14), _actuals(players, 15)])
    joined, summary = history.evaluate(preds.drop(columns=["preset"]), actuals)
    assert list(summary["gw"]) == [14, 15]
    assert (summary["spearman"] > 0.9).all() and (summary["mae"] < 1).all()
    by_pos = history.accuracy_by_position(joined)
    assert set(by_pos["position"]) == {"GK", "DEF", "MID", "FWD"}
    cal = history.calibration(joined)
    assert not cal.empty and (cal["count"] >= 5).all()
    assert history.calibration(joined.iloc[:0]).empty
    assert pd.isna(history._spearman(pd.Series([1, 2]), pd.Series([1, 2])))


# ---------------------------------------------------------------- explain / league / watch


def test_explanations(players: pd.DataFrame) -> None:
    top = players.nlargest(1, "pred_next").iloc[0]
    assert explain.because(top)
    injured = players[players["availability"] == 0].iloc[0]
    assert explain.reasons(injured)[0] in ("injured", "suspended", "unavailable")
    text = explain.transfer_because(2.13, "5 GWs", players.head(1), players.tail(1))
    assert text.startswith("+2.1 xP over 5 GWs: in ")
    assert players["why"].str.len().gt(0).mean() > 0.3


def test_league_ownership(players: pd.DataFrame) -> None:
    picks = load_fixture("picks")
    own = league.ownership({2: picks, 3: picks, 4: None})
    assert own.attrs["managers"] == 2
    cap = next(p["element"] for p in picks["picks"] if p["is_captain"])
    assert own.set_index("id").loc[cap, "eo"] == pytest.approx(200 if picks.get("active_chip") != "3xc" else 300)
    ids = [p["element"] for p in picks["picks"]]
    cmp = league.compare(ids, cap, own, players)
    assert (cmp.loc[cmp["mine"], "owned_pct"] == 100).all()
    assert cmp.loc[cmp["id"] == cap, "swing"].iloc[0] == pytest.approx(0)
    standings = {"standings": {"results": [{"entry": 1, "entry_name": "a", "player_name": "x", "rank": 1, "total": 9},
                                           {"entry": 2, "entry_name": "b", "player_name": "y", "rank": 2, "total": 8}]}}  # fmt: skip
    assert league.rivals(standings, me=1)["entry"].tolist() == [2]
    assert league.rivals({}, me=1).empty and league.ownership({}).empty


def test_watch_changes_and_store(tmp_path: Path, players: pd.DataFrame) -> None:
    r = players.iloc[0].copy()
    base = watch.snapshot_row(r)
    assert watch.changes(base, r) == []
    r2 = r.copy()
    r2["price"] = r["price"] + 0.1
    r2["status"] = "i"
    r2["fdr3"] = (r["fdr3"] or 3) + 1
    kinds = {sev for sev, _ in watch.changes(base, r2)}
    assert "bad" in kinds and "info" in kinds
    store = watch.WatchStore(tmp_path / "w.db")
    pid = int(r["id"])
    assert pid in store.ensure(players, [pid])
    store.reset(players, pid)
    store.remove(pid)
    assert store.baselines() == {}


# ---------------------------------------------------------------- API client


class _Resp:
    def __init__(self, status: int, body: object = None, text: str = "") -> None:
        self.status_code, self._body, self.text = status, body, text or (str(body) if body is not None else "")
        self.ok = status < 400

    def json(self) -> object:
        if self._body is None:
            raise ValueError("no json")
        return self._body


class _Session:
    def __init__(self, resp: _Resp | Exception) -> None:
        self.resp = resp

    def get(self, url: str, timeout: float) -> _Resp:
        if isinstance(self.resp, Exception):
            raise self.resp
        return self.resp


@pytest.mark.parametrize(
    ("resp", "error"),
    [
        (_Resp(503, text="Service unavailable"), api.GameUpdating),
        (_Resp(200, text="The game is being updated."), api.GameUpdating),
        (_Resp(404, text="nope"), api.NotFound),
        (_Resp(429, text="slow down"), api.RateLimited),
        (_Resp(500, text="boom"), api.BadResponse),
        (_Resp(200, None, text="<html>"), api.BadResponse),
        (requests.ConnectionError("x"), api.NetworkError),
    ],
)
def test_client_errors(resp: _Resp | Exception, error: type[api.FPLAPIError]) -> None:
    client = api.FPLClient(session=_Session(resp))  # type: ignore[arg-type]
    with pytest.raises(error):
        client.bootstrap()
    assert not api.NotFound.retryable and api.GameUpdating.retryable


def test_client_endpoints_build_paths() -> None:
    seen: list[str] = []

    class Rec(_Session):
        def get(self, url: str, timeout: float) -> _Resp:
            seen.append(url)
            return _Resp(200, {"ok": True})

    c = api.FPLClient(session=Rec(_Resp(200)), base_url="https://x/api/")  # type: ignore[arg-type]
    c.fixtures_raw(), c.event_live_raw(3), c.element_summary(4), c.entry(5), c.entry_history(5), c.picks(5, 6)
    c.league_standings(7)
    assert seen[0] == "https://x/api/fixtures/" and seen[-1].endswith("leagues-classic/7/standings/?page_standings=1")
    assert isinstance(api.build_session(), requests.Session)


# ---------------------------------------------------------------- design tokens


def test_contrast_meets_wcag_aa() -> None:
    failures = [r for r in theme.contrast_report() if not r["ok"]]
    assert failures == []


def test_config_toml_in_sync_with_tokens() -> None:
    path = Path(__file__).resolve().parent.parent / ".streamlit" / "config.toml"
    assert path.read_text(encoding="utf-8") == theme.config_toml(), "run: python scripts/sync_theme.py"


def test_fdr_colours() -> None:
    assert theme.fdr_colours(None) == theme.BLANK_CELL
    assert theme.fdr_colours(float("nan")) == theme.BLANK_CELL
    assert theme.fdr_colours(4.6) == theme.FDR_OFFICIAL[5]
    assert theme.fdr_colours(1.2, colour_blind=True) == theme.FDR_COLOUR_BLIND[1]
    assert "--fpl-ink" in theme.css_variables("dark")
