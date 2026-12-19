"""Central configuration: model weights, thresholds and display constants.

Everything that tunes the scoring model lives here so it can be tweaked in
one place. The sidebar "Model settings" expander starts from these defaults
and lets you override them per session.
"""

from __future__ import annotations

# --------------------------------------------------------------------------- #
# API
# --------------------------------------------------------------------------- #
API_BASE = "https://fantasy.premierleague.com/api"
CACHE_TTL_SECONDS = 60 * 60  # 1 hour for every API call
REQUEST_TIMEOUT = 20

# --------------------------------------------------------------------------- #
# Positions
# --------------------------------------------------------------------------- #
POSITIONS: list[str] = ["GK", "DEF", "MID", "FWD"]
POSITION_MAP: dict[int, str] = {1: "GK", 2: "DEF", 3: "MID", 4: "FWD"}
SQUAD_LIMITS: dict[str, int] = {"GK": 2, "DEF": 5, "MID": 5, "FWD": 3}
# Valid starting XI bounds per position (FPL formation rules)
XI_MIN: dict[str, int] = {"GK": 1, "DEF": 3, "MID": 2, "FWD": 1}
XI_MAX: dict[str, int] = {"GK": 1, "DEF": 5, "MID": 5, "FWD": 3}
MAX_PER_CLUB = 3
DEFAULT_BUDGET = 100.0
TRANSFER_HIT = 4  # points deducted per transfer beyond your free transfers
MAX_FREE_TRANSFERS = 5

# --------------------------------------------------------------------------- #
# Model features
# --------------------------------------------------------------------------- #
# Each feature is normalised to 0-1 *within its position* and then combined
# with the per-position weights below. `True` = higher is better,
# `False` = lower is better (inverted after normalisation).
FEATURES: dict[str, dict] = {
    "form5": {"label": "Form (last 5 played)", "higher_better": True},
    "xg90": {"label": "xG / 90", "higher_better": True},
    "xa90": {"label": "xA / 90", "higher_better": True},
    "ict90": {"label": "ICT index / 90", "higher_better": True},
    "bps90": {"label": "BPS / 90", "higher_better": True},
    "cs_rate": {"label": "Clean-sheet rate", "higher_better": True},
    "xgc90": {"label": "xG conceded / 90", "higher_better": False},
    "saves90": {"label": "Saves / 90", "higher_better": True},
    "dc90": {"label": "Defensive contribution / 90", "higher_better": True},
    "ep_next": {"label": "FPL ep_next", "higher_better": True},
    "ppg": {"label": "Points per game (season)", "higher_better": True},
}

# Per-position weights. They do not need to sum to 1 (the model divides by
# the total), so think of them as relative importance.
#   GK  -> saves + clean sheets dominate
#   DEF -> clean sheets, xGC and fixtures matter most, some attacking returns
#   MID -> balanced attacking profile
#   FWD -> xG is king
DEFAULT_WEIGHTS: dict[str, dict[str, float]] = {
    "GK": {
        "form5": 0.15,
        "xg90": 0.00,
        "xa90": 0.00,
        "ict90": 0.05,
        "bps90": 0.15,
        "cs_rate": 0.25,
        "xgc90": 0.15,
        "saves90": 0.15,
        "dc90": 0.00,
        "ep_next": 0.10,
        "ppg": 0.10,
    },
    "DEF": {
        "form5": 0.15,
        "xg90": 0.08,
        "xa90": 0.08,
        "ict90": 0.05,
        "bps90": 0.10,
        "cs_rate": 0.20,
        "xgc90": 0.12,
        "saves90": 0.00,
        "dc90": 0.08,
        "ep_next": 0.10,
        "ppg": 0.06,
    },
    "MID": {
        "form5": 0.20,
        "xg90": 0.18,
        "xa90": 0.15,
        "ict90": 0.10,
        "bps90": 0.06,
        "cs_rate": 0.02,
        "xgc90": 0.00,
        "saves90": 0.00,
        "dc90": 0.04,
        "ep_next": 0.13,
        "ppg": 0.12,
    },
    "FWD": {
        "form5": 0.20,
        "xg90": 0.28,
        "xa90": 0.10,
        "ict90": 0.10,
        "bps90": 0.05,
        "cs_rate": 0.00,
        "xgc90": 0.00,
        "saves90": 0.00,
        "dc90": 0.02,
        "ep_next": 0.13,
        "ppg": 0.12,
    },
}

# How much the fixture (opponent difficulty) drives the per-match score,
# versus the player's own quality. Defenders/keepers depend more on fixtures.
DEFAULT_FIXTURE_WEIGHT: dict[str, float] = {"GK": 0.40, "DEF": 0.40, "MID": 0.25, "FWD": 0.25}

# Points above the 2-point appearance baseline that a "perfect" score
# (quality 1.0 in an easiest-possible fixture) is worth, per position.
# This converts the 0-1 score into an expected-points scale.
DEFAULT_UPSIDE: dict[str, float] = {"GK": 3.5, "DEF": 4.5, "MID": 6.0, "FWD": 6.0}
APPEARANCE_POINTS = 2.0

# Global model knobs
DEFAULT_GLOBAL: dict[str, float] = {
    "home_advantage": 0.3,  # FDR is lowered by this at home, raised away
    "minutes_exponent": 1.0,  # minutes factor = reliability ** exponent (higher = harsher)
    "recency_weight": 0.5,  # share of last-5-GW per-90 stats vs whole season
    "bench_weight": 0.10,  # optimiser: value of bench points relative to XI
}

# --------------------------------------------------------------------------- #
# Presets
# --------------------------------------------------------------------------- #
# Each preset is a set of *overrides* on the defaults above. Keys:
#   "weights_scale": {feature: multiplier}   applied to every position
#   "fixture_weight_add": float              added to every position (clipped 0-0.8)
#   "global": {name: value}                  replaces DEFAULT_GLOBAL entries
PRESETS: dict[str, dict] = {
    "balanced": {
        "label": "Balanced",
        "icon": ":material/balance:",
        "help": "The default model: quality, fixtures and minutes in proportion.",
    },
    "form": {
        "label": "Form-chaser",
        "icon": ":material/local_fire_department:",
        "help": "Leans on the last 5 gameweeks: recent form and recent per-90 rates count more.",
        "weights_scale": {"form5": 2.0, "ppg": 0.5},
        "global": {"recency_weight": 0.8},
    },
    "fixtures": {
        "label": "Fixture-focused",
        "icon": ":material/calendar_month:",
        "help": "Opponent difficulty drives more of each match score; home advantage counts more.",
        "fixture_weight_add": 0.2,
        "global": {"home_advantage": 0.45},
    },
    "nailed": {
        "label": "Safe / nailed",
        "icon": ":material/verified_user:",
        "help": "Punishes rotation hard (minutes factor squared) and values steady points per game.",
        "weights_scale": {"ppg": 1.5, "bps90": 1.3},
        "global": {"minutes_exponent": 2.0},
    },
    "differential": {
        "label": "Differential hunter",
        "icon": ":material/radar:",
        "help": "Ranks by underlying attacking threat (xG, xA) and discounts FPL's own ep_next and "
        "points per game, which mostly follow already-popular players.",
        "weights_scale": {"xg90": 1.6, "xa90": 1.6, "ep_next": 0.3, "ppg": 0.4},
        "global": {"recency_weight": 0.65},
    },
}
DEFAULT_PRESET = "balanced"

# Season-start handling: model output is blended with FPL's ep_next until this
# many gameweeks have been completed.
BLEND_FULL_AT_GW = 4
# Per-90 stats are shrunk towards zero with this many "phantom" minutes so a
# player with one 20-minute cameo and a goal does not top the xG/90 chart.
PER90_SHRINK_MINUTES = 180
# Players need this many season minutes to define the normalisation range.
MIN_MINUTES_FOR_NORM = 90
# How many finished GWs of live data to fetch to compute "last 5 played".
RECENT_GWS_TO_FETCH = 8
FORM_WINDOW = 5

# --------------------------------------------------------------------------- #
# Tags & thresholds
# --------------------------------------------------------------------------- #
OWNERSHIP_TEMPLATE = 25.0
OWNERSHIP_POPULAR = 10.0
OWNERSHIP_DIFFERENTIAL = 5.0
# Net transfers this GW as % of all managers that typically moves price
PRICE_RISE_NET_PCT = 0.40
PRICE_FALL_NET_PCT = -0.40

# Weak-spot flags (My Team)
FLAG_LOW_FORM = 2.5  # avg points over last 5 played
FLAG_BAD_FIXTURE_FDR = 3.6  # avg adjusted FDR over next 3
FLAG_ROTATION = 0.60  # minutes reliability below this = rotation risk
FLAG_DOUBTFUL_CHANCE = 75  # chance of playing below this = doubt

# Availability multipliers used when chance_of_playing is null
STATUS_AVAILABILITY: dict[str, float] = {
    "a": 1.0,  # available
    "d": 0.5,  # doubtful
    "i": 0.0,  # injured
    "s": 0.0,  # suspended
    "u": 0.0,  # unavailable (left club etc.)
    "n": 0.0,  # not eligible (on loan to opponent etc.)
}
# Statuses that never recover within the horizon
PERMANENT_UNAVAILABLE = {"u", "n"}
# Injured/suspended players are assumed to recover linearly over this many GWs
RECOVERY_GWS = 4

# --------------------------------------------------------------------------- #
# Display
# --------------------------------------------------------------------------- #
# Official FPL fixture-difficulty colours
FDR_COLOURS: dict[int, str] = {
    1: "#257d5a",
    2: "#00ff85",
    3: "#ebebe4",
    4: "#ff1751",
    5: "#80072d",
}
FDR_TEXT_COLOURS: dict[int, str] = {1: "#ffffff", 2: "#1a1a1a", 3: "#1a1a1a", 4: "#ffffff", 5: "#ffffff"}

# Primary club colours (short name -> hex). Unknown teams fall back to grey.
TEAM_COLOURS: dict[str, str] = {
    "ARS": "#EF0107",
    "AVL": "#670E36",
    "BOU": "#DA291C",
    "BRE": "#E30613",
    "BHA": "#0057B8",
    "BUR": "#6C1D45",
    "CHE": "#034694",
    "COV": "#59CBE8",
    "CRY": "#1B458F",
    "EVE": "#003399",
    "FUL": "#1a1a1a",
    "HUL": "#F5A12D",
    "IPS": "#3A64A3",
    "LEE": "#FFCD00",
    "LEI": "#003090",
    "LIV": "#C8102E",
    "LUT": "#F78F1E",
    "MCI": "#6CABDD",
    "MUN": "#DA291C",
    "NEW": "#241F20",
    "NFO": "#DD0000",
    "SHU": "#EE2737",
    "SOU": "#D71920",
    "SUN": "#EB172B",
    "TOT": "#132257",
    "WHU": "#7A263A",
    "WOL": "#FDB913",
}
BADGE_URL = "https://resources.premierleague.com/premierleague/badges/70/t{code}.png"
# Player photos: the 2025/26 CDN first, the legacy path as a fallback (see ui/photos.py).
PHOTO_URLS = (
    "https://resources.premierleague.com/premierleague25/photos/players/110x140/{code}.png",
    "https://resources.premierleague.com/premierleague/photos/players/110x140/p{code}.png",
)
PHOTO_URL = PHOTO_URLS[0]
# Neutral head-and-shoulders silhouette shown when no photo exists.
PHOTO_PLACEHOLDER = (
    "data:image/svg+xml;charset=utf-8,"
    "%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 110 140'%3E"
    "%3Ccircle cx='55' cy='50' r='26' fill='%23a9a3ad'/%3E"
    "%3Cpath d='M8 140c2-36 22-52 47-52s45 16 47 52z' fill='%23a9a3ad'/%3E%3C/svg%3E"
)

FPL_PURPLE = "#37003c"
FPL_GREEN = "#00ff85"
FPL_PINK = "#e90052"
