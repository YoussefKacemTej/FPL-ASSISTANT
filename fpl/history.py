"""Prediction history: a pluggable store plus accuracy evaluation.

Each GW the app saves a snapshot of its predictions (``target_gw`` = the GW
being predicted, ``preset`` = which model preset produced it). Once that GW
has finished, actual points from ``event/{gw}/live/`` are compared.

Stores
------
:class:`SQLiteStore` (default, a local file) and :class:`SQLStore` (any
SQLAlchemy URL, e.g. Postgres on Supabase/Neon or Turso via libsql, picked
from Streamlit secrets so history survives Community Cloud restarts). CSV
import/export works with both.
"""

from __future__ import annotations

import logging
import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

import numpy as np
import pandas as pd

log = logging.getLogger(__name__)

DATA_DIR = Path(os.environ.get("FPL_DATA_DIR") or Path(__file__).resolve().parent.parent / "data")
DB_PATH = DATA_DIR / "history.db"
CURRENT = "current"  # preset label for "whatever settings the user had"

COLUMNS = [
    "target_gw",
    "preset",
    "player_id",
    "name",
    "position",
    "team_short",
    "price",
    "pred_next",
    "pred_next5",
    "rank_pos",
    "is_top_pick",
    "is_captain_pick",
    "saved_at",
]

_DDL = """
CREATE TABLE IF NOT EXISTS predictions (
    target_gw INTEGER NOT NULL, preset TEXT NOT NULL DEFAULT 'current', player_id INTEGER NOT NULL,
    name TEXT, position TEXT, team_short TEXT, price REAL, pred_next REAL, pred_next5 REAL,
    rank_pos INTEGER, is_top_pick INTEGER, is_captain_pick INTEGER, saved_at TEXT,
    PRIMARY KEY (target_gw, preset, player_id)
)
"""


def snapshot(players: pd.DataFrame, target_gw: int, preset: str = CURRENT, top_n: int = 5) -> pd.DataFrame:
    """Rows to store for one GW: ``is_top_pick`` = top ``top_n`` per position, plus the #1 captain."""
    df = (
        players[["id", "name", "position", "team_short", "price", "pred_next", "pred_next5", "rank_pos_next"]]
        .rename(columns={"id": "player_id", "rank_pos_next": "rank_pos"})
        .copy()
    )
    df["target_gw"] = int(target_gw)
    df["preset"] = preset
    df["is_top_pick"] = (df["rank_pos"] <= top_n).astype(int)
    df["is_captain_pick"] = (df["player_id"] == df.loc[df["pred_next"].idxmax(), "player_id"]).astype(int)
    df["saved_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    return df[COLUMNS]


def normalise_import(df: pd.DataFrame) -> pd.DataFrame:
    """Validate a CSV export (v1 files without ``preset`` are accepted)."""
    df = df.copy()
    if "preset" not in df.columns:
        df["preset"] = CURRENT
    missing = set(COLUMNS) - set(df.columns)
    if missing:
        raise ValueError(f"CSV is missing columns: {sorted(missing)}")
    return df[COLUMNS]


class HistoryStore(Protocol):
    """What the app needs from a prediction store."""

    def saved(self) -> pd.DataFrame:
        """Distinct (target_gw, preset) pairs already stored."""
        ...

    def save(self, rows: pd.DataFrame, overwrite: bool = False) -> int:
        """Store a :func:`snapshot`. Returns rows written (0 if it existed and not overwrite)."""
        ...

    def load(self) -> pd.DataFrame:
        """Every stored row."""
        ...

    def import_rows(self, df: pd.DataFrame) -> int:
        """Merge an exported CSV, replacing matching (GW, preset) snapshots."""
        ...


class SQLiteStore:
    """Local SQLite file (default). Migrates v1 databases (no ``preset`` column)."""

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path else DB_PATH

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path)
        try:
            self._migrate(conn)
            yield conn
            conn.commit()
        finally:
            conn.close()

    @staticmethod
    def _migrate(conn: sqlite3.Connection) -> None:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(predictions)").fetchall()]
        if cols and "preset" not in cols:
            log.info("migrating history.db to v2 (adding preset column)")
            conn.execute("ALTER TABLE predictions RENAME TO predictions_v1")
            conn.execute(_DDL)
            conn.execute(
                "INSERT INTO predictions SELECT target_gw, 'current', player_id, name, position, team_short, price, "
                "pred_next, pred_next5, rank_pos, is_top_pick, is_captain_pick, saved_at FROM predictions_v1"
            )
            conn.execute("DROP TABLE predictions_v1")
        else:
            conn.execute(_DDL)

    def saved(self) -> pd.DataFrame:
        with self._conn() as conn:
            return pd.read_sql("SELECT DISTINCT target_gw, preset FROM predictions ORDER BY target_gw", conn)

    @staticmethod
    def _exists(conn: sqlite3.Connection, gw: int, preset: str) -> bool:
        row = conn.execute(
            "SELECT 1 FROM predictions WHERE target_gw = ? AND preset = ? LIMIT 1", (int(gw), preset)
        ).fetchone()
        return row is not None

    def save(self, rows: pd.DataFrame, overwrite: bool = False) -> int:
        if rows.empty:
            return 0
        gw, preset = int(rows["target_gw"].iloc[0]), str(rows["preset"].iloc[0])
        with self._conn() as conn:
            if self._exists(conn, gw, preset) and not overwrite:
                return 0
            conn.execute("DELETE FROM predictions WHERE target_gw = ? AND preset = ?", (gw, preset))
            rows[COLUMNS].to_sql("predictions", conn, if_exists="append", index=False)
        return len(rows)

    def load(self) -> pd.DataFrame:
        with self._conn() as conn:
            return pd.read_sql("SELECT * FROM predictions", conn)

    def import_rows(self, df: pd.DataFrame) -> int:
        df = normalise_import(df)
        with self._conn() as conn:
            for (gw, preset), _ in df.groupby(["target_gw", "preset"]):
                conn.execute("DELETE FROM predictions WHERE target_gw = ? AND preset = ?", (int(gw), str(preset)))
            df.to_sql("predictions", conn, if_exists="append", index=False)
        return len(df)


class SQLStore:
    """Any SQLAlchemy database (remote history that survives redeploys).

    Configure in ``.streamlit/secrets.toml``::

        [history]
        url = "postgresql+psycopg://user:pass@host:5432/db"   # Supabase / Neon
        # url = "sqlite+libsql://your-db.turso.io?authToken=..." # Turso

    The driver for your database must be installed (e.g. ``psycopg``).
    """

    def __init__(self, url: str) -> None:
        from sqlalchemy import create_engine, text

        self._text = text
        self.engine = create_engine(url, pool_pre_ping=True)
        with self.engine.begin() as conn:
            conn.execute(text(_DDL))

    def saved(self) -> pd.DataFrame:
        with self.engine.connect() as conn:
            return pd.read_sql(
                self._text("SELECT DISTINCT target_gw, preset FROM predictions ORDER BY target_gw"), conn
            )

    def save(self, rows: pd.DataFrame, overwrite: bool = False) -> int:
        if rows.empty:
            return 0
        params: dict[str, Any] = {"gw": int(rows["target_gw"].iloc[0]), "preset": str(rows["preset"].iloc[0])}
        with self.engine.begin() as conn:
            exists = conn.execute(
                self._text("SELECT 1 FROM predictions WHERE target_gw = :gw AND preset = :preset LIMIT 1"), params
            ).first()
            if exists and not overwrite:
                return 0
            conn.execute(self._text("DELETE FROM predictions WHERE target_gw = :gw AND preset = :preset"), params)
            rows[COLUMNS].to_sql("predictions", conn, if_exists="append", index=False)
        return len(rows)

    def load(self) -> pd.DataFrame:
        with self.engine.connect() as conn:
            return pd.read_sql(self._text("SELECT * FROM predictions"), conn)

    def import_rows(self, df: pd.DataFrame) -> int:
        df = normalise_import(df)
        with self.engine.begin() as conn:
            for (gw, preset), _ in df.groupby(["target_gw", "preset"]):
                conn.execute(
                    self._text("DELETE FROM predictions WHERE target_gw = :gw AND preset = :preset"),
                    {"gw": int(gw), "preset": str(preset)},
                )
            df.to_sql("predictions", conn, if_exists="append", index=False)
        return len(df)


# --------------------------------------------------------------------------- #
# Evaluation
# --------------------------------------------------------------------------- #
def _spearman(a: pd.Series, b: pd.Series) -> float:
    """Spearman rank correlation without scipy."""
    if len(a) < 3 or a.nunique() < 2 or b.nunique() < 2:
        return float("nan")
    return float(a.rank().corr(b.rank()))


def join_actuals(preds: pd.DataFrame, actuals: pd.DataFrame) -> pd.DataFrame:
    """Attach ``actual`` points and ``minutes`` to stored predictions."""
    joined = preds.merge(
        actuals.rename(columns={"id": "player_id", "gw": "target_gw", "total_points": "actual"}),
        on=["player_id", "target_gw"],
        how="left",
    )
    joined["actual"] = joined["actual"].fillna(0)
    joined["minutes"] = joined["minutes"].fillna(0)
    joined["error"] = joined["actual"] - joined["pred_next"]
    return joined


def _relevant(g: pd.DataFrame) -> pd.DataFrame:
    """Players who were predicted to matter (xP >= 2) or actually played."""
    return g[(g["pred_next"] >= 2) | (g["minutes"] > 0)]


def evaluate(preds: pd.DataFrame, actuals: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Compare predictions with actual points, per (GW, preset).

    Returns (joined rows, summary). Summary metrics:
    MAE and bias over relevant players, Spearman rank correlation, average
    actual points of top picks vs all 60-minute starters, and the captain
    pick's points vs the best player's.
    """
    if "preset" not in preds.columns:
        preds = preds.assign(preset=CURRENT)
    joined = join_actuals(preds, actuals)
    rows = []
    for (gw, preset), g in joined.groupby(["target_gw", "preset"]):
        relevant = _relevant(g)
        top = g[g["is_top_pick"] == 1]
        starters = g[g["minutes"] >= 60]
        cap = g[g["is_captain_pick"] == 1]
        rows.append(
            {
                "gw": int(gw),
                "preset": preset,
                "players": len(relevant),
                "mae": float(relevant["error"].abs().mean()) if len(relevant) else np.nan,
                "bias": float(relevant["error"].mean()) if len(relevant) else np.nan,
                "spearman": _spearman(relevant["pred_next"], relevant["actual"]),
                "top_picks_avg": float(top["actual"].mean()) if len(top) else np.nan,
                "starters_avg": float(starters["actual"].mean()) if len(starters) else np.nan,
                "captain": cap["name"].iloc[0] if len(cap) else "",
                "captain_pts": float(cap["actual"].iloc[0]) if len(cap) else np.nan,
                "best_pts": float(g["actual"].max()),
            }
        )
    return joined, pd.DataFrame(rows)


def accuracy_by_position(joined: pd.DataFrame) -> pd.DataFrame:
    """MAE, bias and rank correlation per position (relevant players, all GWs)."""
    rows = []
    for pos, g in _relevant(joined).groupby("position"):
        rows.append(
            {
                "position": pos,
                "players": len(g),
                "mae": float(g["error"].abs().mean()),
                "bias": float(g["error"].mean()),
                "spearman": _spearman(g["pred_next"], g["actual"]),
            }
        )
    return pd.DataFrame(rows)


def calibration(joined: pd.DataFrame, bin_width: float = 1.0, min_count: int = 5) -> pd.DataFrame:
    """Mean actual vs mean predicted per prediction bucket (a well-calibrated model sits on y = x)."""
    rel = _relevant(joined)
    if rel.empty:
        return pd.DataFrame(columns=["bucket", "predicted", "actual", "count"])
    edges = np.arange(0, max(rel["pred_next"].max(), bin_width) + bin_width, bin_width)
    buckets = pd.cut(rel["pred_next"], edges, include_lowest=True)
    out = (
        rel.groupby(buckets, observed=True)
        .agg(predicted=("pred_next", "mean"), actual=("actual", "mean"), count=("actual", "size"))
        .reset_index(names="bucket")
    )
    out["bucket"] = out["bucket"].astype(str)
    return out[out["count"] >= min_count].reset_index(drop=True)
