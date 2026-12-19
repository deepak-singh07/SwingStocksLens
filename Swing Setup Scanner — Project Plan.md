# SwingStocksLens: Project Plan

Oct 15, 2026 · @anjali

## What the project does

The app has four buttons. Sync Market Data updates the stock database. Find Swing Picks and Find Recovery Picks run your queries, research the shortlist (up to 100) and suggest the few with the best chance of a 10–20% move. Check Past Picks scores earlier suggestions against what actually happened.

| Button | What it does | Spring Boot endpoint |
| --- | --- | --- |
| **Sync Market Data** | Fetches prices, results and filings from the last fetched date to today | `POST /api/data/sync` |
| **Find Swing Picks** | Runs M1–M3, merges up to 100 stocks, researches them, shows the top 5–10 | `POST /api/picks/swing` |
| **Find Recovery Picks** | Runs R1 plus the falling-knife filters, researches them, shows the top 5–10 | `POST /api/picks/recovery` |
| **Check Past Picks** | Checks every open pick against actual prices; stores win, loss or time-out | `POST /api/picks/validate` |

**How the buttons work together**

- A "Data as of" date sits next to Sync Market Data, so freshness is always visible.
- The Find and Check buttons warn when data is older than the last trading day ("Data is 3 days old. Sync first?") with a one-click Sync. They aren't blocked, so you can run on older data on purpose.
- All buttons are disabled while any one is running, so two jobs never write to the database at once.

**Inside Find Swing Picks / Find Recovery Picks**

1. Run the mode's queries on the database and merge the results (max 100).
2. Research each stock: compute its numbers, read recent announcements, check its sector and peers.
3. Rank and pick the strongest 5–10.
4. Explain each pick: why it could move, the evidence against it, and the price where the idea fails.
5. Save each pick as "open", with its checking window: 30 trading days for Swing, 60 for Recovery.

**Inside Check Past Picks**

For every open pick, the app compares the prices since the pick date with its levels:

| What happened | Result | Status |
| --- | --- | --- |
| Price hit +10% before falling 5% | Success | Win |
| Price fell to −5% (the invalidation level) first | Failure | Loss |
| Window ended without hitting either | Neutral, final return recorded | Time-out |
| Window not over, neither level hit | Keep waiting | Open |

- A pick can close early: a 12% jump in 6 days is marked a win on the next check.
- The check uses daily highs and lows, so even a late check finds the exact day a level was touched. If you don't check for two months, the next check settles everything at once.
- **Stored in SQLite:** status, close date, days taken, biggest gain and biggest drop, return at window end, plus your optional thumbs up or down.
- **Stored in ChromaDB:** the pick's case score goes up for a win and down for a loss, so future picks retrieve good past cases more often.
- A summary is shown afterwards, e.g. "12 open picks: 3 wins, 1 loss, 8 still open."

## Queries and the two modes

Momentum mode looks for strong stocks getting stronger; Recovery mode looks for strong companies that have been beaten down. They behave differently, so they get separate shortlists, separate extra filters and separate backtests.

**Momentum mode** (moves usually expected within days to a few weeks)

| Query | Conditions |
| --- | --- |
| M1. Near all-time high | Current price > 0.95 × all-time high; market cap > ₹10,000 cr; debt to equity < 1; ROCE > 10; ROE > 10 |
| M2. High growth, strong fundamentals | 3-year sales growth > 20%; 3-year profit growth > 20%; ROCE > 20; ROE > 20; debt to equity < 1; P/E > 10; market cap > ₹5,000 cr; promoter holding > 50% |
| M3. Volume spike, positive week | 1-week avg volume > 5 × 1-year avg volume; 1-week return > 5%; market cap > ₹500 cr |

**Recovery mode** (moves usually take weeks to months)

| Query | Conditions |
| --- | --- |
| R1. Strong stocks under correction | Down > 20% from 52-week high; 3-year sales growth > 20%; 3-year profit growth > 20%; ROCE > 20; ROE > 20; debt to equity < 1; P/E > 5; market cap > ₹1,000 cr; promoter holding > 50% |

**Merging and the 100 cap.** Results from all queries in a mode are merged. A stock that passes more than one query is flagged as a stronger candidate. If more than 100 pass, the top 100 by a simple pre-score are kept (relative strength vs Nifty in Momentum, a quality score in Recovery).

**Extra filters for M3** (small caps, so pump-and-dump risk):

- Minimum average daily traded value, so the stock can actually be bought and sold
- Delivery % rising during the spike, showing real buying rather than intraday churn
- Exclude stocks on NSE's surveillance lists (ASM/GSM)

**Extra filters for R1** (avoid falling knives):

1. **Why it fell:** compare its drop with Nifty and its sector. Market-wide falls pass; company-specific falls need an explanation.
2. **Latest quarter still strong:** sales and profit vs the same quarter last year.
3. **Promoters not selling or pledging.**
4. **Price has stopped falling:** a higher low, a reclaim of the 50-day average, or volume rising on up days.
5. **Cheap vs its own history:** current P/E below its 5-year median.
6. **No serious bad news** in recent announcements, checked by the LLM.

## Data: what we store and where it comes from

We store data for all NSE-listed stocks, since your queries reach down to ₹500 cr market cap, below the Nifty 500. Prices are easy and free; fundamentals are the main engineering work.

**Universe:** all NSE stocks for prices (one daily bhavcopy file already holds every stock). Fundamentals only for companies above ₹500 cr market cap, since no query goes lower.

| Query field | Calculated as | Source | Difficulty |
| --- | --- | --- | --- |
| Current price, 1-week return | Close today vs 5 trading days ago | NSE bhavcopy | Easy |
| 1-week and 1-year average volume | Average of last 5 and \~250 trading days | NSE bhavcopy | Easy |
| Down from 52-week high | (52w high − price) ÷ 52w high | NSE bhavcopy | Easy |
| All-time high | Highest split-adjusted price since listing | bhavcopy (10 yrs) + yfinance for older history | Medium |
| Market cap | Price × shares outstanding | Shareholding filings | Medium |
| Promoter holding | Promoter % of shares | NSE/BSE quarterly shareholding filings | Medium |
| P/E | Price ÷ trailing 4-quarter EPS | Quarterly results filings | Hard |
| 3-year sales and profit growth | Compounded growth from annual figures | Annual results filings | Hard |
| ROCE, ROE | Operating profit ÷ capital employed; net profit ÷ equity | Annual P&L + balance sheet | Hard |
| Debt to equity | Borrowings ÷ equity | Balance sheet (half-yearly) | Hard |

Fundamentals come from company filings on NSE/BSE, many in XBRL format, fetched only through free sources (NSE/BSE filings, yfinance) — no paid fundamentals API is used. If a field can't be fetched or parsed for a company from the free sources, that's surfaced as an explicit error rather than silently skipped or substituted. Every field must follow Screener's definitions, or shortlists won't match (see Evaluation).

**What Sync Market Data does:**

1. Read the last successfully fetched date.
2. Fetch every missing trading day up to today, skipping weekends and market holidays.
3. Check for new quarterly results and shareholding filings since the last fetch.
4. Adjust old prices for any new splits or bonus issues, so averages and highs stay correct.
5. Add new listings, mark delisted stocks.
6. Save the new last-fetched date only after everything succeeds, so a failed run never leaves gaps.
7. Show "Data as of" on screen, since today's close isn't published until after market hours.

The first sync downloads full history once. After that, each sync takes seconds. Rough size: about 5 million daily price rows, a few hundred MB in DuckDB.

## Architecture

The React app only talks to Spring Boot. Spring Boot owns your queries and the app's records, and calls the Python service for data updates and research.

&#91;embedded content: architecture · 3 services, 3 stores\]

Sync Market Data: Spring Boot asks Python to update DuckDB. Find Swing / Recovery Picks: Spring Boot runs your queries on DuckDB, sends the shortlist to Python for research, and streams the results back. Check Past Picks: Spring Boot compares prices in DuckDB, updates SQLite, then asks Python to update case scores in ChromaDB.

## Tech stack

Spring Boot is the main backend the frontend talks to; a Python service does the data and AI work, because the best libraries for both are in Python. They talk over REST.

**Frontend**

| Job | Technology |
| --- | --- |
| App | React + Vite + TypeScript |
| UI | Tailwind + shadcn/ui |
| API calls and caching | TanStack Query |
| Stock charts with moving averages | TradingView Lightweight Charts |
| Live text streaming | `EventSource` (SSE) |

**Spring Boot service (Java)**

| Job | Technology |
| --- | --- |
| REST API for the four buttons, job status | Spring Boot (Spring Web) |
| Query parser: Screener-style text to SQL | ANTLR grammar |
| Running queries on stock data | DuckDB via JDBC |
| Runs, reports, picks, outcomes | Spring Data JPA + SQLite (Postgres later) |
| Streaming the LLM text to the browser | `SseEmitter`, relaying the Python service's stream |
| Calling the Python service | Spring `RestClient` / `WebClient` |
| Check Past Picks: settle open picks | SQL on DuckDB prices, results saved via JPA |

**Python service**

| Job | Technology |
| --- | --- |
| Internal API | FastAPI |
| Price data | NSE bhavcopy via `jugaad-data` / `aynse`, older history via `yfinance` |
| Results, balance sheet, shareholding | NSE/BSE XBRL filings, parsed with `lxml` or Arelle |
| Announcement PDFs | PyMuPDF |
| Indicators and ratios | Polars |
| Knowledge graph | NetworkX |
| Embeddings | `sentence-transformers` (all-MiniLM-L6-v2) |
| Vector store | ChromaDB (`evidence`, `cases`) |
| LLM pipeline with judge and retry | LangGraph |
| LLM | Claude API: Haiku for summaries, Sonnet for ranking, write-up and judge |
| Backtest and similar-setup scoring | Polars + scikit-learn (nearest neighbours) |

**Shared**

| Job | Technology |
| --- | --- |
| Stock data store, read by both services | DuckDB file (Python writes, Spring Boot reads) |
| Packaging | Docker Compose: `frontend`, `api` (Spring Boot), `engine` (Python) |
| Tests | JUnit (Spring Boot), pytest (Python) |
| Secrets | `.env` (Claude API key, used only by the Python service) |

## How the tracingAI concepts are used

The core rule carries over unchanged: code computes every number, and the LLM only reasons over those numbers and cited text. It never sees raw price files.

**1. Parsing.** One parser per source, each producing clean, named numbers for each stock (like the JFR, OTEL and Prometheus parsers):

- Price parser: bhavcopy files to returns, moving averages, volume ratios, 52-week and all-time highs
- Fundamentals parser: XBRL filings to sales, profit, equity, debt, EPS, promoter %
- Announcement parser: PDFs to short text chunks with the date and company
- Query parser (Spring Boot, ANTLR): your queries to SQL, rejecting unknown fields instead of guessing

Output: a feature table of about 50–100 named measurements per shortlisted stock, each with a source reference.

**2. Deterministic floor signals** (like `HEAP_LEAK_TEXTBOOK`): obvious setups flagged by code so they're never missed.

| Signal | Rule (approximate) | Mode |
| --- | --- | --- |
| `STAGE2_BREAKOUT` | Breakout from a base on volume above 1.5× average, price above rising 50 and 200-day averages | Momentum |
| `NEAR_ATH` | Within 5% of all-time high | Momentum |
| `EARNINGS_ACCELERATION` | Profit growth rising 3 quarters in a row | Both |
| `MULTI_QUERY_HIT` | Passes 2+ queries | Both |
| `BELOW_200DMA` | Price below a falling 200-day average (warning) | Both |
| `MARKET_WIDE_DRAWDOWN` | Stock's fall is in line with its sector and Nifty | Recovery |
| `PROMOTER_SELLING_OR_PLEDGE` | Promoter stake down or pledge up last quarter (warning) | Both |
| `CORPORATE_ACTION` | Split, bonus or ex-dividend explains a price drop | Both |

**3. Knowledge graph** (NetworkX, built fresh each run): Stock → Sector → Peers, Stock → Business group, Stock → Announcements, Sector → Season.

- **Sector theme** (like `blast_radius`): if 8 shortlisted stocks are defence and the defence index is breaking out, they're grouped as one theme, not 8 separate ideas.
- **Peer spillover:** a peer posted strong results or won an order recently.
- **Event timing** (like `temporal_overlap`): did the move start right after results, an order win, the Budget or a festival season?

**4. Embeddings and vector store** (ChromaDB, two collections as before):

- `evidence`: announcement and news chunks per stock, retrieved when the LLM writes about that stock.
- `cases`: every past pick as a short setup description, plus what happened within its checking window. Retrieval ranks similar past cases by text similarity, matching signals, and how those cases actually turned out.

**5. LLM pipeline** (LangGraph, in the Python service):

| Node | Model | Job |
| --- | --- | --- |
| N1 Summary | Haiku | Short summary of each of the top 25 stocks' numbers |
| N2 Rank + RAG | Sonnet | Rank the 25, group sector themes, use similar past cases; choose the top 5–10 |
| N3 Write-up (streamed) | Sonnet | Per pick: why it could move 10–20%, the cause-and-effect chain, evidence against, what to watch. Entry, target and stop prices come from code |
| N4 Judge | Sonnet | Rejects any claim without a real measurement or announcement behind it; reruns N3 once |
| Save | none (code) | Store the report; add each pick to `cases` |

**6. Feedback loop.** Unlike tracingAI, no thumbs-up is needed: the market supplies the answer. The Check Past Picks button compares each open pick with actual prices (did it hit +10% before −5%?) and updates that case's score. Good cases rise in retrieval; bad ones sink. A thumbs-up/down from you is an optional extra signal.

## Output for each suggested stock

Each Find Swing Picks or Find Recovery Picks run produces the full shortlist (up to 100) plus the top 5–10 picks, each with:

- **Which queries it passed**, and any floor signals
- **Thesis:** why it could move 10–20%, in plain words
- **Evidence against it**
- **Similar past cases** and how they turned out
- **Plan:** entry zone, the price where the idea fails, target zone, expected timeframe
- **Chart** with 50 and 200-day averages and the key levels marked
- **Evidence chips:** click any claim to see the exact number or announcement behind it
- **Judge score**, with any rejected claims shown

Any percentage or hit rate shown in the app comes from the backtest and past cases, never from the LLM's own guess.

## Evaluation

Two separate checks: first that the queries return the right stocks, then that the picks actually beat the shortlist.

**1. Parser and data check (does our shortlist match Screener?)**

- On one chosen date, run each of your 4 queries on Screener manually and save the result lists.
- Run the same queries on our data for that date.
- Compare: stocks in both, only in Screener, only in ours. Each mismatch points to a field definition or data gap to fix.
- Target: at least 90% overlap per query before moving on.

**2. Backtest (do the picks work?)** This plays the role of tracingAI's `ground_truth.md`, and it's automatic.

- Replay every Monday over the past 5 years: run the queries as of that date, using only data public by then.
- Rank the shortlist and pick the top 10.
- Label each pick: did it hit +10% before −5% within 30 trading days (Momentum) or 60 trading days (Recovery)?

| Metric | Question it answers |
| --- | --- |
| Hit rate of picks vs. hit rate of the whole shortlist | Does the research step add anything beyond your queries? |
| Hit rate of the shortlist vs. all stocks | Do your queries themselves add an edge? |
| Average return per pick after costs | Is it worth trading? |
| Results by market condition (Nifty above / below 200-day) | Does it only work in bull markets? |
| Judge score vs. outcome | Do well-grounded theses do better? |

The LLM layer is expensive to replay over 5 years, so the backtest first tests the code-only ranking (features, floor signals, similar cases). The full LLM pipeline is then tested on a sample of dates, and on live picks going forward.

**Traps to avoid:** using today's Nifty list for past dates (survivorship bias), using results before their announcement date (look-ahead bias), and tuning rules on the same years you test on. In practice this means a rolling walk-forward split:

1. Tune on 2014–2019, test on 2020.
2. Tune on 2014–2020, test on 2021.
3. Keep rolling forward to the latest full year. Report only the test years.

## Build phases

About 8–9 weeks part-time. Phases 1–3 have no LLM at all, and the app is already useful at the end of Phase 3.

1. **Price data (week 1).** Python service downloads 10 years of bhavcopy into DuckDB, with split and bonus adjustment, and the incremental "since last fetched date" update.
   - *Exit:* M3 and the price parts of other queries can be computed for any date.
2. **Fundamentals (weeks 2–3).** Parse results, balance sheet and shareholding filings for companies above ₹500 cr; compute P/E, ROCE, ROE, debt to equity, 3-year growth, promoter %.
   - *Exit:* every field in your queries exists in DuckDB.
3. **Query engine + buttons (week 4).** Spring Boot: ANTLR query parser, SQL on DuckDB, merging, 100 cap, extra filters. React: the four buttons, the "Data as of" indicator, shortlist table.
   - *Exit:* at least 90% overlap with Screener for each query on the test date.
4. **Features, signals, graph (week 5).** Feature table per stock, floor signals, NetworkX sector and peer graph, announcement chunks into ChromaDB.
   - *Exit:* each shortlisted stock has its full feature table and grouped sector themes.
5. **Backtest (week 6).** Weekly replay over 5 years with code-only ranking.
   - *Exit:* the metrics table for both modes, written up honestly whatever it shows.
6. **LLM pipeline (week 7).** LangGraph N1–N4 (summary, rank, write-up, judge) with one retry, then Save; Spring Boot relays the stream via SSE.
   - *Exit:* 20 sampled reports pass the judge, with no invented numbers on manual check.
7. **Report UI + feedback (week 8).** Stock detail page with chart, thesis, plan and evidence chips; Check Past Picks button, feeding outcomes into `cases`.
   - *Exit:* full flow from Run to saved, scored picks.
8. **Hardening (week 9).** Docker Compose for all three services, error states, README with backtest results and a demo GIF.

## Risks and legal note

| Risk | Likelihood | Mitigation |
| --- | --- | --- |
| Fundamentals parsing takes much longer than planned | High | Start with fewer fields (P/E, ROE, growth) first; no paid API fallback — a field that can't be fetched/parsed from free sources is reported as a clear gap instead |
| Our ratios differ from Screener's definitions | High | The Screener overlap check in Evaluation; fix definitions field by field |
| Picks don't beat the shortlist | Medium | Still a valid result; report it honestly, and keep the research report as the product |
| Works only in rising markets | High | Report results by market condition; show a warning when Nifty is below its 200-day average |
| LLM invents a reason or number | Medium | Judge rejects claims without a cited measurement or announcement |
| NSE changes download formats or blocks requests | Medium | Cache everything locally; retry with backoff; resume from the last fetched date |
| Two services drift out of sync (API contract changes) | Medium | Shared request/response schemas with OpenAPI, and contract tests |

**Legal: keep live picks private.** In India, giving stock recommendations to others requires SEBI registration as a research analyst or investment adviser. Use the app for your own research. In a public demo, README or post, show the backtest and examples at least three months old, and don't present picks as advice. This is not legal advice; check the current rules before publishing anything live.

**Screener:** used only to manually check our query results during development. The app never logs in to or scrapes Screener.
