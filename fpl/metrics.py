"""Per-player and per-team metrics derived from raw FPL data.

Nothing here is a prediction yet - this module turns raw API data into
clean, comparable numbers (form, per-90 rates, fixture difficulty, tags).
:mod:`fpl.model` then combines them into predicted points.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

import config as cfg


# --------------------------------------------------------------------------- #
# Fixtures
# --------------------------------------------------------------------------- #
def team_fixture_table(
    fixtures: pd.DataFrame,
    teams: pd.DataFrame,
    gws: list[int],
    home_advantage: float = cfg.DEFAULT_GLOBAL["home_advantage"],
) -> pd.DataFrame:
    """One row per (team, fixture) for the given gameweeks.

    FPL gives each side of a fixture its own difficulty (1 = easiest,
    5 = hardest). Playing at home is easier, so we subtract
    ``home_advantage`` at home and add it away to get ``adj_fdr``.
    ``ease`` rescales adjusted FDR to 0 (hardest) .. 1 (easiest).

    A team with two rows in a GW has a double gameweek; a team with no rows
    in a GW has a blank.
    """
    cols = ["team", "gw", "opp", "opp_short", "is_home", "fdr", "adj_fdr", "ease", "kickoff"]
    if fixtures.empty or not gws:
        return pd.DataFrame(columns=cols)
    fx = fixtures[fixtures["event"].isin(gws)]
    short = teams.set_index("id")["short_name"].to_dict()

    home = pd.DataFrame(
        {
            "team": fx["team_h"],
            "gw": fx["event"],
            "opp": fx["team_a"],
            "is_home": True,
            "fdr": fx["team_h_difficulty"],
            "kickoff": fx["kickoff_time"],
        }
    )
    away = pd.DataFrame(
        {
            "team": fx["team_a"],
            "gw": fx["event"],
            "opp": fx["team_h"],
            "is_home": False,
            "fdr": fx["team_a_difficulty"],
            "kickoff": fx["kickoff_time"],
        }
    )
    out = pd.concat([home, away], ignore_index=True)
    out["gw"] = out["gw"].astype(int)
    out["opp_short"] = out["opp"].map(short)
    out["adj_fdr"] = out["fdr"] + np.where(out["is_home"], -home_advantage, home_advantage)
    # FDR realistically spans 2..5; map 1.5 -> 1.0 ease and 5.5 -> 0.0 ease
    out["ease"] = ((5.5 - out["adj_fdr"]) / 4.0).clip(0, 1)
    return out.sort_values(["team", "gw", "kickoff"])[cols].reset_index(drop=True)


def fixture_label(opp_short: str, is_home: bool) -> str:
    """FPL-style label: upper case at home ``ARS (H)``, lower case away ``ars (a)``."""
    return f"{opp_short} (H)" if is_home else f"{opp_short.lower()} (a)"


def team_fixture_summary(team_fix: pd.DataFrame, upcoming_gws: list[int], team_ids: list[int]) -> pd.DataFrame:
    """Per-team fixture summary over the upcoming gameweeks.

    Columns: fdr3 / fdr5 (average adjusted FDR over the next 3 / 5 GWs,
    counting every fixture, with blanks ignored), fixtures in the next GW,
    blank / double flags and a readable "next 5" string.
    """
    rows = []
    gw3, gw5 = upcoming_gws[:3], upcoming_gws[:5]
    for team in team_ids:
        tf = team_fix[team_fix["team"] == team]
        n_next = int((tf["gw"] == upcoming_gws[0]).sum()) if upcoming_gws else 0
        per_gw = tf.groupby("gw").size()
        f3 = tf[tf["gw"].isin(gw3)]
        f5 = tf[tf["gw"].isin(gw5)]
        labels = []
        for gw in gw5:
            g = tf[tf["gw"] == gw]
            labels.append(
                "BLANK" if g.empty else " + ".join(fixture_label(r.opp_short, r.is_home) for r in g.itertuples())
            )
        rows.append(
            {
                "team": team,
                "fdr3": f3["adj_fdr"].mean() if not f3.empty else np.nan,
                "fdr5": f5["adj_fdr"].mean() if not f5.empty else np.nan,
                "n_fix_next": n_next,
                "fixtures_next5": len(f5),
                "blank_next": n_next == 0,
                "double_next": n_next >= 2,
                "blanks_5": int(sum(per_gw.get(gw, 0) == 0 for gw in gw5)),
                "doubles_5": int(sum(per_gw.get(gw, 0) >= 2 for gw in gw5)),
                "next_opp": labels[0] if labels else "",
                "next_fdr": float(tf.loc[tf["gw"] == upcoming_gws[0], "fdr"].mean()) if n_next else np.nan,
                "next5_str": " | ".join(labels),
            }
        )
    return pd.DataFrame(rows)


def team_fixture_counts(fixtures: pd.DataFrame, gws: list[int]) -> pd.DataFrame:
    """Number of fixtures each team played in each of ``gws`` (wide: team x gw)."""
    fx = fixtures[fixtures["event"].isin(gws)]
    long = pd.concat(
        [
            fx[["team_h", "event"]].rename(columns={"team_h": "team", "event": "gw"}),
            fx[["team_a", "event"]].rename(columns={"team_a": "team", "event": "gw"}),
        ]
    )
    if long.empty:
        return pd.DataFrame()
    return long.groupby(["team", "gw"]).size().unstack(fill_value=0)


# --------------------------------------------------------------------------- #
# Player metrics
# --------------------------------------------------------------------------- #
def _per90(total: pd.Series, minutes: pd.Series) -> pd.Series:
    """Per-90 rate shrunk towards zero for small samples.

    Adding ``PER90_SHRINK_MINUTES`` phantom minutes stops a 10-minute cameo
    with a goal from looking like a 9 goals/90 striker.
    """
    return total.astype(float) * 90.0 / (minutes.astype(float) + cfg.PER90_SHRINK_MINUTES)


def recent_metrics(
    players: pd.DataFrame,
    live: pd.DataFrame,
    fixture_counts: pd.DataFrame,
    finished_gws: list[int],
) -> pd.DataFrame:
    """Form and minutes metrics from the last few finished gameweeks.

    - ``form5``: average points over the player's last 5 *appearances*
      (GWs with minutes > 0) within the fetched window.
    - ``mins_rel``: minutes played / minutes possible over the last 5 GWs.
      "Possible" = 90 x number of fixtures the team had (so DGWs count 180).
    - ``r_*``: sums of underlying stats over the last 5 GWs, used for
      recency-weighted per-90 rates.
    """
    out = pd.DataFrame({"id": players["id"]})
    window = finished_gws[-cfg.FORM_WINDOW :]
    if live.empty or not window:
        out["form5"] = 0.0
        out["apps5"] = 0
        out["mins_rel"] = np.nan
        for c in ["r_minutes", "r_xg", "r_xa", "r_xgc", "r_ict", "r_bps", "r_saves", "r_dc", "r_cs"]:
            out[c] = 0.0
        return out

    played = live[live["minutes"] > 0].sort_values("gw")
    last5_played = played.groupby("id").tail(cfg.FORM_WINDOW)
    form = last5_played.groupby("id")["total_points"].agg(["mean", "count"])
    out = out.merge(
        form.rename(columns={"mean": "form5", "count": "apps5"}), left_on="id", right_index=True, how="left"
    )

    win = live[live["gw"].isin(window)]
    sums = win.groupby("id").agg(
        r_minutes=("minutes", "sum"),
        r_xg=("expected_goals", "sum"),
        r_xa=("expected_assists", "sum"),
        r_xgc=("expected_goals_conceded", "sum"),
        r_ict=("ict_index", "sum"),
        r_bps=("bps", "sum"),
        r_saves=("saves", "sum"),
        r_dc=("defensive_contribution", "sum"),
        r_cs=("clean_sheets", "sum"),
    )
    out = out.merge(sums, left_on="id", right_index=True, how="left")

    # Minutes possible depends on how many matches the player's team had
    if not fixture_counts.empty:
        cols = [g for g in window if g in fixture_counts.columns]
        possible = fixture_counts[cols].sum(axis=1) * 90
        team_possible = players.set_index("id")["team"].map(possible)
        out["mins_possible"] = out["id"].map(team_possible).fillna(0)
    else:
        out["mins_possible"] = 90 * len(window)
    out["mins_rel"] = np.where(
        out["mins_possible"] > 0, out["r_minutes"].fillna(0) / out["mins_possible"].replace(0, np.nan), np.nan
    )
    out["mins_rel"] = pd.to_numeric(out["mins_rel"], errors="coerce").clip(0, 1)
    out["form5"] = out["form5"].fillna(0.0)
    out["apps5"] = out["apps5"].fillna(0).astype(int)
    fill_cols = [c for c in out.columns if c.startswith("r_")]
    out[fill_cols] = out[fill_cols].fillna(0.0)
    return out.drop(columns=["mins_possible"])


def ownership_tag(selected_pct: float) -> str:
    """Template (>25%), Popular (10-25%), Differential (<5%), else Balanced."""
    if selected_pct > cfg.OWNERSHIP_TEMPLATE:
        return "Template"
    if selected_pct >= cfg.OWNERSHIP_POPULAR:
        return "Popular"
    if selected_pct < cfg.OWNERSHIP_DIFFERENTIAL:
        return "Differential"
    return "Balanced"


def momentum_tag(net_pct: float) -> str:
    """Rough price-change signal from net transfers as % of all managers."""
    if net_pct >= cfg.PRICE_RISE_NET_PCT:
        return "▲ Likely rise"
    if net_pct >= cfg.PRICE_RISE_NET_PCT / 2:
        return "↗ Rising"
    if net_pct <= cfg.PRICE_FALL_NET_PCT:
        return "▼ Likely fall"
    if net_pct <= cfg.PRICE_FALL_NET_PCT / 2:
        return "↘ Falling"
    return "–"


def ownership_tags(selected_pct: pd.Series) -> pd.Series:
    """Vectorised :func:`ownership_tag` (same thresholds, same labels)."""
    s = selected_pct.astype(float)
    out = np.select(
        [s > cfg.OWNERSHIP_TEMPLATE, s >= cfg.OWNERSHIP_POPULAR, s < cfg.OWNERSHIP_DIFFERENTIAL],
        ["Template", "Popular", "Differential"],
        default="Balanced",
    )
    return pd.Series(out, index=selected_pct.index, dtype=object)


def momentum_tags(net_pct: pd.Series) -> pd.Series:
    """Vectorised :func:`momentum_tag`."""
    s = net_pct.astype(float)
    out = np.select(
        [
            s >= cfg.PRICE_RISE_NET_PCT,
            s >= cfg.PRICE_RISE_NET_PCT / 2,
            s <= cfg.PRICE_FALL_NET_PCT,
            s <= cfg.PRICE_FALL_NET_PCT / 2,
        ],
        ["▲ Likely rise", "↗ Rising", "▼ Likely fall", "↘ Falling"],
        default="–",
    )
    return pd.Series(out, index=net_pct.index, dtype=object)


def base_availability(players: pd.DataFrame) -> pd.Series:
    """Probability of playing next GW (0-1).

    Uses ``chance_of_playing_next_round`` when FPL publishes one, otherwise
    maps the status flag (a/d/i/s/u/n) to a probability.
    """
    from_status = players["status"].map(cfg.STATUS_AVAILABILITY).fillna(1.0)
    chance = players["chance_of_playing_next_round"] / 100.0
    return chance.where(chance.notna(), from_status).clip(0, 1)


def compute_player_metrics(
    players: pd.DataFrame,
    recent: pd.DataFrame,
    team_summary: pd.DataFrame,
    total_managers: int,
    n_finished: int,
    recency_weight: float = cfg.DEFAULT_GLOBAL["recency_weight"],
    last_season: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Assemble every metric for every player in one DataFrame.

    Args:
        players: output of :func:`fpl.data.players_frame`.
        recent: output of :func:`recent_metrics`.
        team_summary: output of :func:`team_fixture_summary`.
        total_managers: ``bootstrap['total_players']`` (for transfer %).
        n_finished: number of finished gameweeks this season.
        recency_weight: share of last-5-GW per-90 vs whole-season per-90.
        last_season: optional last-season totals (early-season blending).
    """
    df = players.merge(recent, on="id", how="left").merge(team_summary, on="team", how="left")

    # ---- Season totals, optionally padded with last season early on ------ #
    season = {
        "minutes": df["minutes"].astype(float),
        "xg": df["expected_goals"],
        "xa": df["expected_assists"],
        "xgc": df["expected_goals_conceded"],
        "ict": df["ict_index"],
        "bps": df["bps"].astype(float),
        "saves": df["saves"].astype(float),
        "dc": df["defensive_contribution"].astype(float),
        "cs": df["clean_sheets"].astype(float),
        "starts": df["starts"].astype(float),
    }
    df["ls_blend"] = 0.0
    if last_season is not None and not last_season.empty and n_finished < 6:
        # Prior weight fades from 1 (pre-season) to 0 after 6 GWs
        k = max(0.0, 1.0 - n_finished / 6.0)
        ls = df[["id"]].merge(last_season, on="id", how="left").fillna(0)
        mapping = {
            "minutes": "ls_minutes",
            "xg": "ls_xg",
            "xa": "ls_xa",
            "xgc": "ls_xgc",
            "ict": "ls_ict",
            "bps": "ls_bps",
            "saves": "ls_saves",
            "dc": "ls_dc",
            "cs": "ls_cs",
            "starts": "ls_starts",
        }
        for key, col in mapping.items():
            season[key] = season[key] + k * ls[col].to_numpy()
        ls_ppg = np.where(ls["ls_starts"] > 0, ls["ls_points"] / ls["ls_starts"].replace(0, np.nan), 0)
        df["points_per_game"] = (1 - k) * df["points_per_game"] + k * np.nan_to_num(ls_ppg)
        df["ls_blend"] = k

    def blended(season_total: pd.Series, recent_total: pd.Series) -> pd.Series:
        """Recency-weighted per-90: mix last-5-GW rate with season rate."""
        s = _per90(season_total, season["minutes"])
        r = _per90(recent_total, df["r_minutes"])
        use_recent = df["r_minutes"] >= 180
        return np.where(use_recent, recency_weight * r + (1 - recency_weight) * s, s)

    df["xg90"] = blended(season["xg"], df["r_xg"])
    df["xa90"] = blended(season["xa"], df["r_xa"])
    df["xgi90"] = df["xg90"] + df["xa90"]
    df["ict90"] = blended(season["ict"], df["r_ict"])
    df["bps90"] = blended(season["bps"], df["r_bps"])
    df["saves90"] = blended(season["saves"], df["r_saves"])
    df["dc90"] = blended(season["dc"], df["r_dc"])
    df["bonus90"] = _per90(df["bonus"], df["minutes"])
    # xGC per 90 is only meaningful for players who actually play; others get
    # NaN and are later filled with the position median (neutral).
    xgc = blended(season["xgc"], df["r_xgc"])
    df["xgc90"] = np.where(season["minutes"] >= cfg.MIN_MINUTES_FOR_NORM, xgc, np.nan)
    # Clean sheets only count for players who play 60+, so divide by starts
    df["cs_rate"] = (season["cs"] / season["starts"].replace(0, np.nan)).fillna(0).clip(0, 1)
    df["ppg"] = df["points_per_game"]

    # ---- Minutes reliability ------------------------------------------------ #
    # Fallback before any GW is finished: season minutes / (90 * games so far)
    fallback_rel = (df["minutes"] / (90.0 * max(n_finished, 1))).clip(0, 1)
    df["mins_rel"] = df["mins_rel"].fillna(fallback_rel if n_finished else 0.75)

    # ---- Availability ------------------------------------------------------- #
    df["availability"] = base_availability(df)

    # ---- Value & ownership ---------------------------------------------------- #
    df["pts_per_m"] = df["total_points"] / df["price"]
    df["ownership_tag"] = ownership_tags(df["selected_by_percent"])
    df["net_transfers"] = df["transfers_in_event"] - df["transfers_out_event"]
    df["net_transfers_pct"] = df["net_transfers"] / max(total_managers, 1) * 100
    df["price_momentum"] = momentum_tags(df["net_transfers_pct"])

    # Teams with no upcoming fixtures in the window
    for col, default in [
        ("n_fix_next", 0),
        ("blank_next", True),
        ("double_next", False),
        ("blanks_5", 0),
        ("doubles_5", 0),
        ("fixtures_next5", 0),
    ]:
        df[col] = df[col].fillna(default)
    df["next_opp"] = df["next_opp"].fillna("BLANK")
    df["next5_str"] = df["next5_str"].fillna("")
    df["name"] = df["web_name"]
    return df
