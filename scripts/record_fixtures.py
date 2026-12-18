"""Record real FPL API responses into ``tests/fixtures/`` (gzipped JSON).

Tests never touch the network: they replay these files. Re-run this script
when you want to refresh the snapshot (then regenerate the golden file with
``python scripts/update_golden.py`` and review the diff).

Usage::

    python scripts/record_fixtures.py [--team 1] [--live-gws 8]
"""

from __future__ import annotations

import argparse
import gzip
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fpl.api import FPLClient  # noqa: E402

OUT = ROOT / "tests" / "fixtures"


def _save(name: str, payload: object) -> None:
    path = OUT / f"{name}.json.gz"
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        json.dump(payload, fh, separators=(",", ":"))
    print(f"wrote {path.relative_to(ROOT)} ({path.stat().st_size / 1024:.0f} KiB)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--team", type=int, default=1, help="a public FPL entry id")
    parser.add_argument("--live-gws", type=int, default=8, help="how many finished GWs of live data")
    args = parser.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)
    client = FPLClient()
    boot = client.bootstrap()
    _save("bootstrap", boot)
    _save("fixtures", client.fixtures_raw())
    finished = [e["id"] for e in boot["events"] if e.get("finished")]
    current = next((e["id"] for e in boot["events"] if e.get("is_current")), None)
    for gw in finished[-args.live_gws :]:
        _save(f"live_{gw}", client.event_live_raw(gw))
    _save("entry", client.entry(args.team))
    _save("entry_history", client.entry_history(args.team))
    if current:
        _save("picks", client.picks(args.team, current))
    # One element summary for the player-detail view
    top = max(boot["elements"], key=lambda e: e.get("total_points", 0))
    _save("element_summary", client.element_summary(top["id"]))
    print(f"done: current GW{current}, finished up to GW{finished[-1] if finished else '-'}")


if __name__ == "__main__":
    main()
