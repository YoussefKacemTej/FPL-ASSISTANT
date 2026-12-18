# ⚽ FPL Assistant

A personal Streamlit app that suggests Fantasy Premier League players every gameweek,
using data from the free official FPL API (no key needed).

| Page | What it does |
|---|---|
| 🏠 **Dashboard** | Current/next GW, live deadline countdown, top 5 picks per position, captain options, value picks, price movers |
| 🔎 **Player Explorer** | Filter/sort every player by all metrics; click a row for a form chart, upcoming fixtures and a "why this score" breakdown |
| 👕 **My Team** | Loads your squad by team ID, flags weak spots, suggests the best XI, captain, vice and bench order |
| 🔁 **Transfer Suggestions** | Best 1- and 2-transfer moves within budget, position and 3-per-club rules, with -4 hits accounted for |
| 📅 **Fixture Ticker** | Heatmap of the next 3–8 GWs for all 20 teams, sortable by easiest run, shows blanks and doubles |
| 🧮 **Optimal Squad** | PuLP linear optimisation of the best 15-man Wildcard (next 5 GWs) or Free Hit (next GW) squad |
| 📈 **History Tracker** | Saves each GW's predictions to SQLite and compares them with actual points |

## Run locally

Python 3.10+ is required.

```bash
cd Fantasy-PL
python -m venv .venv
# Windows:  .venv\Scripts\activate      macOS/Linux:  source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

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
history database resets when the app restarts or sleeps. Use **Export CSV** and **Import CSV** on
the History Tracker page to keep your record, or run the app locally.

## How the model works

All weights live in `config.py`. You can also tune them live in the sidebar under **⚙️ Model settings**.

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
   GW6, season totals can also be padded with last season's stats. This is a toggle in Model
   settings and does a one-off download of about 30 seconds.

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
- **Caching:** all API calls are cached for 1 hour. Use **🔄 Refresh FPL data** in the sidebar to
  force a reload.

## Project structure

```
Fantasy-PL/
├── app.py                  # entry point: sidebar (team ID, model settings) + st.navigation
├── config.py               # ALL weights, thresholds, colours in one place
├── requirements.txt
├── README.md
├── .streamlit/config.toml  # theme
├── fpl/
│   ├── data.py             # cached FPL API wrappers + GW detection + free-transfer estimate
│   ├── metrics.py          # form, minutes, per-90s, FDR, tags
│   ├── model.py            # normalisation, weights, predicted points
│   ├── optimizer.py        # best XI, transfer search, PuLP squad optimiser
│   ├── history.py          # SQLite prediction log + accuracy evaluation
│   ├── context.py          # builds the shared (cached) data for every page
│   └── utils.py            # styling, colours, table column configs
├── views/                  # one module per page, each with render()
│   ├── dashboard.py  explorer.py  my_team.py  transfers.py
│   ├── fixture_ticker.py  optimal_squad.py  history_tracker.py
│   └── common.py           # loading your squad
└── data/history.db         # created automatically
```
