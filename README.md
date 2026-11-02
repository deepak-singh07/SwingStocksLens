# SwingStocksLens

A personal stock research tool for the Indian market. It scans NSE stocks against
a set of rules (momentum breakouts, beaten-down-but-strong companies), then uses
an LLM to research and explain the best candidates — always backed by real
numbers, never an invented claim.

## What's in this folder

- **`Swing Setup Scanner — Project Plan.md`** — what the app does, the four
  buttons, the stock-picking rules, and the week-by-week build plan.
- **`Query-Driven Stock Research Agent — HLD.md`** — how the pieces work
  together: the three services, the database tables, the APIs, and the exact
  rules for scoring and checking picks.
- **`Challenges Faced.md`** — what turned out harder than expected while
  building each phase, and what the Plan/HLD describe that isn't fully
  working yet, with the honest reason why.
- **`engine/`** — the Python service that downloads market data, computes each
  stock's measurements and signals, and runs the AI research. See `engine/README.md`.
- **`api/`** — the Spring Boot (Java) service that owns your stock-picking
  queries, runs the buttons and serves the browser. See `api/README.md`.
- **`web/`** — the browser app (React): the four buttons, live research view,
  run and pick pages with chart and evidence. See `web/README.md`.
- **`docker-compose.yml`** — runs all three services together (see below).
- **`.gitignore`** — files Git should never track (downloaded data,
  virtual environments, caches, secrets).

## Running it

**With Docker** (one command, three containers):

    cp engine/.env.example engine/.env     # then put your free-tier keys in it
    docker compose up --build              # open http://localhost:3000

No keys yet? `LLM_MODE=mock docker compose up` runs the whole app with canned
model answers. Data lives in two named volumes (`market-data`, `app-data`), so
it survives restarts. The first **Sync Market Data** downloads years of NSE
history and takes a while.

**Without Docker**, three terminals: the engine
(`uv run uvicorn engine.main:app --port 8000` in `engine/`), the API
(`./mvnw spring-boot:run` in `api/`) and the browser app (`npm run dev` in
`web/`, then open http://localhost:5173). AI provider keys go in `engine/.env`
(see `engine/.env.example`).

Tests: `uv run pytest` in `engine/`, `./mvnw test` in `api/`, `npm run build`
in `web/` (type-checks the app).

## What has and has not been shown to work

- **Works and is tested:** the stock queries, the signals and features, the
  evidence store, the win/loss rules, the research pipeline (with a fake model),
  saving picks, resuming a failed run, Check Past Picks, and the browser app.
  The Docker files are new and have **not been built or run yet**.
- **Backtest: no real result yet.** The backtest harness exists
  (`engine/src/engine/backtest.py`). The machine now holds two years of prices and
  four years of annual company figures (from Yahoo Finance), but the backtest has
  not been run on them, there is no Nifty data, and the annual figures' announce
  dates are an assumption (year end + 90 days). Any number here would be
  invented, so none is given. See `Challenges Faced.md` (Phase 5 and "Zero picks").
- **History comes from a separate command.** A normal sync only moves forward. Run
  `uv run python -m engine.backfill` in `engine/` once to load two years of prices
  and the annual figures (about 15 minutes), then Sync Market Data as usual.
- **Live AI runs are limited by the free tiers.** The model chain falls back and
  waits out rate limits, but a recent 3-stock run on free quotas produced one
  pick with no note, one unscored and one low-scoring pick. It completes; the
  quality target (20 sampled notes passing the judge) is not met.
- **No demo GIF yet:** it needs a good live run to record.

Research aid only, not investment advice.
