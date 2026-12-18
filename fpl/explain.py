"""Plain-language "because…" lines for every recommendation.

They summarise the same inputs the model uses (fixtures, minutes,
availability, the player's strongest normalised metric) so a user can see
*why* without opening the full score breakdown.
"""

from __future__ import annotations

from collections.abc import Iterable

import pandas as pd

import config as cfg

_FEATURE_SHORT = {
    "form5": "form",
    "xg90": "xG/90",
    "xa90": "xA/90",
    "ict90": "ICT/90",
    "bps90": "BPS/90",
    "cs_rate": "clean-sheet rate",
    "xgc90": "low xG conceded",
    "saves90": "saves/90",
    "dc90": "defensive contributions",
    "ep_next": "FPL ep",
    "ppg": "points per game",
}
_POS_PLURAL = {"GK": "GKs", "DEF": "DEFs", "MID": "MIDs", "FWD": "FWDs"}


def _fixture_reason(r: pd.Series) -> str | None:
    if bool(r.get("double_next")):
        return "double gameweek"
    if bool(r.get("blank_next")):
        return "blank gameweek"
    fdr = r.get("next_fdr")
    opp = str(r.get("next_opp", ""))
    if fdr is None or pd.isna(fdr) or not opp:
        return None
    if fdr <= 2:
        return f"easy fixture {opp}"
    if fdr >= 4:
        return f"tough fixture {opp}"
    return None


def _minutes_reason(r: pd.Series) -> str | None:
    rel = r.get("mins_rel")
    if rel is None or pd.isna(rel):
        return None
    if rel >= 0.85:
        return f"nailed ({rel:.0%} mins)"
    if rel < cfg.FLAG_ROTATION:
        return f"rotation risk ({rel:.0%} mins)"
    return None


def _availability_reason(r: pd.Series) -> str | None:
    a = r.get("availability", 1.0)
    if a is None or pd.isna(a) or a >= 1:
        return None
    if a == 0:
        return {"i": "injured", "s": "suspended"}.get(str(r.get("status")), "unavailable")
    return f"{a:.0%} chance of playing"


def _strength_reason(r: pd.Series) -> str | None:
    """The player's best weighted metric if it is near the top of the position."""
    weights = cfg.DEFAULT_WEIGHTS.get(str(r.get("position")), {})
    best, best_val = None, 0.0
    for feat, w in weights.items():
        if w <= 0.05 or feat in ("ep_next", "ppg"):
            continue
        val = r.get(f"n_{feat}")
        if val is not None and not pd.isna(val) and val > best_val:
            best, best_val = feat, float(val)
    if best is None or best_val < 0.85:
        return None
    return f"top {_FEATURE_SHORT[best]} among {_POS_PLURAL.get(str(r.get('position')), 'players')}"


def _form_reason(r: pd.Series) -> str | None:
    form = r.get("form5", 0) or 0
    apps = r.get("apps5", 0) or 0
    if apps >= 2 and form >= 6:
        return f"in form ({form:.1f} pts/app)"
    if apps >= 2 and form < cfg.FLAG_LOW_FORM:
        return f"poor form ({form:.1f} pts/app)"
    return None


def reasons(r: pd.Series, limit: int = 3) -> list[str]:
    """Most informative reasons for one player's prediction, most important first."""
    found: Iterable[str | None] = (
        _availability_reason(r),
        _fixture_reason(r),
        _strength_reason(r),
        _form_reason(r),
        _minutes_reason(r),
    )
    return [x for x in found if x][:limit]


def because(r: pd.Series, limit: int = 3) -> str:
    """'double gameweek · top xG/90 among FWDs · nailed (95% mins)'."""
    return " · ".join(reasons(r, limit))


def reasons_column(df: pd.DataFrame, limit: int = 3) -> pd.Series:
    """:func:`because` for every row (≈700 rows in a few ms)."""
    return pd.Series([because(r, limit) for _, r in df.iterrows()], index=df.index, dtype=object)


def transfer_because(gain: float, horizon_label: str, ins: pd.DataFrame, outs: pd.DataFrame) -> str:
    """'+2.1 xP over 5 GWs: in Saka (double gameweek, nailed); out Rice (injured)'."""
    parts = [f"{gain:+.1f} xP over {horizon_label}"]
    ins_txt = [f"{r['name']} ({', '.join(reasons(r, 2)) or 'stronger projection'})" for _, r in ins.iterrows()]
    outs_txt = [f"{r['name']} ({', '.join(reasons(r, 2)) or 'weaker projection'})" for _, r in outs.iterrows()]
    return f"{parts[0]}: in {' + '.join(ins_txt)}; out {' + '.join(outs_txt)}"
