# Changelog

All notable changes. Format: [Keep a Changelog](https://keepachangelog.com/), versions follow SemVer.

## [Unreleased]

### Fixed
- Missing player photos (Alisson and about a third of the squad lists). The Premier League's
  2025/26 image CDN is now used first, the legacy path second, and a neutral silhouette when a
  player has no photo at all. Each photo is checked once and remembered for a day (`ui/photos.py`).

### Added
- Player photo column next to the club badge in the Explorer, My Team and Optimal Squad tables.

## [2.0.0] - 2026-12-18

### Predictions
- **No change to the numbers.** The golden tests pin v1's outputs on recorded GW15 data: top-20
  rankings, totals, the optimal squad (objective 380.838), best XI and transfer suggestions.
  The refactored pipeline reproduces them exactly (`scripts/update_golden.py` regenerates an
  identical `baseline.json`).
- Presets only change weights you can already change by hand; "Balanced" is the v1 default.

### Added
- **Action centre** on the Dashboard: deadline in your local time, squad alerts, best single
  transfer with hit maths, captain/vice, bench order and a chip hint, each with a one-line "because".
- **Planner & Chips**: a beam-search transfer plan over 3–5 GWs (banking vs using free
  transfers, optional hits), plus the best GW for each remaining chip (Free Hit via one MILP per GW).
- **Compare Players** (2–4), **Watchlist** with change alerts, **Mini-league** effective ownership.
- **Model presets** (Balanced, Form, Fixtures, Nailed, Differential), and an **Advanced settings**
  dialog with a live top-10 diff, JSON export and import.
- Shareable URLs: team, preset, custom settings, colour-blind FDR and watchlist go in the query string.
- Explorer: saved views, column picker, multi-select into Compare or Watchlist.
- **Model History**: calibration chart, accuracy by position, presets backtest (snapshots per preset).
- **Onboarding** for first-time visitors: how to find your team ID, with a sample team.
- Optional remote history store: any SQLAlchemy URL in secrets (`[history] url`).

### Changed
- **New design system ("Matchday programme")**: tokens in `ui/theme.py` drive the CSS, the
  Plotly light and dark templates, and `.streamlit/config.toml`. Light and dark themes, condensed
  display headings, card and pitch components, and a responsive layout down to 390px.
- **Accessibility**: every text/background pair passes WCAG AA, and CI checks it. FDR always shows
  its number and has a colour-blind palette. Status is shown as text plus icon, not emoji alone.
  Headings are semantic, each chart has a text summary and a "Show data" table, and
  `prefers-reduced-motion` is respected.
- **Architecture**: `fpl/` is now pure Python (no Streamlit). `appkit/` holds caching and state,
  `ui/` the components, and `views/` the pages. The API client raises typed errors, so "FPL is
  updating" shows a retry message instead of a traceback.
- Ownership and momentum tags are vectorised. The "why" explanations for ~700 players take ~0.07s.
- History table keyed by (GW, preset, player). v1 databases migrate automatically.

### Tooling
- `pyproject.toml` with ruff, mypy, pytest. A locked `requirements.txt` is generated with uv.
- 119 tests (unit, golden, AppTest smoke tests on every page, with and without API errors),
  all offline. Coverage of `fpl/` is 94%.
- pre-commit hooks, a GitHub Actions CI workflow, and scripts for fixtures, golden output, theme
  sync and packaging.

## [1.0.0]
- First version: seven pages, a weighted model, PuLP optimiser and SQLite history.
