"""Scoring model: turns metrics into Predicted Points (next GW and next 5 GWs).

How a prediction is built
-------------------------
1. **Normalise** each metric to 0-1 *within the player's position*, using the
   5th-95th percentile of regular players as the range (robust to outliers).
   "Lower is better" metrics (xGC/90) are flipped.
2. **Quality** = weighted average of the normalised metrics, with
   position-specific weights (FWD lean on xG, DEF on clean sheets, GK on saves).
3. For **each upcoming fixture**:
   ``points = 2 (appearance) + upside[pos] * ((1 - fw) * quality + fw * ease)``
   where ``ease`` is the home/away-adjusted fixture difficulty mapped to 0-1
   and ``fw`` is the position's fixture weight.
4. Multiply by **availability** (chance of playing; injured players are
   assumed to recover gradually over the following GWs) and by a
   **minutes factor** (``minutes reliability ** exponent``) to punish rotation.
5. **Sum over fixtures**: a double gameweek naturally scores ~2x, a blank 0.
6. **Season start**: until ``BLEND_FULL_AT_GW`` GWs are finished the result is
   blended with FPL's own ``ep_next`` (which needs no history).
"""

from __future__ import annotations

import base64
import json
import zlib
from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd

import config as cfg

SCORE_EXPLANATION = """
**Predicted Points (next GW)** and **Next 5 GW** are built in five steps:

1. **Normalise** – every metric (form, xG/90, xA/90, ICT/90, BPS/90, clean-sheet
   rate, xGC/90, saves/90, defensive contributions/90, FPL `ep_next`, points per game)
   is scaled 0–1 *within the player's position*.
2. **Quality score** – a weighted average of those metrics using position-specific
   weights (editable in the sidebar *Model settings*).
3. **Per fixture** – `2 + upside × ((1 − fixture weight) × quality + fixture weight × ease)`,
   where *ease* comes from FPL difficulty adjusted for home/away.
4. **Risk** – multiplied by availability (chance of playing; injured players recover
   gradually in later GWs) and a minutes factor (`minutes reliability ^ exponent`).
5. **Sum** – all fixtures in the GW are added up: doubles ≈ ×2, blanks = 0.
   Early in the season the result is blended with FPL's `ep_next`.
"""


@dataclass
class ModelSettings:
    """All tunable model parameters (defaults come from :mod:`config`)."""

    weights: dict[str, dict[str, float]] = field(default_factory=lambda: json.loads(json.dumps(cfg.DEFAULT_WEIGHTS)))
    fixture_weight: dict[str, float] = field(default_factory=lambda: dict(cfg.DEFAULT_FIXTURE_WEIGHT))
    upside: dict[str, float] = field(default_factory=lambda: dict(cfg.DEFAULT_UPSIDE))
    home_advantage: float = cfg.DEFAULT_GLOBAL["home_advantage"]
    minutes_exponent: float = cfg.DEFAULT_GLOBAL["minutes_exponent"]
    recency_weight: float = cfg.DEFAULT_GLOBAL["recency_weight"]
    bench_weight: float = cfg.DEFAULT_GLOBAL["bench_weight"]

    def to_json(self) -> str:
        """Stable string form - used as a cache key."""
        return json.dumps(asdict(self), sort_keys=True)

    @classmethod
    def from_json(cls, raw: str) -> ModelSettings:
        """Parse :meth:`to_json` output. Unknown keys are ignored, missing ones default."""
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            raise ValueError("Model settings must be a JSON object")
        base = cls()
        known = set(asdict(base))
        clean = {k: v for k, v in payload.items() if k in known}
        if "weights" in clean:
            merged = json.loads(json.dumps(base.weights))
            for pos, feats in clean["weights"].items():
                if pos in merged:
                    merged[pos].update({f: float(v) for f, v in feats.items() if f in merged[pos]})
            clean["weights"] = merged
        for key in ("fixture_weight", "upside"):
            if key in clean:
                clean[key] = {**getattr(base, key), **{p: float(v) for p, v in clean[key].items()}}
        for key in ("home_advantage", "minutes_exponent", "recency_weight", "bench_weight"):
            if key in clean:
                clean[key] = float(clean[key])
        return cls(**clean)

    # ---- presets & sharing ------------------------------------------------- #
    @classmethod
    def from_preset(cls, name: str) -> ModelSettings:
        """Defaults with a :data:`config.PRESETS` entry applied."""
        s = cls()
        preset = cfg.PRESETS.get(name, {})
        for feat, mult in preset.get("weights_scale", {}).items():
            for pos in cfg.POSITIONS:
                s.weights[pos][feat] = round(s.weights[pos][feat] * mult, 4)
        add = preset.get("fixture_weight_add", 0.0)
        if add:
            s.fixture_weight = {p: round(min(0.8, max(0.0, v + add)), 4) for p, v in s.fixture_weight.items()}
        for key, value in preset.get("global", {}).items():
            setattr(s, key, float(value))
        return s

    def diff(self, other: ModelSettings) -> dict:
        """Nested dict of the values in ``self`` that differ from ``other``."""
        mine, theirs = asdict(self), asdict(other)
        out: dict = {}
        for key, value in mine.items():
            if isinstance(value, dict):
                sub: dict = {}
                for k, v in value.items():
                    if isinstance(v, dict):
                        inner = {f: x for f, x in v.items() if abs(x - theirs[key][k][f]) > 1e-9}
                        if inner:
                            sub[k] = inner
                    elif abs(v - theirs[key][k]) > 1e-9:
                        sub[k] = v
                if sub:
                    out[key] = sub
            elif abs(value - theirs[key]) > 1e-9:
                out[key] = value
        return out

    def to_query(self) -> str:
        """Compact URL-safe token: base64 of the diff from the defaults ('' if default)."""
        delta = self.diff(ModelSettings())
        if not delta:
            return ""
        raw = json.dumps(delta, separators=(",", ":"), sort_keys=True).encode()
        return base64.urlsafe_b64encode(zlib.compress(raw, 9)).decode().rstrip("=")

    @classmethod
    def from_query(cls, token: str) -> ModelSettings:
        """Inverse of :meth:`to_query`. Raises ``ValueError`` on a malformed token."""
        if not token:
            return cls()
        try:
            padded = token + "=" * (-len(token) % 4)
            delta = json.loads(zlib.decompress(base64.urlsafe_b64decode(padded)))
        except Exception as exc:  # binascii.Error, zlib.error, JSONDecodeError
            raise ValueError("Invalid model-settings token") from exc
        return cls.from_json(json.dumps(delta))

    def matches_preset(self) -> str | None:
        """Name of the preset these settings equal, if any."""
        for name in cfg.PRESETS:
            if not self.diff(ModelSettings.from_preset(name)):
                return name
        return None


# --------------------------------------------------------------------------- #
# Normalisation & quality
# --------------------------------------------------------------------------- #
def normalise_features(df: pd.DataFrame) -> pd.DataFrame:
    """Add ``n_<feature>`` columns: each metric scaled 0-1 within position."""
    df = df.copy()
    for pos in cfg.POSITIONS:
        mask = df["position"] == pos
        ref_mask = mask & (df["minutes"] >= cfg.MIN_MINUTES_FOR_NORM)
        if ref_mask.sum() < 10:  # season start: use everyone in the position
            ref_mask = mask
        for feat, meta in cfg.FEATURES.items():
            ref = df.loc[ref_mask, feat].astype(float)
            values = df.loc[mask, feat].astype(float)
            median = ref.median() if ref.notna().any() else 0.0
            values = values.fillna(median)
            lo, hi = ref.quantile(0.05), ref.quantile(0.95)
            if not np.isfinite(lo) or not np.isfinite(hi) or hi - lo < 1e-9:
                norm = pd.Series(0.0, index=values.index)
            else:
                norm = ((values - lo) / (hi - lo)).clip(0, 1)
            if not meta["higher_better"]:
                norm = 1.0 - norm
            df.loc[mask, f"n_{feat}"] = norm
    return df


def quality_score(df: pd.DataFrame, weights: dict[str, dict[str, float]]) -> pd.Series:
    """Weighted average of normalised features using per-position weights."""
    q = pd.Series(0.5, index=df.index)
    for pos in cfg.POSITIONS:
        mask = df["position"] == pos
        w = weights.get(pos, {})
        total = sum(max(v, 0) for v in w.values())
        if total <= 0:
            continue
        acc = sum(df.loc[mask, f"n_{f}"] * max(w.get(f, 0), 0) for f in cfg.FEATURES)
        q.loc[mask] = acc / total
    return q


def score_breakdown(row: pd.Series, weights: dict[str, dict[str, float]]) -> pd.DataFrame:
    """Contribution of each metric to one player's quality score (for charts)."""
    w = weights[row["position"]]
    total = sum(max(v, 0) for v in w.values()) or 1.0
    recs = []
    for feat, meta in cfg.FEATURES.items():
        weight = max(w.get(feat, 0), 0)
        if weight == 0:
            continue
        recs.append(
            {
                "metric": meta["label"],
                "raw": row.get(feat, np.nan),
                "normalised": row.get(f"n_{feat}", 0.0),
                "weight": weight / total,
                "contribution": row.get(f"n_{feat}", 0.0) * weight / total,
            }
        )
    return pd.DataFrame(recs).sort_values("contribution", ascending=False)


# --------------------------------------------------------------------------- #
# Predictions
# --------------------------------------------------------------------------- #
def availability_by_horizon(a0: pd.Series, status: pd.Series, k: int) -> pd.Series:
    """Chance of playing ``k`` GWs ahead (k=0 is the next GW).

    Injured/suspended/doubtful players are assumed to recover linearly over
    ``RECOVERY_GWS`` gameweeks; players who left the club never recover.
    """
    if k == 0:
        return a0
    recovered = a0 + (1 - a0) * min(1.0, k / cfg.RECOVERY_GWS)
    return recovered.where(~status.isin(cfg.PERMANENT_UNAVAILABLE), 0.0)


def predict(
    metrics: pd.DataFrame,
    team_fix: pd.DataFrame,
    upcoming_gws: list[int],
    settings: ModelSettings,
    n_finished: int,
) -> pd.DataFrame:
    """Add predictions to the metrics frame.

    New columns: ``quality``, ``xp_<gw>`` for each of the next 5 GWs,
    ``pred_next`` (next GW), ``pred_next5``, ``pred_per_m`` and position ranks.
    """
    df = normalise_features(metrics)
    df["quality"] = quality_score(df, settings.weights)
    df["minutes_factor"] = df["mins_rel"].clip(0, 1) ** settings.minutes_exponent

    horizon = upcoming_gws[:5]
    data_weight = float(np.clip(n_finished / cfg.BLEND_FULL_AT_GW, 0, 1))

    # FPL's ep_next per fixture *without* availability baked in (fallback model)
    safe_a0 = df["availability"].replace(0, np.nan)
    ep_per_fix = np.where(df["n_fix_next"] > 0, df["ep_next"] / df["n_fix_next"].replace(0, np.nan), np.nan)
    ep_base = pd.Series(ep_per_fix, index=df.index) / safe_a0
    ep_base = ep_base.fillna(df["ppg"]).clip(lower=0)

    upside = df["position"].map(settings.upside).astype(float)
    fw = df["position"].map(settings.fixture_weight).astype(float)

    df["pred_next5"] = 0.0
    for k, gw in enumerate(horizon):
        a_k = availability_by_horizon(df["availability"], df["status"], k)
        fx = team_fix[team_fix["gw"] == gw]
        # Sum over 0, 1 or 2 fixtures this GW (blank / single / double)
        model_k = pd.Series(0.0, index=df.index)
        fallback_k = pd.Series(0.0, index=df.index)
        for _, group in fx.groupby("team"):
            team_mask = df["team"] == group["team"].iloc[0]
            for ease in group["ease"]:
                per_fix = cfg.APPEARANCE_POINTS + upside[team_mask] * (
                    (1 - fw[team_mask]) * df.loc[team_mask, "quality"] + fw[team_mask] * ease
                )
                model_k[team_mask] += per_fix * a_k[team_mask] * df.loc[team_mask, "minutes_factor"]
                fallback_k[team_mask] += ep_base[team_mask] * (0.7 + 0.6 * ease) * a_k[team_mask]
        xp = data_weight * model_k + (1 - data_weight) * fallback_k
        if k == 0 and data_weight < 1:
            # For the very next GW FPL's own ep_next is the best fallback
            xp = data_weight * model_k + (1 - data_weight) * df["ep_next"]
        df[f"xp_{gw}"] = xp.round(2)
        df["pred_next5"] += xp

    first = horizon[0] if horizon else None
    df["pred_next"] = df[f"xp_{first}"] if first is not None else 0.0
    df["pred_next5"] = df["pred_next5"].round(2)
    df["pred_per_m"] = (df["pred_next5"] / df["price"]).round(3)
    df["rank_pos_next"] = df.groupby("position")["pred_next"].rank(ascending=False, method="min").astype(int)
    df["rank_pos_next5"] = df.groupby("position")["pred_next5"].rank(ascending=False, method="min").astype(int)
    df["data_weight"] = data_weight
    return df
