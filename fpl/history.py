"""Local SQLite store of the app's weekly predictions and their accuracy.

Each GW the app saves a snapshot of its predictions (``target_gw`` = the GW
being predicted). Once that GW has finished we pull actual points from the
``event/{gw}/live/`` endpoint and compare.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "history.db"

_COLUMNS = [
    "target_gw",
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


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS predictions (
            target_gw INTEGER, player_id INTEGER, name TEXT, position TEXT,
            team_short TEXT, price REAL, pred_next REAL, pred_next5 REAL,
            rank_pos INTEGER, is_top_pick INTEGER, is_captain_pick INTEGER,
            saved_at TEXT, PRIMARY KEY (target_gw, player_id)
        )
        """
    )
    return conn


def saved_gws() -> list[int]:
    """Gameweeks that already have a saved snapshot."""
    with _connect() as conn:
        rows = conn.execute("SELECT DISTINCT target_gw FROM predictions ORDER BY target_gw").fetchall()
    return [r[0] for r in rows]


def save_predictions(players: pd.DataFrame, target_gw: int, top_n: int = 5, overwrite: bool = False) -> int:
    """Store a prediction snapshot for ``target_gw``. Returns rows written.

    ``is_top_pick`` marks the top ``top_n`` per position (what the Dashboard
    shows), ``is_captain_pick`` marks the #1 captain suggestion.
    """
    if target_gw in saved_gws() and not overwrite:
        return 0
    df = (
        players[["id", "name", "position", "team_short", "price", "pred_next", "pred_next5", "rank_pos_next"]]
        .rename(columns={"id": "player_id", "rank_pos_next": "rank_pos"})
        .copy()
    )
    df["target_gw"] = target_gw
    df["is_top_pick"] = (df["rank_pos"] <= top_n).astype(int)
    df["is_captain_pick"] = (df["player_id"] == df.loc[df["pred_next"].idxmax(), "player_id"]).astype(int)
    df["saved_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    with _connect() as conn:
        conn.execute("DELETE FROM predictions WHERE target_gw = ?", (target_gw,))
        df[_COLUMNS].to_sql("predictions", conn, if_exists="append", index=False)
    return len(df)


def load_predictions() -> pd.DataFrame:
    """All saved predictions."""
    with _connect() as conn:
        return pd.read_sql("SELECT * FROM predictions", conn)


def import_csv(df: pd.DataFrame) -> int:
    """Merge a previously exported CSV back into the database."""
    missing = set(_COLUMNS) - set(df.columns)
    if missing:
        raise ValueError(f"CSV is missing columns: {sorted(missing)}")
    with _connect() as conn:
        for gw in df["target_gw"].unique():
            conn.execute("DELETE FROM predictions WHERE target_gw = ?", (int(gw),))
        df[_COLUMNS].to_sql("predictions", conn, if_exists="append", index=False)
    return len(df)


def _spearman(a: pd.Series, b: pd.Series) -> float:
    """Spearman rank correlation without scipy."""
    if len(a) < 3:
        return float("nan")
    return float(a.rank().corr(b.rank()))


def evaluate(preds: pd.DataFrame, actuals: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Compare predictions with actual points.

    Args:
        preds: rows from :func:`load_predictions` for finished GWs.
        actuals: columns ``id, gw, total_points, minutes`` from live data.

    Returns:
        (joined rows, per-GW summary). Summary metrics:
        - MAE over players who were predicted to matter (xP >= 2) or played
        - Spearman rank correlation (does the model order players well?)
        - Average actual points of the top picks vs all starters of the GW
        - Captain pick's actual points vs the best player's actual points
    """
    joined = preds.merge(
        actuals.rename(columns={"id": "player_id", "gw": "target_gw", "total_points": "actual"}),
        on=["player_id", "target_gw"],
        how="left",
    )
    joined["actual"] = joined["actual"].fillna(0)
    joined["minutes"] = joined["minutes"].fillna(0)
    joined["error"] = joined["actual"] - joined["pred_next"]

    rows = []
    for gw, g in joined.groupby("target_gw"):
        relevant = g[(g["pred_next"] >= 2) | (g["minutes"] > 0)]
        top = g[g["is_top_pick"] == 1]
        starters = g[g["minutes"] >= 60]
        cap = g[g["is_captain_pick"] == 1]
        rows.append(
            {
                "gw": int(gw),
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
