# SwingStocksLens

SwingStocksLens is a personal research application for Indian stocks. It
downloads and organizes company and price information, filters stocks using
editable rules, and uses an LLM to draft evidence-linked research notes.
It is a research aid, not investment advice or an automated trading system.

## Project layout

- `engine/` — Python service for data collection, calculations, signals,
  backtesting, and AI research.
- `api/` — Spring Boot service for query execution, saved runs and picks, and
  the browser API.
- `web/` — React browser application.
- `Swing Setup Scanner — Project Plan.md` — original product plan.
- `Query-Driven Stock Research Agent — HLD.md` — system design.
- `Challenges Faced.md` — development history and current limitations.

## Run locally

Run each service in a separate terminal:

1. In `engine/`, create `.env` from `.env.example`, configure any model keys,
   then run `uv run uvicorn engine.main:app --port 8000`.
2. In `api/`, run `.\mvnw.cmd spring-boot:run` on Windows (or `./mvnw
   spring-boot:run` on macOS/Linux).
3. In `web/`, run `npm install` once, then `npm run dev`. Open the URL Vite
   prints, usually `http://localhost:5173`.

The browser can be used without model keys for data sync and query workflows;
AI research requires a configured provider. Docker Compose files are present,
but a clean Docker build and full Compose run have not been verified.

## Backtest

With the Spring API running, run from `engine/`:

```powershell
uv run python -m engine.backtest
```

The replay evaluates weekly Swing and Recovery shortlists from the API against
subsequent prices. It ranks candidates with a fixed code score and labels
outcomes using a +10% target, a -5% stop, an assumed 0.25% round-trip cost,
and a timeout of **30 trading days for Swing** or **60 for Recovery**. Entry
is assumed at the signal day's close. Existing saved picks keep their stored
window; newly generated Swing picks use 30 trading days. The report and
row-level CSV are written
under `engine/data/backtest/` (local data is intentionally ignored by Git).

This is a diagnostic replay, not a portfolio simulation: it does not model
position sizing, capital limits, or the effect of overlapping positions.
Results also depend on data quality and the current rules. The database has no
Nifty or sector-index history, so market-regime results are `unknown`.
Recovery produced very few historically eligible candidates because required
company/ownership filings are only usable from their filing dates. Do not
present the current replay as evidence of investment performance. The latest
local run showed a -0.6% average return after assumed costs across 1,792
decided Swing-pick observations; Recovery had only one decided pick. These
are repeated weekly observations, not portfolio returns. The generated
report is local and excluded from Git.

## Local data snapshot

The local database used during development contains daily prices and matching
calculated measurements for 3,751 stock codes from **20 Dec 2016 through
16 Dec 2026**. It also contains roughly four years of annual company figures,
limited quarterly results and ownership filings, corporate-action records,
and announcement evidence. Coverage differs by data type and company; sector
labels are available for only a small subset, pledged-share percentages are
missing, and index history is empty. These figures describe the developer's
local database, not data included in a fresh clone.

Downloaded databases, backups, Chroma data, application state, and secrets are
excluded from Git. A new clone must sync or backfill its own local data.

## Validation

```powershell
# engine/
uv run pytest

# api/
.\mvnw.cmd test

# web/
npm run build
```

## Current status

- Engine, API, and browser workflows have focused automated tests.
- The engine suite has 194 tests; the API suite has 41 tests.
- The live LLM workflow has only limited manual testing; model quality,
  provider quotas, and fallback behavior remain practical constraints.
- No CI workflow or project license is currently included.

See [Challenges Faced.md](./Challenges%20Faced.md) for limitations and
development notes.
