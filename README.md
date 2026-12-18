# ⚽ FPL Assistant

A personal Streamlit app that suggests Fantasy Premier League players every gameweek,
using data from the free official FPL API (no key needed).

| Section | Page | What it does |
|---|---|---|
| This week | **Dashboard** | Action centre: deadline in your time zone, squad alerts, the best transfer (with hit maths), captain, bench order and a chip hint, each with a "because". Also top picks, captaincy, value and price movers. |
| | **My Team** | Your squad on a pitch, suggested XI, armband with reasons, weak-spot flags |
| | **Transfers** | Best 1- and 2-transfer moves within budget, position and 3-per-club rules, hits included |
| Research | **Player Explorer** | Filter and sort every player, saved views, column picker, multi-select into Compare or Watchlist |
| | **Compare Players** | 2–4 players side by side: xP by GW, head-to-head table, score breakdowns |
| | **Watchlist** | Players you track, with alerts for price, status, fixture and prediction changes |
| | **Fixture Ticker** | FDR grid for the next 3–8 GWs, numbers in every cell, optional colour-blind palette |
| Planning | **Planner & Chips** | Multi-GW transfer plan (banking vs using free transfers) and the best GW for each chip |
| | **Optimal Squad** | PuLP MILP for the best 15 (Wildcard / Free Hit) |
| | **Mini-league** | Effective ownership in your private leagues: differentials, threats and template picks |
| | **Model History** | Saved predictions vs actual points: rank correlation, calibration, preset backtest |

**Model presets** (Balanced, Form, Fixtures, Nailed, Differential) re-weight the same model in one
click. **Advanced settings** shows a live top-10 diff before you apply changes. Settings, team and
preset are kept in the URL, so a link reopens the same view.

## Run locally

Python 3.12 is used for development and CI (3.11+ should work).

```bash
cd Fantasy-PL
python -m venv .venv
# Windows:  .venv\Scripts\activate      macOS/Linux:  source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

With [uv](https://docs.astral.sh/uv/): `uv venv && uv pip install -r requirements.txt && uv run streamlit run app.py`.

The app opens at http://localhost:8501. Enter your **team ID** in the sidebar. It's the number in
your FPL points URL: `fantasy.premierleague.com/entry/1234567/event/16`.

To skip typing it each time, set an environment variable (`FPL_TEAM_ID=1234567`) or create
`.streamlit/secrets.toml` with `FPL_TEAM_ID = "1234567"`.

## Deploy for free on Streamlit Community Cloud

1. Push this folder to a **GitHub repository**. Public or private both work. `.gitignore` already
   excludes `.venv/`, the history database and secrets.
2. Go to <https://share.streamlit.io>, sign in with GitHub and click **Create app**.
3. Pick the repo and branch, set **Main file path** to `app.py`, and click **Deploy**.
4. Optional: under **Advanced settings → Secrets**, add `FPL_TEAM_ID = "1234567"`.

Community Cloud installs `requirements.txt` automatically. Its disk is **not persistent**: the
SQLite history and watchlist reset when the app restarts or sleeps. You have three options:

- Use **Export CSV** and **Import CSV** on the Model History page.
- Run the app locally.
- Point it at a database you control with a `[history] url = "..."` secret (any SQLAlchemy URL;
  see `.streamlit/secrets.toml.example`). Add the database driver to `requirements.txt` too.

## Privacy

Your team ID is only sent to the official FPL API (`fantasy.premierleague.com`). The app has no
analytics and no accounts. Everything it saves stays in `data/`, unless you configure your own
database as described above.

## How the model works

All weights live in `config.py`. Pick a preset in the sidebar, or tune every weight under **Advanced settings**.

1. **Metrics** (`fpl/metrics.py`), computed for every player:
   - form: average points over the last 5 appearances
   - minutes reliability: minutes played ÷ minutes possible over the last 5 GWs, where a double
     gameweek counts as 180 possible minutes
   - availability: chance of playing, or the status flag
   - per-90 rates: xG, xA, xGI, xGC, saves, defensive contributions, BPS, bonus and ICT. These
     blend the last 5 GWs with the whole season and are shrunk for small samples.
   - clean-sheet rate: clean sheets ÷ starts
   - fixture difficulty: average FDR over the next 3 and next 5 GWs, adjusted for home/away,
     with blanks and doubles detected
   - value: points per £m and predicted points per £m
   - ownership tags: Template above 25%, Popular 10–25%, Balanced 5–10%, Differential below 5%
   - price momentum: net transfers this GW as a share of all managers
   - FPL's own `ep_next`
2. **Model** (`fpl/model.py`):
   - Each metric is normalised to 0–1 within its position.
   - A weighted average with per-position weights gives a **quality** score.
   - Each fixture scores `2 + upside × ((1 − fixture weight) × quality + fixture weight × ease)`.
   - That score is multiplied by availability (injured players are assumed to recover over the
     following GWs) and by `minutes reliability ^ exponent`.
   - Fixtures are summed per GW, so a double gameweek scores about twice as much and a blank
     scores 0.
3. **Season start**: until GW4 is complete, predictions are blended with FPL's `ep_next`. Before
   GW6, season totals can also be padded with last season's stats. This is a toggle under
   **Display & data** and does a one-off download of about 30 seconds.

## Notes & limitations

- **Selling prices:** the public API doesn't expose them, so current prices are used. Your real
  selling price can be up to £0.1m lower for each player who has risen in price since you bought
  him.
- **Free transfers:** these are *estimated* by replaying your transfer history, because the public
  API doesn't show them. One-off top-ups from FPL aren't visible, so you can override the number on
  the Transfers page.
- **Picks:** your squad is the one from the **current GW's deadline**. Transfers you've already
  made for the next deadline are private until it passes.
- **Recent form:** this comes from the bulk `event/{gw}/live/` endpoint (8 requests) rather than
  ~700 separate `element-summary` calls. `element-summary` is used for the player detail chart.
- **API errors:** when FPL is updating (usually for an hour or two after each deadline), the app
  says so and offers *Try again* instead of crashing.
- **Caching:** all API calls are cached for 1 hour. Use **Refresh FPL data** (under Display & data)
  to force a reload.

## Project structure

```
Fantasy-PL/
├── app.py                  # entry: theme, sidebar, Advanced settings dialog, st.navigation
├── config.py               # source of truth: weights, thresholds, presets
├── fpl/                    # pure Python, no Streamlit (unit-tested)
│   ├── api.py              # HTTP client + typed errors (GameUpdating, NotFound, ...)
│   ├── types.py            # TypedDicts for API payloads, Horizon enum
│   ├── data.py             # payload parsers, gameweek info, free-transfer estimate
│   ├── pipeline.py         # bootstrap + fixtures + live -> predictions
│   ├── metrics.py  model.py  explain.py
│   ├── optimizer.py        # best XI, transfer search, PuLP squad
│   ├── planner.py          # multi-GW transfer plan, chip planner
│   ├── history.py          # HistoryStore: SQLite (default) or SQLAlchemy URL
│   ├── league.py  watch.py # mini-league EO, watchlist alerts
├── appkit/                 # Streamlit adapters: caching, session/URL state, page registry
├── ui/                     # design system: theme.py (tokens), components.py, styles.css
├── views/                  # one module per page, each with render()
├── scripts/                # record_fixtures, update_golden, sync_theme, package
├── tests/                  # unit, golden (recorded API data, offline), AppTest smoke tests
└── data/                   # history.db, explorer views (git-ignored)
```

## Development

```bash
uv pip install -r requirements.txt ruff mypy pytest pytest-cov pre-commit types-requests sqlalchemy
pre-commit install                         # ruff, mypy, theme check on commit; fast tests on push
python -m pytest                           # all tests, offline (add -m "not slow" to skip UI smoke tests)
python -m pytest --cov                     # coverage of fpl/ (currently 94%)
```

- **Tests never touch the network.** They run on recorded payloads in `tests/fixtures/`.
  `python scripts/record_fixtures.py` refreshes them.
- **Golden tests** (`tests/test_golden.py`) pin the model's outputs. If you *intend* to change
  predictions, run `python scripts/update_golden.py` and explain the diff in `CHANGELOG.md`.
- **Design tokens** live in `ui/theme.py`. After changing them, run `python scripts/sync_theme.py`
  to regenerate `.streamlit/config.toml`. CI fails if the two are out of sync, or if any
  text/background pair drops below WCAG AA.
- **Dependencies:** edit `pyproject.toml`, then
  `uv pip compile pyproject.toml -o requirements.txt --python-version 3.12`.
- **Sharing a zip:** `python scripts/package.py` zips only the files tracked by git.
- **Commits:** use conventional messages (`feat:`, `fix:`, `refactor:`, `test:`, `docs:`, `chore:`).
