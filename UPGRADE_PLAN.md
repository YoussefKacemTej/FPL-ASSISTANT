# FPL Assistant — Upgrade plan (v2.0.0)

This plan turns the upgrade brief into small steps that can each be shipped on their own. It is based on the code as it stands today (2,942 lines of Python in `app.py`, `config.py`, `fpl/` and `views/`).
Every step ends with the app running (`streamlit run app.py`) and with its acceptance check passing.
**Status: done (v2.0.0, 2026-12-18).** All six phases have been implemented. See `CHANGELOG.md` for what shipped.

Answers used for the open questions in §0, after "finish the app and the git":
- git: a local repo with conventional commits, tagged `v2.0.0`. No remote is configured; you add GitHub when you want it.
- No third-party skills or services were installed. Tooling is uv, ruff, mypy, pytest and pre-commit.
- No paid service or account was created. The remote history store is opt-in through your own SQLAlchemy URL in secrets.
- The mini-league uses only the official FPL API, so your team ID goes nowhere else.
- Design direction A ("Matchday programme"); see `DESIGN_DIRECTIONS.md`.

---

## 0. Findings from reading the repo, and open questions

### Where the brief and the code differ

| Brief says | Code actually | Consequence |
|---|---|---|
| "Small commits", GitHub Actions | The folder is **not a git repository** yet | Step 1.1 is `git init`. CI only runs once there is a GitHub remote, which is your call. |
| `fpl/data.py`, `context.py`, `utils.py` import Streamlit | Confirmed. `views/` imports it too, as expected. | Phase 2a as planned. |
| Silent `except Exception` | Only 2: `app.py:40` (missing secrets, which is legitimate) and `views/dashboard.py:24` (history autosave). `fetch_json` already raises a typed `FPLAPIError` with friendly text, including HTTP 503 "game updating". | Logging is a small job. The typed-error work is mostly splitting `FPLAPIError` into subclasses. |
| `get_context()` re-reads bootstrap/fixtures on every page | They come from `st.cache_data`, so the cost is unpickling a copy (around 0.3–0.5 s), not a network call. `_build_players` is already cached by settings JSON. | Phase 5 profiles this before changing anything. The likely fix is `st.cache_resource` for the immutable frames. |
| Hard-coded hex in views | 9 places: `dashboard.py:32,120`, `fixture_ticker.py:29,111`, `history_tracker.py:112`, `my_team.py:90`, `transfers.py:48-50,129` | Phase 3, step 3.2. |
| Stringly-typed horizons | `"Next GW"`/`"Next 5 GWs"` in `dashboard.py:81`, `my_team.py:60`, `transfers.py:69` | Step 2.6. |
| Prefix session reset | `app.py:30` and `context.py:43-47` | Step 2.7. |
| Row-wise `apply` | `my_team.py:83` (15 rows, which is trivial), `metrics.py:295,298` and `utils.py:357` (about 700 rows each) | Phase 5: vectorise the three 700-row calls. The 15-row one isn't worth changing. |
| `config.MAX_FREE_TRANSFERS` | Exists (`= 5`) | Used by the planner in step 4.8. |

### Questions for you (answers change the plan)
1. **Git and GitHub:** may I run `git init` here, and do you have (or want) a GitHub repo for CI? Without a remote, CI is written but never runs.
2. **Third-party skills in §0 of the brief** (frontend-design, web-design-guidelines, ui-ux-pro-max, superpowers, webapp-testing, and `streamlit skills`): installing them downloads and runs code from those repos and changes your Claude Code setup. I haven't installed any of them. I already have Playwright in a scratch venv for screenshots, so I can do the visual checks without them. Should I install them, and if so which?
3. **Package manager:** OK to add `uv` (generates `requirements.txt` from a lockfile)? The alternative is `pip-tools`, with the same result.
4. **Remote history store (2d):** pick one of Supabase, Turso or Google Sheets, or "none for now". Each one needs an account, so I won't set one up without your answer. I'd build the interface and the SQLite plus CSV stores either way.
5. **Mini-league view (4.10)** sends league IDs only to the FPL API. Confirm that's fine.
6. **Memory:** this machine ran out of memory earlier, and Claude Code stopped the background Streamlit server. Playwright runs at two widths, in light and dark, add load. I'll run them one at a time and shut each down afterwards.

---

## Phase 1 — Repo hygiene and tooling

| # | Step | Acceptance |
|---|---|---|
| 1.1 | `git init`, a fuller `.gitignore` (`.venv/`, `__pycache__/`, `data/*.db`, `.pytest_cache/`, `.ruff_cache/`, `.coverage`, `*.zip`), and the first commit of the current code as a baseline | `git status` is clean, and `git ls-files` contains no venv, caches or db |
| 1.2 | `scripts/package.py`, which zips `git ls-files` output only | Zip is under 1 MB |
| 1.3 | `pyproject.toml` (metadata, ranged deps, a `dev` group with ruff, mypy, pytest, pytest-cov, pre-commit and pandas-stubs), plus `requirements.txt` generated with `uv pip compile` | `uv pip compile` reproduces `requirements.txt` exactly |
| 1.4 | ruff config (lint and format), then a single format-only commit | `ruff check .` and `ruff format --check .` pass |
| 1.5 | mypy, non-strict, on `fpl/` | `mypy fpl` passes |
| 1.6 | pytest skeleton and `tests/conftest.py` | `pytest` runs (0 tests is OK at this point) |
| 1.7 | `.pre-commit-config.yaml` and `.github/workflows/ci.yml` (ruff, mypy, pytest with coverage) | `pre-commit run -a` passes locally |
| 1.8 | `logging`: one module logger per file, with a `basicConfig` in `app.py`. The dashboard autosave logs a warning instead of swallowing the error. | Grep shows no bare swallowed exceptions |
| 1.9 | `.streamlit/secrets.toml.example`, `CHANGELOG.md`, and a Contributing section in the README | Files present |

## Phase 2 — Architecture and tests (requires your OK)

Tests come first, so 2.1 and 2.2 are written before anything moves.

| # | Step | Acceptance |
|---|---|---|
| 2.1 | `scripts/record_fixtures.py` records bootstrap, fixtures, `event/{14,15}/live`, and entry, history and picks for public team #1 into `tests/fixtures/` (gzipped JSON). A `conftest` fixture monkeypatches HTTP, so any network access fails the test. | Tests pass with the network disabled |
| 2.2 | **Golden snapshot:** a pure-function pipeline over the fixtures produces the top-20 `pred_next`/`pred_next5`, the optimiser result (value and formation) and the 1-transfer best move. These are stored as JSON. | `pytest tests/test_golden.py` passes. **These numbers may not change for the rest of Phase 2.** |
| 2.3 | `fpl/api.py`: `FPLClient` (session, retry, timeout, typed errors `RateLimited`, `GameUpdating`, `NotFound` and `NetworkError`, all subclassing `FPLAPIError`). `fpl/data.py` keeps its pure frame builders. Caching moves to `app_state/cache.py`. | No `import streamlit` in `fpl/` apart from context and utils (handled in 2.4 and 2.5). Golden tests pass. |
| 2.4 | `fpl/context.py` splits into a pure `build_players(client, settings)` and an app-layer `get_context()` | Golden tests pass |
| 2.5 | `ui/` package: `theme.py` (tokens and the Plotly template), `components.py` (hero, section, card, pitch, badges), and `styles.css` loaded once. `fpl/utils.py` keeps only pure helpers. | `grep -r "import streamlit" fpl/` is empty. Screenshots are unchanged. |
| 2.6 | A `Horizon` enum (`NEXT_GW`, `NEXT_5`) with `.column` and `.label` | Horizon strings appear only in the enum |
| 2.7 | A single `ModelSettings` in `st.session_state`, round-tripped to JSON and to a URL query param (compact: only differences from the defaults, base64). Widgets bind through `on_change` callbacks. | Reset, export, import and URL round-trip are unit-tested. The AppTest for slider changes passes. |
| 2.8 | Typed payloads (`TypedDict` for the bootstrap element, fixture and pick), plus a pandera schema for `players`, checked in tests only | Schema test passes on the fixtures |
| 2.9 | Unit tests: shrinkage, minutes reliability (including DGW), FDR home/away, blank/double detection, availability recovery, early-season `ep_next` blend, `estimate_free_transfers`, `best_xi` validity, transfer search (budget, 3 per club, hits), MILP (15 players, 2/5/5/3, ≤3 per club, budget), `history.evaluate` | `fpl/` coverage ≥ 80% |
| 2.10 | AppTest smoke for every page × (no team ID, team ID, API raising `GameUpdating`) | 21 cases pass |
| 2.11 | `HistoryStore` protocol: `SQLiteStore` (default) and `CSVStore` for import and export. A remote store only if you chose one in Q4, selected from secrets. | Store contract tests pass against each implementation |
| 2.12 | Local-time deadlines via `st.context.timezone`, falling back to UTC | Shows "Sat 19 Dec, 12:00" for Africa/Tunis |

## Phase 3 — Design system (requires your choice of direction)

| # | Step | Acceptance |
|---|---|---|
| 3.1 | `DESIGN_DIRECTIONS.md`: two directions ("Matchday programme", editorial, and "Broadcast overlay", data-dense). Each has a token sheet (5–6 colours, display, UI and tabular-numeric type roles, spacing scale, radii, elevation) and an ASCII wireframe of the Dashboard. | **You pick one.** |
| 3.2 | `ui/theme.py` becomes the only token source. It generates CSS custom properties and the Plotly template, and a script checks that `.streamlit/config.toml` agrees with it. The 9 hard-coded hex values are removed. | `grep "#[0-9a-f]{6}" views/` is empty. The check script passes. |
| 3.3 | Dark mode: `[theme.light]` and `[theme.dark]` (I'll check the current Streamlit API first). Every custom component reads CSS variables, and the Plotly template follows the active theme. | Light and dark screenshots of every page |
| 3.4 | Accessibility: a contrast audit script covering every text and background token pair (`#00ff85` on white fails AA, so green becomes a fill-only accent). FDR gets a colour-blind-safe palette option, and the number is always shown. Status emoji become Material icons with text. Badges and photos get `alt` text, and headings are semantic. | Script reports 0 AA failures |
| 3.5 | Charts: a text summary and a "show table" toggle for each chart, tooltips that explain why (opponent, FDR, minutes), and tabular numerals | Each chart has a text alternative |
| 3.6 | Player card v2 (name, then xP, then FDR fixture chip, then price and ownership; team-colour edge; injury badge) and a responsive pitch (CSS grid, no horizontal scroll at 390px) | 390px screenshots |
| 3.7 | Motion: hover lift and result fade-in, disabled under `prefers-reduced-motion` | Manual check |

## Phase 4 — UX and features (in the brief's priority order)

| # | Step | Acceptance |
|---|---|---|
| 4.1 | First-run onboarding: where to find the ID (an illustration of the URL), validation, "Try a sample team", and `?team=` stored via `st.query_params` | Fresh session to picks in 3 clicks. Bookmarking keeps the team. |
| 4.2 | Grouped navigation (This week / Research / Planning) with Material icons | — |
| 4.3 | Presets (Balanced, Form-chaser, Fixture-focused, Safe/nailed, Differential hunter) defined in `config.py`. Sliders move into an `st.dialog` "Advanced" panel that shows a live top-10 diff. Settings export, import and URL sharing. | The sidebar has 1 preset control and 1 button |
| 4.4 | Gameweek action centre: deadline, then squad alerts, then transfers with hit maths, then captain and vice, then bench order, then a chip hint. Each item links to the page behind it. | Works for team #1 from fixtures |
| 4.5 | Countdown in `st.fragment(run_every="1s")`, or keep the JS ticker if the fragment costs too much (measured) | The page doesn't rerun every second |
| 4.6 | Player comparison for 2–4 players, opened from any table or card | — |
| 4.7 | Watchlist (session plus URL/JSON) with change alerts for price signal, status and fixture run | — |
| 4.8 | Multi-GW transfer planner over 3–5 GWs (banking FTs, hits, cap = `MAX_FREE_TRANSFERS`), with an optional MILP mode | Unit test: the plan respects the FT cap and budget |
| 4.9 | Chip planner (BB, TC, FH and WC by GW, from model xP and blanks/doubles) | — |
| 4.10 | Mini-league view: rival ownership, effective ownership and differentials (if Q5 is OK) | — |
| 4.11 | "Because…" one-liners generated from the score breakdown on every recommendation | — |
| 4.12 | History: accuracy per position and per GW, a calibration plot, and preset backtests | — |
| 4.13 | Empty, loading (skeleton cards), "game updating" and "picks not public yet" states | AppTest covers each state |
| 4.14 | Explorer: default columns plus a column picker, pinned name, search box, saved views, CSV download | — |
| 4.15 | Mobile pass at 390px: 2-column metric rows, card fallback for wide tables | 390px screenshots |

## Phase 5 — Performance

| # | Step | Acceptance |
|---|---|---|
| 5.1 | Timing harness: cold load, page switch, setting change (AppTest and wall clock) | Baseline recorded in this file |
| 5.2 | `st.cache_resource` for the HTTP session and immutable frames; one context per (settings, GW) | Cold load < 6 s, page switch < 1 s, setting change < 1.5 s |
| 5.3 | Fragments for the Explorer filters and the dashboard horizon toggle | — |
| 5.4 | Vectorise `metrics.py:295,298` and `utils.py:357` | Golden tests unchanged |
| 5.5 | Timing test: 2-transfer search < 2 s (it's about 1.1 s now) | Test passes |
| 5.6 | `loading="lazy"` on photos and badges, with explicit sizes | — |

## Phase 6 — QA and release

1. Accessibility and UX audit, findings as `file:line`, then fixes.
2. Playwright run: every page × 1440px and 390px × light and dark × with and without a team ID. Screenshots saved to `docs/screenshots/`.
3. README: features, screenshots, an architecture diagram, storage configuration, how to run the tests.
4. `CHANGELOG.md` and the `v2.0.0` tag.

---

## Prediction-number policy
- Phases 1, 2 and 5 must leave the golden snapshot **byte-identical** (within a 1e-9 float tolerance).
- Any intentional model change (none planned) goes in its own commit, with a before/after table of the top 20 and a justification.

## Ideas deliberately not planned
- **FastAPI backend or a separate frontend.** The library split in Phase 2 makes this possible later, but it adds deployment cost for a personal app.
- **ML-trained xP model.** It would need a multi-season training corpus, and it would make the explainable weighted model harder to reason about. The History Tracker should first show whether the current model is well calibrated.
- **Scraping betting odds or third-party xG.** It goes against the FPL-API-only privacy rule and is brittle.
- **User accounts and server-side persistence of team IDs.** The URL plus JSON is enough, and nothing about you leaves the FPL API.
- **Live in-play points during matches.** The polling load on the free API isn't worth it for a pre-deadline planning tool.
