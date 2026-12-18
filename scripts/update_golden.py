"""Rewrite tests/golden/baseline.json from the current model.

Run this ONLY when you intend to change predictions (new feature, new weights). The diff of
baseline.json is then the reviewable record of how the numbers moved; mention it in CHANGELOG.md.

    python scripts/update_golden.py
"""

from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

from fpl import data, model, optimizer, pipeline  # noqa: E402

FIX = ROOT / "tests" / "fixtures"


def load(name: str) -> dict:
    with gzip.open(FIX / f"{name}.json.gz", "rt", encoding="utf-8") as f:
        return json.load(f)


def main() -> None:
    bootstrap = load("bootstrap")
    fixtures = data.parse_fixtures(load("fixtures"))
    gw = data.gameweek_info(bootstrap)
    live = pd.concat(
        [data.parse_live(load(f"live_{g}"), g) for g in pipeline.recent_gws(gw) if (FIX / f"live_{g}.json.gz").exists()]
    )
    pred = pipeline.build_players(bootstrap, fixtures, live, model.ModelSettings())
    p, upcoming = pred.players, pred.upcoming
    cols = ["id", "pred_next", "pred_next5", "quality"] + [f"xp_{g}" for g in upcoming[:5]]
    out: dict = {
        "upcoming": upcoming,
        "top_next": p.nlargest(20, "pred_next")[cols].round(6).to_dict("records"),
        "top_next5": p.nlargest(20, "pred_next5")[cols].round(6).to_dict("records"),
        "sum_pred_next": round(float(p["pred_next"].sum()), 6),
        "sum_pred_next5": round(float(p["pred_next5"].sum()), 6),
    }
    opt = optimizer.optimise_squad(p, "pred_next5", 100.0)
    out["optimal"] = {"status": opt.status, "cost": round(opt.cost, 1), "objective": round(opt.objective, 4),
                      "ids": sorted(int(i) for i in opt.squad["id"])}  # fmt: skip
    picks = load("picks")
    squad = p[p["id"].isin([x["element"] for x in picks["picks"]])]
    bank = picks["entry_history"]["bank"] / 10
    for n in (1, 2):
        plans = optimizer.suggest_transfers(squad, p, bank, 1, n, "next5")
        out[f"transfer_{n}"] = [
            {"out": list(t.out_ids), "in": list(t.in_ids), "gain_next": round(t.gain_next, 6),
             "gain_next5": round(t.gain_next5, 6), "hit": t.hit}
            for t in plans[:3]
        ]  # fmt: skip
    lu = optimizer.best_xi(squad, "pred_next")
    out["best_xi"] = {"xi": sorted(int(i) for i in lu.xi), "captain": lu.captain, "formation": lu.formation,
                      "xi_points": round(lu.xi_points, 6)}  # fmt: skip
    path = ROOT / "tests" / "golden" / "baseline.json"
    path.write_text(json.dumps(out, indent=1, default=int) + "\n", encoding="utf-8")
    print(f"wrote {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
