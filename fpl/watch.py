"""Watchlist: remember players and flag changes since you started watching.

Each watched player keeps a baseline snapshot (price, availability, fixture
run, price signal, projection). :func:`changes` compares that baseline with
today's data and returns human-readable alerts.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from fpl import history

SNAP_FIELDS = ["price", "status", "chance_of_playing_next_round", "fdr3", "price_momentum", "pred_next5", "news"]


def snapshot_row(r: pd.Series) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for f in SNAP_FIELDS:
        v = r.get(f)
        out[f] = None if v is None or (isinstance(v, float) and pd.isna(v)) else (v.item() if hasattr(v, "item") else v)
    out["since"] = datetime.now(UTC).isoformat(timespec="seconds")
    return out


def changes(baseline: dict[str, Any], r: pd.Series) -> list[tuple[str, str]]:
    """(severity, text) alerts; severity is 'bad', 'good' or 'info'."""
    alerts: list[tuple[str, str]] = []
    old_price, new_price = baseline.get("price"), float(r["price"])
    if old_price is not None and abs(new_price - old_price) >= 0.05:
        sev = "good" if new_price < old_price else "info"
        alerts.append((sev, f"price £{old_price:.1f} → £{new_price:.1f}"))
    old_status, new_status = baseline.get("status"), r.get("status")
    if old_status != new_status:
        sev = "bad" if new_status in ("i", "s", "u", "n", "d") else "good"
        names = {
            "a": "available",
            "d": "doubtful",
            "i": "injured",
            "s": "suspended",
            "u": "unavailable",
            "n": "not eligible",
        }
        alerts.append(
            (sev, f"status {names.get(str(old_status), old_status)} → {names.get(str(new_status), new_status)}")
        )
    old_fdr, new_fdr = baseline.get("fdr3"), r.get("fdr3")
    if old_fdr is not None and new_fdr is not None and not pd.isna(new_fdr) and abs(new_fdr - old_fdr) >= 0.5:
        sev = "good" if new_fdr < old_fdr else "bad"
        alerts.append((sev, f"next-3 fixture difficulty {old_fdr:.1f} → {new_fdr:.1f}"))
    if baseline.get("price_momentum") != r.get("price_momentum") and r.get("price_momentum") not in (None, "–"):
        alerts.append(("info", f"price signal now {r['price_momentum']}"))
    return alerts


class WatchStore:
    """Baselines in the same SQLite file as the history (``watchlist`` table)."""

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path else history.DB_PATH

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path)
        try:
            conn.execute("CREATE TABLE IF NOT EXISTS watchlist (player_id INTEGER PRIMARY KEY, baseline TEXT NOT NULL)")
            yield conn
            conn.commit()
        finally:
            conn.close()

    def baselines(self) -> dict[int, dict[str, Any]]:
        with self._conn() as conn:
            return {int(pid): json.loads(b) for pid, b in conn.execute("SELECT player_id, baseline FROM watchlist")}

    def ensure(self, players: pd.DataFrame, ids: list[int]) -> dict[int, dict[str, Any]]:
        """Create baselines for newly watched ids; return baselines for ``ids``."""
        have = self.baselines()
        by_id = players.set_index("id")
        with self._conn() as conn:
            for pid in ids:
                if pid not in have and pid in by_id.index:
                    have[pid] = snapshot_row(by_id.loc[pid])
                    conn.execute(
                        "INSERT OR REPLACE INTO watchlist VALUES (?, ?)", (int(pid), json.dumps(have[pid], default=str))
                    )
        return {pid: have[pid] for pid in ids if pid in have}

    def reset(self, players: pd.DataFrame, pid: int) -> None:
        """Start tracking ``pid`` again from today's values."""
        r = players.set_index("id").loc[pid]
        with self._conn() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO watchlist VALUES (?, ?)", (int(pid), json.dumps(snapshot_row(r), default=str))
            )

    def remove(self, pid: int) -> None:
        with self._conn() as conn:
            conn.execute("DELETE FROM watchlist WHERE player_id = ?", (int(pid),))
