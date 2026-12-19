# engine (the code)

Each file does one job in the "Sync Market Data" flow described in the HLD:
downloading prices and company fundamentals, and turning them into the
ready-to-query numbers (P/E, ROE, 52-week high, etc.) your rules run against.

- **`__init__.py`** — marks this folder as a Python package. Empty on purpose.
- **`config.py`** — where to find things: the data folder, the DuckDB file,
  the holiday cache file. One place to change if any of that moves.
- **`db.py`** — creates the DuckDB tables (stocks, daily prices, index
  prices, corporate actions, quarterly/annual financials, shareholding,
  the computed daily metrics table, and sync bookkeeping) and connects to
  the database.
- **`holidays.py`** — knows which days NSE is closed (weekends plus
  festivals/elections), so the sync skips them instead of trying to
  download a file that doesn't exist. Checks NSE's live holiday list for
  the current year and remembers it in a small cache file; for older
  years it has a starter list for 2025–2026 and otherwise figures out a
  holiday by noticing a weekday's price file is genuinely missing.
- **`bhavcopy.py`** — downloads one day's prices for every NSE stock
  (open/high/low/close/volume) plus what % of shares traded were actually
  delivered (not just day-traded), and cleans up NSE's file format into a
  simple list.
- **`corporate_actions.py`** — downloads stock splits, bonus shares, and
  dividends from NSE, and fixes historical prices so a split doesn't look
  like a 50% crash on the chart (see the HLD's "Split and bonus adjustment"
  example).
- **`xbrl.py`** — a small, generic reader for the government-mandated
  structured filing format (XBRL) companies submit their quarterly results
  in. Pulls out one named number at a time (e.g. "revenue for this quarter").
- **`financial_results.py`** — downloads each company's quarterly results
  filing and reads off sales, profit, earnings per share, and (only in the
  September and March filings — that's when companies are required to
  disclose it) total equity and borrowings.
- **`shareholding.py`** — downloads how much of each company its promoters
  own, filed every quarter. (Pledge % isn't available from a free source
  yet, so that field stays empty rather than being guessed.)
- **`fundamentals_sync.py`** — saves the above into the database, and rolls
  four quarters of results up into one full-year figure per company (only
  once all four quarters are actually in, so a half-finished year never
  looks like a complete one).
- **`external_fundamentals.py`** — fetches each stock's last four years of
  annual results (sales, profit, equity, debt, EPS, share count) from Yahoo
  Finance, because NSE's own results feed only reaches back a few weeks and
  the 3-year growth rates and most ratios in the queries need years. Most
  traded stocks first, a time limit per sync, and every stock is remembered
  so a stopped run carries on where it left off.
- **`backfill.py`** — fills in history the normal sync never fetches. Run
  `uv run python -m engine.backfill` (add `--price-years 3`, `--max-minutes 30`
  or `--no-fundamentals` as needed). It fetches older daily prices newest
  first and the Yahoo annual figures, then rebuilds the metrics. Use
  `--actions-from YYYY-MM-DD --actions-to YYYY-MM-DD --price-years 0
  --no-fundamentals` to recover and apply historical NSE corporate actions.
  Stop the engine's sync first: only one process can write the database at a
  time.
- **`metrics.py`** — combines prices and fundamentals into the single
  "daily metrics" table your queries actually run against: this week's
  return, 52-week high, P/E, ROE, debt/equity, 3-year growth, promoter %,
  and so on. Always uses the fundamentals number that was *known* on that
  date, never one from the future — the same rule a fair backtest needs.
- **`sync.py`** — the conductor: figures out which completed trading days of
  price data are missing since the last sync (it doesn't request today's
  bhavcopy while the session is still in progress) and downloads them one at
  a time, saving as it goes so a failure partway through doesn't lose
  anything already fetched); applies any new corporate actions; checks for
  new quarterly results and shareholding filings; asks Yahoo for annual
  figures (time limited); then rebuilds the daily metrics table, before the
  slow sector and announcement steps so a sync cut short there can't leave
  the metrics behind the prices.
- **`sectors.py`** — fills in each stock's sector from NSE's sector-index
  lists (Auto, Banks, IT, Pharma...). Covers only the few hundred larger
  stocks those lists contain; the rest stay blank.
- **`features.py`** — the ~46 named measurements per stock (trend, strength,
  breakout volume, delivery, latest-quarter earnings growth, promoter change,
  P/E vs its own history, seasonality, market backdrop). Each has an id like
  `M:TATAMOTORS:return_1w_pct`. A measurement without enough history behind
  it is blank, never guessed.
- **`signals.py`** — the Plan's yes/no flags (near all-time high, breakout,
  earnings acceleration, promoter selling...). A flag only fires on measured
  numbers; if any input is blank it stays off.
- **`graph.py`** — the per-run map of stocks, sectors and announcements:
  groups shortlisted stocks of one sector into a theme, and finds peers'
  recent order wins/results and events near when a stock's move began.
- **`announcements.py`** — downloads NSE's market-wide announcements, splits
  them into short chunks (ids like `E:TATAMOTORS:2026-10-03:1`) and stores
  them in ChromaDB so they can be looked up by stock or by meaning.
- **`research_prep.py`** — bundles all of the above for a shortlist: numbers,
  signals, latest announcements, peer events and sector themes. This is what
  the later AI step reads.
- **`outcomes.py`** — the HLD's "win / loss / time-out" rules for one pick
  (+10% target, -5% stop, a same-day touch counts as a loss, a gap below the
  stop is filled at the open). One function, shared by the backtest and the
  later Check Past Picks button so both judge identically.
- **`ranking.py`** — the code-only score used to pick the top 10 from a
  shortlist (multi-query hits, signals, recent strength). Its weights are
  fixed in advance, not tuned on backtest results.
- **`backtest.py`** — replays every week over past data: asks the Spring Boot
  read-only `GET /api/backtest/shortlists/{mode}?asOf=YYYY-MM-DD` endpoint for
  that date's shortlist (so it uses `queries.yaml` without starting a live
  research job), scores candidates with code, and counts only the top 10 as
  picks. Its `screened` group contains all query matches for comparison; it
  does not run the LLM research agent. Swing outcomes use a 30-trading-day
  window; Recovery uses 60 days. Writes a results table and report to
  `data/backtest/`. Run with `uv run python -m engine.backtest`.
- **`llm/`** — everything that talks to a model. `config/llm.yaml` says which
  provider and model answers each step (DeepSeek first, paid and cheap;
  Gemini, Groq, Mistral and Ollama as free fallbacks) and what to fall back to; nothing is hard-coded. `router.py` walks
  the chain: a timeout or server error is retried with 2s/4s waits, a rate
  limit moves on at once, a rejected key disables that provider until
  restart, and a provider with no key (or Ollama not running) is skipped.
  A note that fails halfway through streaming is thrown away and the next
  provider starts over. `mode` can be `live`, `offline` (Ollama only) or
  `mock` (fixed text from `tests/fixtures/llm/`, no network); the `LLM_MODE`
  environment variable overrides it. Keys go in `engine/.env` (see
  `.env.example`) and are never logged.
- **`cases.py`** — the engine's memory of past picks: how each closed pick ended
  and a 0-100 score for it (wins raise it, losses cut it, your thumbs adjust
  it). The research step looks up the 5 most similar past picks (same mode;
  anything scoring under 30 is ignored) and shows them to the writer as
  context. Cases are added when a pick closes, not when it is made.
- **`pipeline.py`** — the research steps (N1 summary, N2 rank, N3 write-up,
  N4 judge, one rewrite of weak notes, then save), wired together with
  LangGraph. Code cuts the shortlist to 25 first, sets entry/target/stop
  prices itself, checks that every claim cites a number or announcement that
  really exists, and lists every fired signal whether or not the model
  mentioned it. The model cites with short ids (`[m7]`, `[e2]`) and code
  expands them to the full ids straight away, which saves tokens in the note
  and again in the judge's input (the judge is still told what each cited value is
  called; ENGINE_SHORT_CITATION_IDS=false switches the short ids off); the note is
  asked to stay around 300 words
  and to open each section with a sentence that stands alone (the app's
  summary card is made from those sentences).
- **`main.py`** — the web server. Exposes `/engine/health` (is it running?)
  `/engine/sync` (go fetch the latest data, now including sectors and
  announcements) and `/engine/prepare` (numbers, signals and evidence for a
  shortlist), `/engine/cases/update` (record closed picks' outcomes) and `/engine/research` (runs the research pipeline and streams
  progress live). `/engine/health` also reports the LLM mode and whether each
  provider is enabled, disabled (no key), or disabled (auth failed).
- **`data/`** — small reference files bundled with the code. See
  `data/README.md`.
