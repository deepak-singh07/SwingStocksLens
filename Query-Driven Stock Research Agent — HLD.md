# SwingStocksLens — HLD

Oct 17, 2026 · @anjali · Companion to the Project Plan

## How to read this doc

The Project Plan says *what* we're building and *when*. This doc says *how the pieces work together*, in enough detail to start coding. Each section stands on its own, so you can jump to the part you're building. Every technical word is explained in the glossary below.

**Glossary**

| Word | Plain meaning |
| --- | --- |
| Bhavcopy | NSE's daily file listing every stock's open, high, low, close price and volume for that day |
| Delivery % | Share of traded shares that buyers actually kept, rather than selling the same day |
| Corporate action | A company event that changes the share price mechanically: split, bonus issue, dividend |
| Split adjustment | Fixing old prices after a split so charts don't show a fake crash (e.g. halving old prices after a 1:2 split) |
| XBRL | A structured file format companies use to file results; easy for code to read, unlike PDFs |
| DuckDB | A database stored as one file, built to calculate quickly over millions of rows |
| SQLite | A database stored as one file, built for saving and updating small records |
| ChromaDB | A database that finds text by *meaning* rather than exact words |
| Embedding | A list of numbers representing a piece of text's meaning, so similar texts get similar numbers |
| Feature / measurement | One named number computed for a stock, like `return_1w` or `roe` |
| Signal | A yes/no flag set by a fixed rule, like "near all-time high" |
| LangGraph | A Python library for running LLM steps in order, with retries and shared state |
| Node | One step in the LangGraph pipeline, like "write the thesis" |
| Judge | An LLM step that checks another step's answer and rejects unsupported claims |
| Token | A chunk of text (about 4 characters) the LLM reads or writes; cost and limits are counted in tokens |
| SSE (Server-Sent Events) | A way for the server to push text to the browser bit by bit, so the thesis appears as it's written |
| Endpoint | One URL the backend answers, like `POST /api/data/sync` |
| Trading day | A day the stock market was open (not weekends or market holidays) |
| Pick | One stock suggested by a Find button, saved with its date and price levels |
| Case | A past pick saved in ChromaDB with its outcome, used to find similar setups later |

## Who does what

The browser only talks to Spring Boot. Spring Boot is the boss: it owns the buttons, your queries and the app's records. The Python service is the worker: it fetches and parses data and does all the AI work, only when Spring Boot asks.

| Part | Owns | Never does |
| --- | --- | --- |
| **React app** (browser) | The four buttons, "Data as of" date, shortlist table, stock pages, charts, live thesis text | Any calculation or data fetching |
| **Spring Boot** (Java) | All endpoints the browser calls; job status; parsing your queries; running them on DuckDB; the 100 cap and merging; saving runs, picks and outcomes in SQLite; Check Past Picks logic; relaying live text to the browser | Downloading market data, calling the LLM, embeddings |
| **Python service** | Downloading and parsing NSE/BSE data into DuckDB; computing features and signals; the knowledge graph; ChromaDB; the LangGraph pipeline and Claude API calls | Talking to the browser; deciding which stocks are shortlisted |

**Why this split:** Spring Boot keeps the app logic you'd show in a Java interview. Python keeps the data and AI work where the best libraries are. Each side can be tested on its own.

**One rule to remember:** only the Python service has the Claude API key. Spring Boot never calls Claude directly.

## What happens behind each button

Each button starts one job. Only one job runs at a time; the others are greyed out until it finishes. Every job gets a `job_id` so the browser can show progress.

**1. Sync Market Data**

1. **React** calls `POST /api/data/sync`.
2. **Spring Boot** checks no other job is running, creates a job record (status "running"), and closes its own DuckDB connection.
3. **Spring Boot** calls Python: `POST /engine/sync`.
4. **Python** opens DuckDB for writing, fetches every missing trading day and new filing, and adjusts prices for splits (details in *Sync Market Data in detail*).
5. **Python** closes DuckDB and replies with a summary, e.g. "Fetched 4 days, 12 new results, 1 split adjusted. Data as of 16 Oct."
6. **Spring Boot** marks the job "done", reopens DuckDB read-only, and the browser shows the new "Data as of" date.

**2. Find Swing Picks** (Find Recovery Picks works the same way with its own queries)

1. **React** calls `POST /api/picks/swing`. If data is older than the last trading day, it first asks "Data is 3 days old. Sync first?"
2. **Spring Boot** checks for an existing unfinished run of this mode at the same data-as-of date (status "running" or "failed" with picks still missing). If found, it **resumes that run_id** instead of starting a new one — skip to step 5, only for the stocks that don't already have a saved pick. Otherwise it starts a new run (steps 2–4 below).
3. **Spring Boot** parses queries M1, M2 and M3, turns each into SQL, and runs them on DuckDB.
4. **Spring Boot** merges the results, flags stocks that passed more than one query, applies the extra filters, and keeps at most 100.
5. **Spring Boot** saves the shortlist in SQLite immediately and shows it in the browser straight away — this survives even if everything after fails.
6. **Spring Boot** sends the shortlist (or, on resume, just the symbols still missing a pick) to Python: `POST /engine/research`.
7. **Python** computes each stock's numbers, sets signals, builds the graph, pulls announcements and similar past cases, then runs the LLM steps (N1 to N4) one stock at a time.
8. **Python** streams the write-up text back as it's written; **Spring Boot** passes it to the browser live. As soon as a `pick_ready` event arrives for a stock, **Spring Boot saves that pick in SQLite immediately** as "open" with its entry price and levels — picks are never held back and saved only at the end of the batch.
9. If the job fails partway (Python crashes, Claude API exhausts its retries, app restarts), whatever picks were already saved in step 8 stay saved, and the run is marked "failed" rather than silently incomplete. Pressing **Find Swing Picks** again (before the next Sync moves the data-as-of date) resumes via step 2: only the still-missing stocks are sent to Python again — already-saved picks are never redone or re-billed to the LLM.

**3. Check Past Picks**

1. **React** calls `POST /api/picks/validate`.
2. **Spring Boot** loads every "open" pick from SQLite.
3. **Spring Boot** checks picks **one at a time**: reads a stock's daily highs and lows since its pick date from DuckDB, applies the win/loss/time-out rules, and **saves that pick's result in SQLite immediately**, with `case_synced = false`. If the job fails partway through the list, picks already checked stay closed, saved, and simply aren't "open" any more for the next run — the remaining ones are still "open" and get checked next time.
4. Once every open pick has been checked (across however many runs it took), **Spring Boot** finds closed picks where `case_synced = false` and sends just those to Python: `POST /engine/cases/update`.
5. **Python** updates each case's score in ChromaDB and returns which pick ids succeeded; **Spring Boot** marks those `case_synced = true`. If this step fails or only partly succeeds, the next run of Check Past Picks retries only the picks still marked `case_synced = false` — it doesn't recheck prices for picks that are already closed.
6. The browser shows a summary, e.g. "12 open picks: 3 wins, 1 loss, 8 still open."

## Where data lives

Three files: DuckDB holds market data, SQLite holds the app's records, ChromaDB holds text for searching by meaning.

**DuckDB (`market.duckdb`): market data, written by Python, read by Spring Boot**

| Table | One row means | Main columns |
| --- | --- | --- |
| `stocks` | One company | symbol, name, sector, industry, listing date, status (active / delisted) |
| `daily_prices` | One stock on one trading day | symbol, date, open, high, low, close, volume, delivery %, adjustment factor |
| `index_prices` | One index on one trading day | index name, date, close |
| `corporate_actions` | One split, bonus or dividend | symbol, ex-date, type, ratio or amount |
| `quarterly_results` | One company's results for one quarter | symbol, quarter end, **announced date**, sales, operating profit, net profit, EPS |
| `annual_financials` | One company's full year | symbol, fiscal year, sales, operating profit, net profit, equity, borrowings |
| `shareholding` | One company's holding pattern for one quarter | symbol, quarter end, filed date, promoter %, pledged %, shares outstanding |
| `surveillance` | One stock on an NSE watch list | symbol, list (ASM / GSM), stage, from date, to date |
| `daily_metrics` | Every query field for one stock on one day, pre-computed | symbol, date, market cap, P/E, ROE, ROCE, debt to equity, 3-year growth, 1-week return, volume averages, 52-week and all-time high, 50 and 200-day averages |
| `sync_state` | Bookkeeping | last fetched date, last successful sync time |

Your queries run against `daily_metrics`. Python fills it at the end of every sync, so a query is a fast lookup rather than a fresh calculation.

**SQLite (`app.db`): the app's records, owned by Spring Boot**

| Table | One row means | Main columns |
| --- | --- | --- |
| `jobs` | One button press | type, status (running / done / failed), start, end, message |
| `runs` | One Find Swing or Find Recovery run | mode, data-as-of date, shortlist size, created at |
| `shortlist` | One stock on a run's shortlist | run, symbol, queries passed, multi-query flag, pre-score |
| `picks` | One suggested stock | run, symbol, mode, pick date, entry price, target price, stop price, window (days), thesis, plan, judge score, status, closed on, days taken, biggest gain, biggest drop, end return, your rating, **case_synced** (has this closed pick's outcome reached ChromaDB yet?) |
| `pick_evidence` | One claim in a pick's thesis | pick, claim text, the number or announcement it cites |

**ChromaDB (folder `chroma/`): text search by meaning, owned by Python**

| Collection | One entry means | Extra details stored with it |
| --- | --- | --- |
| `evidence` | One chunk of an announcement or filing | symbol, date, type (results, order win, deal), source link |
| `cases` | One past pick, written as a short setup description | pick id, mode, signals, sector, outcome, case score |

**The DuckDB locking rule.** DuckDB lets only one program write at a time, and while one is writing, others can't open it.

- Spring Boot normally keeps DuckDB open **read-only**.
- Before a sync, Spring Boot **closes** its connection; Python opens it for writing.
- After the sync, Python closes it; Spring Boot reopens it read-only.
- Python's research step only **reads** DuckDB, so it can run while Spring Boot has it open read-only.
- Because only one button runs at a time, these never clash.

## Sync Market Data in detail

Sync fetches one trading day at a time from the day after `last_fetched_date` up to today, saving after each day, so a failure never loses earlier progress.

**The steps (all inside the Python service)**

1. Read `last_fetched_date` from `sync_state`. On the very first sync, start 10 years back (older prices come from yfinance only for all-time highs).
2. List every date from the next day to today. Skip weekends and NSE market holidays (NSE publishes the holiday list yearly; keep it in a small file).
3. For each remaining date:
   1. Download that day's bhavcopy and delivery file.
   2. Save the rows in `daily_prices` and `index_prices`.
   3. Set `last_fetched_date` to that date. This happens per day, so if day 4 of 5 fails, days 1–3 stay saved.
4. Fetch new corporate actions and apply split and bonus adjustments (below).
5. Fetch new quarterly results, annual figures and shareholding filings published since the last sync.
6. Fetch new announcements, split them into chunks, and add them to ChromaDB `evidence`.
7. Refresh the surveillance list and add any newly listed stocks to `stocks`.
8. Recompute `daily_metrics` for the new dates.
9. Return a summary to Spring Boot.

**Split and bonus adjustment, with an example**

A stock trades at ₹1,000 and splits 1:2 on 10 March. From 10 March it trades around ₹500. Nothing bad happened, but the raw chart shows a 50% crash.

Fix: multiply every price **before** 10 March by 0.5, and every volume by 2. Now the chart is smooth, and moving averages, 52-week highs and all-time highs stay correct. A bonus issue is handled the same way using its ratio. Dividends are not adjusted; they're only flagged, since the price drop is small.

**The "no peeking" rule for results**

Every result row stores the date it was **announced**, not just the quarter it covers. A June-quarter result announced on 8 August only counts in `daily_metrics` from 8 August onwards. Without this, backtests would use numbers nobody had yet.

**When a day's file is missing**

- If the date is a known holiday: skip it.
- If not: retry 3 times with a short wait. Still missing: stop the sync, keep everything saved so far, and report "Stopped at 12 Oct: NSE file not available. Press Sync again later."

**How long it takes:** the first sync downloads about 2,500 days of files and can take an hour or more. After that, a sync covering a few days takes seconds to a few minutes.

## The query language

Your queries are written exactly as on Screener. Spring Boot reads them with a small ANTLR grammar, maps each field name to a column in `daily_metrics`, and builds one SQL query.

**Where queries live:** a file `queries.yaml` in the Spring Boot project. Each entry has a mode (swing / recovery), a short name (M1, M2, M3, R1), the query text, and a version number. Changing a query means editing this file; the version is saved with every run, so old results stay explainable.

**What the grammar accepts**

- Conditions joined by `AND` or `OR`, with brackets for grouping
- Comparisons: `>`, `<`, `>=`, `<=`, `=`
- On the right side: a number (`20`, `20%`, `0.95`), another field, or a field times a number (`0.95 * High price all time`, `Volume 1year average * 5`)
- Field names are matched ignoring upper/lower case and extra spaces
- `20%` and `20` mean the same thing for percentage fields

**Field names and their columns**

| Field name in your query | Column in `daily_metrics` | Unit |
| --- | --- | --- |
| Current price | `close` | ₹ |
| High price all time | `high_all_time` | ₹ |
| Down from 52w high | `down_from_52w_high_pct` | % |
| Market Capitalization | `market_cap_cr` | ₹ crore |
| Debt to equity | `debt_to_equity` | ratio |
| Return on capital employed | `roce_pct` | % |
| Return on equity | `roe_pct` | % |
| Sales growth 3Years | `sales_cagr_3y_pct` | % |
| Profit growth 3Years | `profit_cagr_3y_pct` | % |
| Price to Earning | `pe` | ratio |
| Promoter holding | `promoter_pct` | % |
| Volume 1week average | `vol_avg_1w` | shares |
| Volume 1year average | `vol_avg_1y` | shares |
| Return over 1week | `return_1w_pct` | % |

**An example.** `Return over 1week > 5 AND Market Capitalization > 500` becomes:

```sql
SELECT symbol FROM daily_metrics
WHERE date = :data_as_of
  AND return_1w_pct > 5
  AND market_cap_cr > 500;
```

**When something is wrong, the parser stops with a clear message instead of guessing:**

- Unknown field: "Unknown field 'Sales growth 3 Yrs'. Did you mean 'Sales growth 3Years'?"
- Broken syntax: "Expected a number after '>' on line 2."
- A stock missing a value (e.g. no P/E because profit is negative) simply doesn't pass that condition, the same as on Screener.

## The research step

Code does all the math first, narrows the shortlist to the 25 strongest by a code-only score, and only those 25 go to the LLM. This keeps cost and time low; the LLM never sees raw price files.

**Step A: numbers for each shortlisted stock (about 60 per stock)**

Each number has a fixed name and an id like `M:TATAMOTORS:return_1w_pct`, so any claim can point back to it.

| Group | Examples |
| --- | --- |
| Trend | price vs 20, 50, 150, 200-day averages; are the averages rising |
| Strength | 1, 3, 6, 12-month return vs Nifty and vs its sector; % below 52-week and all-time high |
| Base and breakout | weeks in base; depth of pullbacks; breakout volume vs 50-day average |
| Volume and delivery | delivery % vs its 20-day average; volume on up days vs down days |
| Earnings | latest quarter sales and profit vs same quarter last year; growth trend over 3 quarters; days since results |
| Valuation | P/E vs its own 5-year median and vs its sector |
| Ownership | promoter % change; pledged % change |
| Seasonality | the stock's and sector's average return in the same weeks of the past 10 years |
| Market | Nifty above or below its 200-day average; % of stocks above their 50-day average |

**Step B: signals.** Fixed rules set yes/no flags such as `NEAR_ATH`, `STAGE2_BREAKOUT`, `EARNINGS_ACCELERATION`, `PROMOTER_SELLING_OR_PLEDGE` (full list in the Project Plan). A signal that fires must be mentioned in the final report, even if the LLM leaves it out.

**Step C: knowledge graph.** A small map built for this run only:

- **Dots:** stocks, sectors, business groups, announcements
- **Lines:** stock *belongs to* sector; stock *is a peer of* stock; stock *is part of* group; announcement *is about* stock
- **What it's used for:** grouping shortlisted stocks of the same sector into one theme; noticing a peer's recent good results or order win; checking whether a move started right after an event

**Step D: pre-score and cut to 25.** A simple code score (relative strength, signals, earnings trend, similar-case hit rate) ranks the shortlist; the top 25 continue.

**Step E: retrieval.** For each of the 25, pull its latest announcement chunks from `evidence` (each with an id like `E:TATAMOTORS:2026-10-03:1`), and the 5 most similar past cases from `cases`.

**Step F: LLM steps (LangGraph)**

| Step | Model | Gets | Gives back | Max tokens in / out |
| --- | --- | --- | --- | --- |
| N1 Summary | Haiku | Numbers and signals for the 25 | 3 short lines per stock | 12k / 2k |
| N2 Rank | Sonnet | N1 summaries, sector themes, similar cases | Top 5–10 with a one-line reason each | 10k / 1.5k |
| N3 Write-up (live) | Sonnet | Full numbers, announcements, similar cases, and the code-set entry, target and stop prices for each pick | Why it could move 10–20%, the cause-and-effect chain, evidence against, what to watch | 8k / 1.8k per pick |
| N4 Judge | Sonnet | N3's write-ups plus the evidence list | Score 0–100 and a list of unsupported claims | 10k / 1k |
| Save | none (code) | Everything above | Picks returned to Spring Boot; new cases in ChromaDB | none |

When input exceeds a limit, the lowest-ranked items are dropped first, with a note saying how many were left out.

**Judge rules**

- Every claim must cite an `M:` or `E:` id that really exists for this run. A missing or made-up id scores 0 for grounding.
- Score parts: evidence 35, logic 25, specific plan 20, how to check it 10, risks stated 10.
- Below 60: N3 is rerun once with the judge's feedback. Still below 60: the pick is saved but marked "low confidence" and never added to `cases`.

**The live text** from N3 is sent bit by bit through a queue kept outside the LangGraph state, as in tracingAI, so retries never mix up the stream.

## Check Past Picks: the exact rules

Each pick is judged on fixed price levels set the day it was picked, walking forward one trading day at a time until a level is hit or the window ends.

**Levels set at pick time**

- **Entry price:** the closing price on the pick's data-as-of date
- **Target:** entry × 1.10 (+10%)
- **Stop:** entry × 0.95 (−5%)
- **Window:** the next 20 trading days for Swing picks, 60 for Recovery picks

**Walking through the days**

For each trading day after the pick date, using that day's high and low:

1. High reached the target and low didn't reach the stop: **Win**, closed that day.
2. Low reached the stop and high didn't reach the target: **Loss**, closed that day.
3. Both touched on the same day: **Loss**. Daily data can't show which came first, so we assume the worse case.
4. Neither: move to the next day.
5. Window ended with neither: **Time-out**, with the return at the window's last close recorded.
6. Window not over yet and no data beyond today: stays **Open**.

**Special cases**

- A split or bonus during the window: prices are already adjusted, so the comparison stays fair.
- Stock suspended or delisted during the window: closed as **No data** and left out of win-rate stats.

**What gets saved in `picks`:** status, closed-on date, days taken, biggest gain and biggest drop during the window, return at window end.

**How the case score changes in ChromaDB** (score runs 0–100, starts at the pick's judge score, and is clamped back into 0–100 after every change):

| Outcome | Change | Why |
| --- | --- | --- |
| Win | + 10 × (1 − score/100) | Smaller boosts near the top |
| Loss | − 15 × (score/100) | A confident pick that failed drops fast |
| Time-out, positive return | + 3 | Small credit |
| Time-out, negative return | − 3 | Small penalty |
| Your thumbs up | + 6 × (1 − score/100) | Optional, on top of the market result |
| Your thumbs down | − 10 × (score/100) | Optional |

Cases scoring below 30 are never shown as similar past cases. *Example:* a pick with judge score 80 that hits its stop drops to 80 − 15 × 0.8 = 68.

## APIs

Button calls return a `job_id` straight away; the browser then follows progress through a live event stream. Nothing makes the browser wait on one long request.

**Browser → Spring Boot**

| Method and path | What it does |
| --- | --- |
| `GET /api/status` | Data-as-of date, and the running job if any |
| `POST /api/data/sync` | Start Sync Market Data; returns `job_id` |
| `POST /api/picks/swing` | Start Find Swing Picks; returns `job_id` and `run_id` |
| `POST /api/picks/recovery` | Start Find Recovery Picks; returns `job_id` and `run_id` |
| `POST /api/picks/validate` | Start Check Past Picks; returns `job_id` |
| `GET /api/jobs/{job_id}/stream` | Live events for that job (see below) |
| `GET /api/runs` | Past runs, newest first |
| `GET /api/runs/{run_id}` | A run's shortlist and picks |
| `GET /api/picks?status=open` | Picks filtered by status |
| `GET /api/picks/{pick_id}` | One pick: thesis, plan, evidence, outcome |
| `POST /api/picks/{pick_id}/feedback` | Your thumbs up or down |
| `GET /api/stocks/{symbol}/chart` | Daily prices and averages for the chart |

If a button is pressed while another job runs, Spring Boot answers `409 Conflict` with "Sync Market Data is running, try again when it finishes."

**Spring Boot → Python service** (internal only, never exposed to the browser)

| Method and path | What it does |
| --- | --- |
| `POST /engine/sync` | Run the sync; streams progress lines, ends with a summary |
| `POST /engine/research` | Send the shortlist and mode; streams the research events, ends with the final picks |
| `POST /engine/cases/update` | Send closed picks and their outcomes; Python updates case scores |
| `GET /engine/health` | Is the Python service up? |

**Live events sent to the browser**

| Event | When | Example data |
| --- | --- | --- |
| `progress` | During any job | `{"step":"Fetching 14 Oct","done":3,"total":5}` |
| `shortlist_ready` | Find buttons, after queries run | `{"count":64,"multi_query":11}` |
| `step_start` | Each LLM step begins | `{"step":"N3","symbol":"TATAMOTORS"}` |
| `text` | Thesis or plan being written | `{"symbol":"TATAMOTORS","text":"Breaking out of a 7-week base "}` |
| `pick_ready` | One pick finished | `{"pick_id":"...","symbol":"TATAMOTORS"}` |
| `judge_score` | After the judge | `{"symbol":"TATAMOTORS","score":82,"retried":false}` |
| `error` | Something failed | `{"message":"...","fatal":false}` |
| `done` | Job finished | `{"summary":"3 wins, 1 loss, 8 open"}` |

## When things go wrong

Every failure is shown to you in plain words, keeps whatever was already saved, and never pretends a partial result is complete.

| What fails | What the app does | What you see |
| --- | --- | --- |
| NSE file missing for a trading day | Retry 3 times, then stop the sync; earlier days stay saved | "Stopped at 12 Oct: NSE file not available. Press Sync again later." |
| A filing can't be parsed | Skip that company's filing, log it, carry on | "Synced. 2 filings couldn't be read: \[list\]" |
| A fundamentals field can't be fetched from free sources (NSE/BSE filing, yfinance) | Leave that field null for the company, log it; no paid API is used as a fallback | "Synced. 4 companies missing ROCE this quarter — no free source had it: \[list\]" |
| Python service is down | Job fails immediately | "Research engine isn't running. Start it and try again." |
| Data older than the last trading day | Warn, but allow the run | "Data is 3 days old. Sync first?" |
| Query has an unknown field or bad syntax | Stop before running anything | The exact field or line, with a suggestion |
| A query returns 0 stocks | Continue with the other queries | "M2 found no stocks today." |
| All queries return 0 stocks | End the run cleanly | "No stocks passed today's queries." |
| Claude API slow or rate-limited | Retry 3 times with growing waits; then skip that step | Shortlist still shown; "Research couldn't finish: \[reason\]" |
| Judge scores below 60 twice | Save the pick marked low confidence; keep it out of `cases` | A "Low confidence" badge on that pick |
| Another job already running | Refuse the new one | "Sync Market Data is running, try again when it finishes." |
| App restarted mid-job | On startup, mark any "running" job as failed. Whatever was already saved (shortlist, finished picks, checked picks, synced cases) stays saved | "Last job was interrupted. Run it again." — running it again resumes from what's already saved instead of starting over, for every button including Sync |

## Default settings

All tunable numbers live in one config file per service, so changing a rule never means editing code. These are starting values; the backtest will tell you which to change.

| Setting | Default | Used in |
| --- | --- | --- |
| Shortlist cap | 100 stocks | Find buttons |
| Stocks sent to the LLM | Top 25 by code score | Research |
| Final picks shown | 5–10 per run | Research |
| Target | +10% from entry | Check Past Picks |
| Stop | −5% from entry | Check Past Picks |
| Window | 20 trading days (Swing), 60 (Recovery) | Check Past Picks |
| Judge pass mark | 60 / 100 | Research |
| Judge retries | 1 | Research |
| Similar cases retrieved | 5 per stock | Research |
| Minimum case score to be retrieved | 30 | Research |
| History on first sync | 10 years | Sync |
| Fundamentals fetched for | Companies above ₹500 crore market cap | Sync |
| Paid fundamentals API | Not used — free sources only (NSE/BSE filings, yfinance) | Sync |
| Missing-file retries | 3 | Sync |
| Claude API retries | 3, with growing waits | Research |
| M3 minimum daily traded value | ₹5 crore | Find Swing Picks |
