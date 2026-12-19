# SwingStocksLens — High-Level Design

This document describes the implementation currently in the repository. It is
an architecture reference, not a feature roadmap.

## Overview

SwingStocksLens is a local-first research application for Indian equities. It
downloads market and company data, filters stocks with editable rules, and
generates cited research notes with configurable language-model providers.
It does not place trades and is not investment advice.

```mermaid
flowchart LR
    Web["React + Vite<br/>Browser"]
    API["Spring Boot API<br/>Queries, jobs, saved picks"]
    Engine["Python FastAPI<br/>Sync, features, research"]
    SQLite[("SQLite<br/>Jobs, runs, picks, citations")]
    DuckDB[("DuckDB<br/>Prices, fundamentals, daily metrics")]
    Chroma[("ChromaDB<br/>Announcement evidence, past-pick cases")]
    NSE["NSE data feeds"]
    Yahoo["Yahoo Finance"]
    LLM["Configured LLM providers"]

    Web -->|"HTTP /api/*"| API
    API -->|"202 responses, status, SSE events"| Web
    API -->|"Read-only query and chart reads"| DuckDB
    API <-->|"Application records"| SQLite
    API -->|"Internal POST /engine/*"| Engine
    Engine -->|"Sync writes; research reads"| DuckDB
    Engine <-->|"Retrieve evidence/cases; upsert cases"| Chroma
    Engine -->|"Prices, filings, actions, sectors, announcements"| NSE
    Engine -->|"Annual statements"| Yahoo
    Engine -->|"Summaries, ranking, writing, judging"| LLM
```

### User-action flow

```mermaid
flowchart TD
    User["User selects a browser action"] --> Web["React + Vite"]
    Web -->|"POST action"| API["Spring Boot job coordinator"]
    API -->|"202 job ID; status and SSE updates"| Web
    API --> Action{"Action"}

    Action -->|"Sync Market Data"| Sync["Python /engine/sync"]
    Sync -->|"Fetch"| NSE["NSE"]
    NSE -->|"Prices, filings, actions, sectors, announcements"| Sync
    Sync -->|"Fetch annual statements"| Yahoo["Yahoo Finance"]
    Yahoo --> Sync
    Sync -->|"Write source data; rebuild daily_metrics"| DuckDB[("DuckDB")]
    Sync -->|"Summary and progress"| API

    Action -->|"Find Swing / Recovery"| Query["Run mode queries on daily_metrics"]
    Query -->|"Read-only"| DuckDB
    Query -->|"Save run and shortlist"| SQLite[("SQLite")]
    SQLite -->|"Shortlist loaded by API"| API
    API -->|"POST symbols, query hits, as-of date"| Research["Python /engine/research"]
    Research -->|"Read as-of prices and company data"| DuckDB
    Research -->|"Retrieve announcements and similar cases"| Chroma[("ChromaDB")]
    Research --> Rank["Build features/signals; code-rank top 25 candidates"]
    Rank --> LLM["LangGraph: N1 summary → N2 rank → N3 cited note → N4 Judge"]
    LLM --> Providers["Configured LLM providers"]
    Providers --> LLM
    LLM -->|"Stream text and per-pick events"| API
    API -->|"Save each pick and its citations"| SQLite

    Action -->|"Check Past Picks"| Check["Compare open picks with later prices"]
    Check -->|"Read later price bars"| DuckDB
    Check -->|"Read open picks; save outcomes"| SQLite
    SQLite -->|"Unsynced outcomes loaded by API"| API
    API -->|"POST eligible outcomes"| Cases["Python /engine/cases/update"]
    Cases -->|"Upsert eligible cases"| Chroma
    Cases -->|"Sync result"| API
```

The browser talks only to Spring Boot. The API returns a job ID immediately
and streams job progress and research events to the browser. During Find,
Spring Boot saves the query shortlist before calling the engine; each pick is
saved as its event arrives. Check Past Picks saves outcomes in SQLite before
sending eligible cases to ChromaDB, so a failed case sync can be retried.

In development, Vite serves the browser and proxies API requests to Spring
Boot. Docker Compose runs all three services, exposes the browser on port
3000, and shares persistent volumes for market data and app records.

## Service responsibilities

| Component | Responsibilities |
| --- | --- |
| React + Vite | Four user actions, job progress, run and pick views, charts, evidence and feedback. Calls only Spring Boot. |
| Spring Boot | Browser API, query parsing/execution, shortlist creation, job coordination, saved runs/picks, chart reads, and outcome checking. |
| Python FastAPI engine | Market-data sync/backfill, feature and signal calculations, announcement and case retrieval, and the LLM research pipeline. |
| DuckDB | Price history, company data, and precomputed daily metrics. Python writes it; Spring Boot opens it read-only. |
| SQLite | Durable application records: jobs, runs, shortlists, picks, and evidence citations. |
| ChromaDB | Text retrieval for NSE announcement summaries and similar closed-pick cases. |

Model credentials belong in `engine/.env`; provider chains are configured in
`engine/config/llm.yaml`. Neither the browser nor Spring Boot calls a model
provider directly.

## Persistent data

The application separates three storage workloads rather than keeping every
record in one database:

| Store | Data stored | Why this store is used |
| --- | --- | --- |
| DuckDB | Market and company source data, price history, corporate actions, and derived `daily_metrics` used for screens and research. | Embedded analytical database suited to large time-series scans, joins, and window calculations. Python maintains the market file; Spring Boot reads it read-only for queries and charts. |
| SQLite | Jobs, runs, shortlists, picks, citations, feedback, and outcome status. | Embedded transactional relational database suited to durable app records and small row-level updates. WAL allows API reads while background jobs write. |
| ChromaDB | Vectorized announcement text and eligible closed-pick case descriptions with searchable metadata. | Persistent vector store used for semantic similarity retrieval. It is a research context index, not the authoritative store for runs or outcomes; those remain in SQLite. |

Data flows between these stores only for specific purposes: the engine
prepares market facts from DuckDB, the API persists application decisions in
SQLite, and selected announcement text and closed-pick cases are indexed in
ChromaDB for retrieval during later research.

### DuckDB: market data

The Python engine creates and maintains these tables in `market.duckdb`:

| Table | Contents |
| --- | --- |
| `stocks` | Symbol, name, sector, industry, listing date, and active status. |
| `daily_prices` | Daily OHLC prices, volume, delivery percentage, and adjustment factor by symbol and date. |
| `index_prices` | Index closing prices by index and date. The table exists, but index history is not currently populated in the local dataset. |
| `corporate_actions` | Split, bonus, and dividend records, including raw subject text and whether the price adjustment was applied. |
| `quarterly_results` | Company results and the date they were announced, including sales, profit, EPS, balance-sheet values, and shares where available. |
| `annual_financials` | Annual figures assembled from complete quarterly filings or, where those are unavailable, external annual figures. Includes an effective date for historical joins. |
| `external_annual` | Yahoo Finance annual statements retained separately from NSE filings. |
| `external_fetch_log` | Per-symbol Yahoo fetch status and timestamp, so sync can resume and avoid repeatedly requesting symbols with no data. |
| `shareholding` | Quarterly promoter holding and filing date. Pledged percentage is currently not sourced and remains null. |
| `daily_metrics` | Precomputed daily query fields, including price highs, returns, volume averages, valuation, ownership, and financial ratios. |
| `sync_state` | Last price date and the independent fundamentals and announcement check dates. |

Financial measures are joined to dates using their filing/effective dates.
Quarterly filings use their announced date. Yahoo annual statements do not
provide a reliable announcement date, so the engine treats them as available
90 days after the fiscal period end. `daily_metrics` is rebuilt from the
stored history on sync, rather than incrementally updated.

### SQLite: application records

The Spring Boot API creates these tables in its SQLite database:

| Table | Contents |
| --- | --- |
| `jobs` | Button job type, status, timestamps, message, and optional run ID. |
| `runs` | Swing or Recovery mode, data-as-of date, status, shortlist size, notes, and model metadata. |
| `shortlist` | Symbols selected for a run, query names passed, multi-query flag, and pre-score. |
| `picks` | Research note, entry/target/stop, judge data, provider/model, feedback, and outcome fields. |
| `pick_evidence` | Claims in a note and the measurement or announcement IDs and values cited for each claim. |

SQLite uses WAL mode so the browser can read while a job writes. Job status
and application records survive restarts. The live event history is held in
memory; after an API restart, a browser receives the recorded final job
outcome rather than the earlier progress events. Any job left marked running
at startup is changed to failed. Saved picks remain available.

### ChromaDB: retrieved text

- `evidence` stores chunks of NSE announcement summary text, with symbol,
  date, category, and source URL metadata. The attached PDFs are not downloaded
  or parsed.
- `cases` stores eligible closed picks as short setup descriptions and
  metadata about mode, signals, outcome, sector, and case score. Low-confidence
  picks and picks without a usable outcome are excluded.

## Jobs and browser API

Only one button job may run at a time. The API accepts a button request,
creates a durable job record, and returns a job ID; the work runs in the
background. The browser reads job state from `GET /api/jobs/{jobId}` and
follows `GET /api/jobs/{jobId}/stream` using server-sent events (SSE). Events
include progress, shortlist readiness, streamed note text, saved picks,
non-fatal errors, and a final `done` or fatal `error`.

| Browser-facing route | Purpose |
| --- | --- |
| `GET /api/status` | Latest market-data date and currently running job. |
| `POST /api/data/sync` | Start market-data sync; returns HTTP 202 and a job ID. |
| `POST /api/picks/swing`, `POST /api/picks/recovery` | Start a Find run, optionally with an `asOf` date; return HTTP 202 with job and run IDs. |
| `POST /api/picks/validate` | Check open picks against subsequent prices and sync eligible cases to the engine. |
| `GET /api/runs`, `GET /api/runs/{runId}` | List runs or read a run with its shortlist and picks. |
| `GET /api/picks`, `GET /api/picks/{pickId}` | List picks or read a pick with its evidence. |
| `POST /api/picks/{pickId}/feedback` | Save or clear a thumbs-up/down rating. |
| `GET /api/stocks/{symbol}/chart` | Read price history for the pick chart. |
| `GET /api/backtest/shortlists/{mode}?asOf=YYYY-MM-DD` | Read-only historical shortlist endpoint used by the Python backtest. |

The engine exposes `GET /engine/health` and the internal routes
`POST /engine/sync`, `/engine/prepare`, `/engine/research`, and
`/engine/cases/update`. The research route streams events to Spring Boot; the
API relays the supported progress and pick events to the browser.

## Market-data sync and backfill

The normal sync starts ten years back on a new database by default, then
requests missing completed trading days through yesterday. It skips weekends
and known NSE holidays. A recently missing NSE file is tried up to three times
before sync stops with an error; missing files for dates more than three
calendar days old are treated as inferred holidays. Each successful price day
is saved and recorded before the next day is requested, so a later failure
does not discard earlier progress.

After price ingestion, sync attempts to:

1. Fetch corporate actions for the newly downloaded date range and apply split
   and bonus adjustments to historical prices and volumes. Dividends are
   recorded but do not adjust prices.
2. Fetch new quarterly results and ownership filings since the last successful
   fundamentals check.
3. Fetch annual figures from Yahoo Finance, most-traded symbols first, within
   a time limit; later syncs continue pending symbols.
4. Rebuild annual financials and the full `daily_metrics` table.
5. Refresh available NSE sector assignments and ingest recent announcement
   summaries into ChromaDB.

Optional-step failures are reported in the sync summary. Fundamentals and
announcement checks retry from their last successful check dates, Yahoo fetches
are tracked per symbol, and sector assignments are attempted on each sync.
Corporate-action failures are not retried for the same date range by normal
sync: it fetches actions only for newly downloaded price dates and does not
persist a failed range. Use `engine.backfill` with an explicit date range to
retry historical corporate actions. A recent missing price file stops the
price sync. The first announcement check is limited to the configured recent
window (90 days by default), not the full price-history period.

`engine.backfill` can retrieve older prices, refresh annual figures, and fetch
historical corporate actions for an explicit date range. It and normal sync
must not write the DuckDB file at the same time.

## Query and shortlist flow

The query definitions are in `api/src/main/resources/queries.yaml`. They use
Screener-style expressions parsed by the API's ANTLR grammar and evaluated
against `daily_metrics`. Current definitions are M1–M3 for Swing and R1 for
Recovery. Multiple query hits are merged and recorded for each symbol.

The shortlist is capped at 100. Its current ordering score is deliberately
simple: Swing uses one-week return; Recovery uses the average of ROCE and ROE.
This is a placeholder, not the intended index-relative or quality ranking.
Each run stores the query names passed, but does not snapshot the query text or
version. Editing the YAML can therefore change the result of a later
historical replay.

## Research pipeline

After saving the shortlist, Spring Boot sends its symbols, query-hit counts,
mode, and as-of date to the Python engine. The engine reads DuckDB and builds
per-stock measurements from prices, quarterly/annual results, shareholding,
corporate actions, sectors, and market context. Missing inputs remain
unavailable rather than being fabricated. Fixed signal rules flag measured
conditions such as breakouts, proximity to an all-time high, earnings
acceleration, and risk warnings.

An in-memory context graph groups shortlisted stocks by available sector and
relates them to peer announcements and events near the start of a recent price
move. For each stock, the engine also retrieves up to five recent announcement
chunks and similar eligible cases. The code-only ranking combines query hits,
signals, and recent price strength, then limits LLM work to the top 25
candidates.

LangGraph runs the configured steps:

1. **N1 summary:** concise summaries of candidate measurements and signals.
2. **N2 rank:** selects up to ten stocks and gives a short reason for each;
   code tops up from the existing ranking if fewer than five valid picks are
   returned and enough candidates exist.
3. **N3 write-up:** streams a cited research note for each selected stock.
4. **N4 judge:** scores evidence, logic, plan, checks, and risks, and lists
   unsupported claims.
5. **Retry and save:** notes scoring below 60 or containing invalid citations
   get one rewrite attempt. Code fixes the entry at the as-of close, target at
   +10%, stop at -5%, and mode-specific outcome window; then it saves each
   pick as soon as the engine reports it.

Measurement and announcement citations are checked against IDs actually
available to that stock. Weak or invalid citations reduce the evidence score.
If the judge providers are unavailable, a note may still be saved without a
judge score and marked low-confidence. Provider/model chains and retry
settings are configurable in `engine/config/llm.yaml`.

If a run fails after saving some picks, those records remain. Pressing Find
again at the same mode and data-as-of date can resume the failed run and
research only symbols without saved picks.

## Outcome checking and case memory

Pick levels use the closing price on the pick date: target is +10%, stop is
-5%, and the evaluation window is 30 trading days for Swing or 60 for
Recovery. For each subsequent day, the checker compares the day's high and
low with those levels. A stop touch takes precedence if both levels are
touched on the same day. A gap below the stop is filled at that day's open.
If neither level is touched before the window ends, the pick times out at the
last close. Picks without a complete window remain open; a stock missing a
price at the latest dataset date may be labeled no-data.

Each closed outcome is saved immediately in SQLite. Eligible results are sent
to the engine for ChromaDB case upsert; failed case updates are retried on a
later Check Past Picks job. Case scores start from the judge score, are
adjusted for the market outcome and optional user rating, and are clamped to
0–100. Cases below 30 are not retrieved as similar examples.

## Backtest

Run `uv run python -m engine.backtest` from `engine/` with Spring Boot
available. The replay chooses the first trading day of each calendar week,
requests the historical shortlist from the read-only API endpoint, computes
the fixed code score, and evaluates the top ten, all screened candidates as a
comparison group, and a seeded random sample of the market universe. The
`picks` group contains only the highest-scoring top ten; `screened` is not a
selected-pick group. This replay does not run the LLM research agent. If fewer
than ten candidates pass the queries, all may appear in `picks`. Only dates
with a complete forward outcome window are replayed.

Entry is assumed at the as-of close. The report uses the same +10% target,
-5% stop, and 30/60 trading-day windows as live outcome checking, with a
default assumed round-trip cost of 0.25%. It reports decided outcomes only
(win, loss, or timeout), including average return after assumed costs. The
backtest is a diagnostic replay, not a portfolio simulation: it does not model
position sizing, capital constraints, overlapping positions, or execution
slippage beyond the assumed cost. It also uses today's configured query text
for historical dates because query definitions are not versioned in run
records.

## Current constraints

- The local market database currently has no Nifty/index price history, so
  index-relative context and market-regime classifications are unavailable.
- NSE sector coverage is partial; pledged-share data is not populated.
- Historical company coverage varies. Yahoo annual figures use an estimated
  90-day public-availability lag, not the actual filing date.
- NSE announcement evidence is recent summary text, not the underlying PDF.
- The shortlist pre-score is a placeholder. Backtest results should not be
  presented as investment performance.
- The application has no user authentication or order execution. Do not expose
  it publicly without adding appropriate access controls and operational
  safeguards.
- Market databases, ChromaDB stores, app state, generated backtest reports,
  and API keys are local/runtime data and are not committed to Git.
