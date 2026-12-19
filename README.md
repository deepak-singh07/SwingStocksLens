# SwingStocksLens

## Overview

SwingStocksLens is a local-first research application for Indian equities. It
helps users explore potential Swing and Recovery stock ideas with supporting
market data and research. It is not investment advice and does not place trades.

## Use case

Use SwingStocksLens to screen stocks for Swing or Recovery setups, review
research and evidence for the resulting picks, and track how saved picks perform
as new market data becomes available.

## What it does

- Syncs market and company data.
- Finds Swing and Recovery stock lists using configured screening rules.
- Runs an AI research-agent pipeline to produce cited notes and a Judge score
  for researched picks.
- Checks past picks and lets users record feedback.

## How it works

The web app sends requests to the Spring Boot API, which applies the screening
rules and coordinates research. The Python engine calculates stock
measurements and signals, then runs a multi-step AI workflow to prepare and
evaluate research notes. Results are saved and shown in the browser.

## Project layout

- `engine/` — Python service for data collection, calculations, signals,
  backtesting, and AI research.
- `api/` — Spring Boot service for query execution, saved runs and picks, and
  the browser API.
- `web/` — React browser application.
- `Query-Driven Stock Research Agent — HLD.md` — system design.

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

The replay evaluates weekly Swing and Recovery candidates from the API against
subsequent prices. It does **not** run the LLM research agent: candidates are
ranked by a fixed code score, and only the top 10 by default are counted as
`picks`. The `screened` group in the report is every query match, for
comparison only; it is not the selected-pick group. If fewer than 10
candidates pass the queries, all of them may be in the top 10.

Outcomes use a +10% target, a -5% stop, an assumed 0.25% round-trip cost, and
a timeout of **30 trading days for Swing** or **60 for Recovery**. Entry is
assumed at the signal day's close. The report and row-level CSV are written
under `engine/data/backtest/` (local data is intentionally ignored by Git).

This is a diagnostic replay, not a portfolio simulation: it does not model
position sizing, capital limits, or the effect of overlapping positions.
Results also depend on data quality and the current rules.

## Local data snapshot

The developer's local database contains 4,355,034 daily price and matching
measurement rows for 3,756 stock codes, from **20 Dec 2016 through 18 Dec
2026**. It is local data and is not included in a fresh clone.

| Data used in research | Fields | Current source | Missing fields and useful future additions |
| --- | --- | --- | --- |
| Prices and trading activity | `open`, `high`, `low`, `close`, `volume`, `delivery_pct`, `adj_factor`; derived returns, highs, and volume averages | NSE daily equity bhavcopy | `delivery_pct` before 1 Jul 2019; consider `intraday_ohlcv` and `bid_ask_spread` from a reliable market-data source. |
| Company financials | `sales`, `operating_profit`, `net_profit`, `eps`, `equity`, `borrowings`, `shares_outstanding`; derived `pe`, `roce_pct`, `roe_pct`, debt ratios, and growth | NSE quarterly XBRL filings and Yahoo Finance annual statements | `operating_cash_flow`, `capital_expenditure`, `free_cash_flow`, and earnings guidance/consensus; consider structured filings or a licensed fundamentals provider. |
| Ownership | `promoter_pct` and filing dates | NSE shareholding-pattern summaries | `pledged_pct` and broader institutional ownership fields such as `fii_pct` and `dii_pct`; consider parsing official NSE/SEBI filings. |
| Sector and market context | `sector`; market and benchmark measurements used by signals | Sector labels mapped from NSE sector-index constituents; stock-level context derived from prices | `industry`, `index_prices.close`, `nifty_above_200dma`, and `nifty_down_from_52w_high_pct`; consider historical Nifty and sector-index data from NSE Indices or a licensed provider. |
| Corporate actions | `type`, `ex_date`, `ratio_or_amount`, `adj_factor` | NSE corporate-actions feed | Structured values for currently unclassified `other` actions; consider adding verified rights-issue, merger, and demerger adjustments. |
| Announcement evidence | `date`, `category`, summary `text`, source URL | NSE corporate-announcement feed | Full `announcement_pdf_text`; consider extracting text from attached filings and adding earnings-call transcripts. |
| Research signals and past-pick context | Calculated signals, saved outcomes, Judge scores, and user ratings | Engine calculations and the application's saved picks/cases | More historical outcomes and execution-cost data; consider recording position sizing and slippage for more realistic evaluation. |

Coverage varies by field and company; for example, sector labels currently
cover 116 of the 3,756 stock codes. Proposed additions are not currently
integrated; any external source should be checked for coverage, reliability,
and licensing before use.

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
