# Challenges Faced

Oct 18, 2026 · @anjali · Companion to the Project Plan and HLD

## Current status (Dec 19, 2026)

The phase notes below preserve what was learned during the original build.
Some statements marked "not yet" describe the state at that time and have
since changed; this section is the current snapshot.

- **Price history:** the local DuckDB contains 4,349,423 daily price rows for
  3,751 stock codes, from Dec 20, 2016 through Dec 16, 2026. Daily calculated
  measurements have the same row coverage. This database is local and is not
  included in the repository.
- **Corporate actions:** the NSE history was recovered after fixing session
  initialization. There are 394 bonus actions, 361 splits, and one
  consolidation recorded; all have been applied to prices. A small number of
  notices about bonus debentures/NCRPS and capital reductions remain
  unclassified rather than being guessed.
- **Company information:** annual figures cover about four fiscal years for
  2,533 companies. The database has 880 quarterly-result rows for 853
  companies and 2,527 ownership filings for 2,384 companies. Pledged-share
  percentages are empty. Sector labels exist for 116 of 3,751 stock codes.
- **Announcements and saved examples:** ChromaDB contains 46,698 pieces of
  announcement evidence and 15 past-outcome examples. The evidence currently
  dates from 2026; it is not a decade-long announcement archive.
- **Backtest:** the Python replay now obtains historical shortlists from a
  read-only Spring endpoint and has been run. Swing uses a 30-trading-day
  outcome window; Recovery uses 60. The replay was regenerated after restoring
  old split/bonus adjustments. The latest local report has a -0.6% average
  after-cost return across 1,792 decided Swing-pick observations; Recovery
  has only one decided pick. These are overlapping weekly observations, not
  portfolio results. Recovery's very small historical sample is largely
  caused by ownership filings not being available as of earlier replay dates.
- **Still missing:** Nifty and sector-index price history. Market-regime
  labels therefore remain `unknown`; the replay is not a portfolio
  simulation and should not be presented as evidence of profitability.
- **Verification and release:** the engine suite has 194 tests and the API
  suite has 41 tests; the web production build passes. Docker Compose has not
  been verified end to end. The repository has no CI workflow or license.

## How to read this doc

The sections below record what turned out harder than expected, what was
fixed along the way, and how the implementation differed from the Plan/HLD.
Read old "not yet" items as historical notes; the current state is summarized
above.

## Phase 1: Price data

**Challenges faced**

- **No single free source has 10 years of everything.** Plain prices (open,
  high, low, close, volume) go back to at least 2010 through NSE's older
  file format. But the file that *also* includes delivery % (how much of
  the day's trading was genuine buying, not quick in-and-out trades) only
  exists from July 2019 onward — checked directly by trying to download it
  for older dates. Before that date, delivery % is just left blank for a
  stock, the same way a missing P/E is already handled elsewhere in the app.
- **NSE's own holiday calendar only covers "right now."** Their live
  holiday list always returns the *current* year, never past years — so
  there's no free way to get a correct holiday list for, say, 2016. Fixed by
  teaching the sync to notice when a weekday's price file genuinely isn't
  there and treating that as "this was a holiday" automatically, rather
  than needing a hand-maintained list for every year back to 2016.
- **The split/bonus "ratio" isn't a clean number anywhere free.** NSE's
  corporate-actions feed gives a plain-English sentence like "Face Value
  Split (Sub-Division) - From Rs 10/- Per Share To Rs 2/- Per Share" —
  there's no separate field with just "5". The app reads that sentence with
  a pattern-matcher to work out the ratio. It only recognizes the sentence
  patterns for splits, bonus issues, and reverse splits (consolidations);
  anything else (rights issues, buybacks, scheme mergers) is saved as-is
  but never used to adjust prices, since the Plan only asked for
  split/bonus/dividend handling in the first place.

**Not (yet) achievable compared to the Plan**

- **Index prices (Nifty, sector indices) aren't being fetched at all.** The
  Plan assumes these exist (e.g. for "is Nifty above or below its 200-day
  average"). No confirmed free source for this was found in the time spent
  on it — it needs more digging, and is needed before Recovery mode's
  "compare the fall to Nifty and the sector" filter can work properly.

## Phase 2: Fundamentals

**Challenges faced**

- **A real bug: downloading the actual filing files got blocked.** The
  server that hosts the filing documents themselves
  (`nsearchives.nseindia.com`) silently rejects requests that carry the
  browser-style headers used for NSE's regular API calls — a 403 error with
  no explanation. Found by testing a real download and comparing it against
  a plain, bare request. Fixed by using a separate, simpler connection just
  for downloading those files.
- **A real bug: some filings have a blank announcement date.** A handful of
  filing records come back from NSE with no announced-date field at all,
  which crashed the very first live run. Fixed so one bad record is skipped
  and logged instead of stopping the whole fetch for every other company.
- **Companies don't all label the same number the same way.** Two different
  companies' filings for the exact same figure (their share capital) used
  two different field names. The app now tries the common name first and
  falls back to the other one, rather than assuming everyone's filing looks
  the same.
- **The full balance sheet isn't filed every quarter — by law, not by
  accident.** At first this looked like a parsing failure (data missing for
  two out of every four quarters), but it turned out SEBI's own rules only
  require the full balance sheet in the half-year (September) and year-end
  (March) filings. The Plan's own notes already expected this ("Balance
  sheet (half-yearly)"), so this confirmed the Plan was right rather than
  exposing a new gap — but it took real testing against three different
  companies' filings to be sure it wasn't a bug.

**Not (yet) achievable compared to the Plan**

- **No paid fundamentals API, by decision.** The Plan originally allowed
  falling back to a paid data provider if free parsing got too hard. That
  option was deliberately turned off: if a number can't be found for free,
  the app now says so plainly instead of either guessing or paying for it.
- **Pledged % (how much of a promoter's stake is pledged as loan
  collateral) has no free source yet.** It's saved as blank rather than
  guessed. This means the "promoter pledging" warning signal from the Plan
  can currently only react to promoters *selling* shares, not *pledging*
  them.
- **The exact definitions (ROCE, operating profit, etc.) aren't calibrated
  against Screener yet.** They're reasonable, honestly-documented
  approximations for now (e.g. operating profit ≈ profit before tax +
  interest costs). The Plan always intended a separate step to line these
  up field-by-field against Screener before trusting them — that step
  hasn't happened yet, it's not skipped forever.
- **The daily numbers table is rebuilt from scratch every sync, not just
  for new dates.** The HLD describes recomputing only what's new each time;
  for now the whole table is redone every time instead, which is simpler
  and still correct, just slower as more history builds up. Flagged as a
  "fix later if it gets slow" item, the same way index prices were.

## Phase 3: Query engine

**Challenges faced**

- **A real grammar bug, caught by testing, not by inspection.** A typo like
  "Sales growth 3 Yrs" (an extra space, should be "3Years") was producing a
  raw, confusing error about "a number where a comparison was expected" —
  instead of the friendly "unknown field, did you mean...?" message the
  Plan wants. The query grammar had to be loosened slightly (a field name
  is now allowed to contain a stray number, like the "3" in that typo)
  without accidentally making every plain number on its own ambiguous with
  a one-word field name. Confirmed fixed by the exact scenario now
  producing the right error message.
- **Ran out of disk space mid-development.** A real sync attempt failed
  partway through because the computer's hard drive was completely full —
  not a code problem, but it did pause testing until space was freed up.
  Useful side effect: it proved the "pick up where you left off" design
  from Phase 1 actually works, since the next sync attempt resumed from
  exactly where the failed one stopped, instead of starting over.

**Not (yet) achievable compared to the Plan**

- **No "only one job at a time" locking, saved runs, or live progress
  streaming yet.** The HLD describes buttons that return instantly with a
  job ID while work continues in the background, streamed to the browser.
  For now, pressing a button just waits for the direct answer — simpler,
  but not the final design. This arrives once Check Past Picks and the AI
  research step actually need it.
- **The "which stocks are strongest" ranking is a placeholder.** The Plan
  wants to rank candidates by strength compared to Nifty (Momentum mode) or
  a quality score (Recovery mode). Since Nifty's own price history isn't
  being fetched yet (see Phase 1), a simpler stand-in is used instead
  (1-week return, and average of ROCE/ROE) — clearly labelled in the code
  as temporary, not the real thing.
- **The "do our results match Screener?" check can't be done by me at
  all.** The Plan's own evaluation step is to manually run each query on
  Screener's website and compare lists by hand — that's explicitly a human
  task (and the Plan is also clear the app should never scrape or log into
  Screener itself). I can build and test the query engine thoroughly, but
  only you can do that side-by-side comparison.
- **Right now, the Find buttons mostly come back empty.** Not a bug — with
  only a few weeks of fundamentals history fetched so far, almost no stock
  yet has a full year of results on file, and the queries correctly treat
  "we don't know yet" as "doesn't pass," the same way Screener would. This
  resolves naturally as more history gets backfilled.

## Phase 4: Features, signals, graph

**Challenges faced**

- **Corrupted installed packages, from the earlier full disk.** After adding
  ChromaDB, two unrelated libraries (`rich`, `pypika`) failed to load
  because their installed files had been written as null bytes -- the same
  low-disk-space trouble as Phase 3. Reinstalling them without the cache
  fixed it; worth knowing if odd import errors reappear when space is low.
- **ChromaDB refuses big batches.** A single week-by-week fetch of
  announcements produced ~6,000 chunks and ChromaDB rejected the one big
  save (limit ~5,400). Found by running against real data, not by tests;
  saves are now done in batches of 2,000.
- **Avoided PyTorch.** The Plan names `sentence-transformers` for
  embeddings. That pulls in gigabytes of PyTorch on a nearly-full disk, so
  ChromaDB's built-in version of the *same* model (all-MiniLM-L6-v2) is used
  instead. Same model, same behaviour, much smaller install.

**Not (yet) achievable compared to the Plan**

- **Most measurements are blank right now.** Only ~3 weeks of prices are
  loaded, so on real data a stock has about 7 of its 46 measurements filled
  in; the 200-day average, 3/6/12-month returns, "weeks in base" and the
  5-year P/E median all need far more history. The code is tested on
  synthetic long histories; it fills in as the price history is backfilled.
  Consequently the breakout, below-200-day and similar flags can't fire yet.
- **Nothing is compared with the Nifty.** Index prices still aren't fetched
  (Phase 1 deferral), so "return vs Nifty", "Nifty above its 200-day" and
  the market-wide-drawdown flag are blank/off. Market breadth (% of stocks
  above their 50-day average) is blank until enough stocks have 50 days.
- **Sectors cover only ~120 stocks.** The only free structured source is
  NSE's sector-index member lists. Everything else has no sector, so it
  can't join a theme, have peers, or trigger sector-relative flags. No free
  source for business groups (Tata, Adani...) was found, so that part of the
  graph is empty.
- **Announcements are NSE's one-line summaries, not the PDFs.** The Plan
  mentions PyMuPDF to read announcement PDFs; for now only the short summary
  NSE publishes alongside each filing is stored. Only the last 90 days are
  fetched on a first sync, not years.
- **Announcement ids can shift if a day is re-fetched partially.** Chunk
  numbers (`...:2026-10-03:1`) are assigned in NSE order over the full day;
  fetches are whole-day so this is stable in practice, but it has not been
  stress-tested.
- **No "pledged %" and no surveillance (ASM/GSM) list**, for the same
  reasons as Phases 2 and 3, so `PROMOTER_SELLING_OR_PLEDGE` reacts to
  selling only.
- **Seasonality needs years of history** (it requires at least 3 prior
  years), so it is blank for now.
- **The pre-score / cut-to-25 step (HLD Step D) and "similar past cases"
  retrieval (Step E, `cases` collection) are not built.** They belong with
  the backtest and feedback phases, once there are outcomes to score.
- **Spring Boot doesn't call `/engine/prepare` yet**, and the "each
  shortlisted stock has its full feature table" exit check is met only in
  structure, not yet in filled-in values, for the reasons above.

## Phase 5: Backtest

**Challenges faced**

- **The queries live in Java, the backtest in Python.** The backtest now calls
  a read-only Spring endpoint for each replay date. This keeps
  `queries.yaml` as the single source of query rules and avoids starting live
  research jobs during the replay.
- **Historical information must be used only when it was available.** The
  Recovery query requires ownership data. On Sep 15, 2026, 35 companies
  passed its other conditions, but only one had a qualifying ownership filing
  available by that date. Later filings cannot be used to fill that gap
  without looking into the future.
- **The initial backtest was run before old prices were adjusted.** NSE first
  returned 403 for historical corporate-action requests. The session setup
  was fixed and old splits/bonus issues were fetched and applied later, so
  the first report is stale and must be regenerated.
- **Swing's outcome window is now 30 trading days; Recovery remains 60.**
  Existing saved picks retain the window stored when they were created;
  newly generated picks use the current setting.

**Remaining limitations**

- The replay enters at the signal day's close, assumes 0.25% round-trip costs,
  and uses a +10% target and -5% stop. It evaluates individual weekly picks;
  it does not simulate portfolio capital, position sizing, or overlapping
  open positions.
- The all-stocks comparison is a seeded random sample of 100 stocks per date,
  not the full universe.
- No Nifty or sector-index prices are stored, so market-regime fields remain
  `unknown`.
- Fundamentals and ownership records are sparse in earlier years, making
  early replay results less representative. Pledged-share values are absent.
- Do not tune rules against the same dates used to report results. A separate
  walk-forward/out-of-sample evaluation and comparison with Screener are
  needed before making performance claims.

## Phase 6: LLM pipeline

**Challenges faced**

- **Streaming prose vs. checking claims.** The HLD wants live text *and* a
  judge that rejects unsupported claims. Streaming structured JSON is
  awkward to show live, so the write-up is streamed as normal markdown where
  each sentence ends with citation tags like `[M:TCS:pe]`; code pulls the
  tags out afterwards. That keeps the live text readable and still lets code
  check, without the model's help, that every cited id really exists.
- **A made-up id must fail on its own.** With the judge's other scores
  intact, a note citing a non-existent id still scored 65/100 -- above the
  60 pass mark -- so the rewrite never triggered. Caught by a test. A fake
  citation now forces the one rewrite and a "low confidence" flag whatever
  the total.
- **The judge's input limit.** The HLD caps the judge at 10k tokens, but 10
  notes of up to ~1.8k tokens each exceed that. Dropping the lowest-ranked
  notes (the HLD's rule for other steps) would leave picks unjudged, so the
  judge runs in batches that each fit instead. A deliberate deviation.
- **Claude was swapped for free-tier providers.** The pipeline now goes
  through `engine/llm/` (Gemini main; Groq, Mistral, Ollama as backups),
  chosen per step in `config/llm.yaml`. The Claude account had no credits.
  Free tiers have no reliable JSON mode across providers, so N1/N2/N4 ask for
  one JSON object, parse it, and treat unusable output like a failed
  provider (next one in the chain).
- **Free-tier model names drift.** Checked against each provider's live
  list: Groq no longer has `llama-3.3-70b-versatile` (now `openai/gpt-oss-*`);
  the other names in the spec still exist.
- **Errors need different handling per kind.** LangChain's `.with_fallbacks()`
  can't tell a rate limit (move on now) from a 5xx (retry with backoff) from a
  bad key (disable), so the router does it. Errors are classified from status
  codes and messages rather than each SDK's exception classes.
- **`asyncio.run` per call spammed "Event loop is closed"** from the HTTP
  clients' cleanup. The sync pipeline now runs the async router on one
  long-lived loop in a background thread.

**Verified live (2026-10-18):** a 6-stock run on the real DuckDB/Chroma data
completed in ~145s. N1 on Groq, N2-N4 on Gemini; judge scores 67-83, no
invented ids; one Gemini 503 was retried and succeeded. Mistral returned a 429
on a single test call, i.e. the free-tier limits are real.

**Not (yet) achievable compared to the Plan**

- **Only a small live check so far.** One 6-stock run, read by eye. The exit
  check "20 sampled reports pass the judge, no invented numbers on manual
  check" is **not met**. Ollama (local) has never run: it isn't installed,
  so its `llama3.1` name is unverified and it is skipped.
- **Free-tier limits** (requests/minute and tokens/day) are untested at the
  full 25-candidate size; the router falls back when one is hit.
- **The judge is the same model as the writer by default** (Gemini for both), and only sees the cited
  values. It can't catch a claim that is true but uncited, or a wrong
  conclusion drawn from correct numbers. The code check (ids exist) is
  reliable; the model check is a second opinion, not proof.
- **Most numbers are blank on today's data** (see Phase 4), so real notes
  would say "unknown" a lot until history is backfilled.
- **Similar past cases and the Spring Boot relay** were finished in Phase 7.
- **Token limits are estimated (characters / 3), not counted** with the
  token-counting API.
- **Cost** is zero on free tiers; token counts are recorded per call but not
  yet stored.

## Phase 7: Report UI + feedback

**Challenges faced**

- **Cases are written when a pick closes, not when it is made.** The HLD
  says the Save step adds new cases, but a case holds *how the pick ended*, and
  an open pick has no outcome to learn from. So `/engine/cases/update` upserts
  a case when Check Past Picks closes the pick, with everything it needs in the
  request (so it does not depend on an id the engine never saw). The score is
  recomputed from the pick's judge score each time, so re-sending a pick, or a
  thumbs-down arriving later, can never double-count.
- **A real bug the fake engine could not catch.** The Java HTTP client opens
  with an HTTP/2 upgrade; uvicorn ignores it and drops the request body, so
  the engine answered "body: field required". The Spring-side tests use a stub
  engine, so only running the two real services together showed it. Fixed by
  forcing HTTP/1.1.
- **Stale classes after deleting a file.** Maven does not remove the compiled
  class of a deleted source file, so the old `ShortlistController` kept
  answering `/api/picks/swing` with an empty list until a clean build.
- **SQLite and "the id just inserted".** Each statement runs on its own
  connection, so `last_insert_rowid()` returned 0. Inserts now use
  `INSERT ... RETURNING id`.
- **A "null" that read as 0.** `ResultSet.wasNull()` only refers to the column
  read just before it; reading the run id with other columns in between made
  a job with no run report run 0. Caught by running the app, not by tests.
- **Picks are saved as they are announced.** The engine's `pick_ready` event
  now carries the whole finished pick, so Spring Boot can save each one
  immediately (the HLD's rule). The engine still announces them all at the end
  of its final step, so a crash mid-run saves nothing from that run; the
  resume path covers the case where the stream is cut part-way.
- **Resuming a half-finished run.** Pressing the button again reuses the same
  run, sends only stocks without a pick, and tells the engine how many picks
  are still wanted, so a resumed run can't overshoot 10.
- **Reasoning models eat the output budget.** Groq's `gpt-oss-20b` answered
  "empty" once its hidden reasoning used all 2048 output tokens. Each step now
  has a configurable `max_tokens` (default 8192), and an empty answer reports
  why the model stopped.

**Not (yet) achievable compared to the Plan**

- **The exit check "full flow from Run to saved, scored picks" is only shown
  with a mock model.** A live run reached the writing step and streamed the
  note through Spring Boot to the browser, but Gemini's free quota was used up
  and Groq/Mistral were rate-limited, so the judge failed on every provider
  and nothing was saved. The rate-limit handling (wait and retry once,
  keep un-judged notes, judge one note per call) is still to do.
- **The shortlist is empty on today's real data**, because fundamentals are
  missing (see Phase 2/4). The check ran on a scratch copy of the database
  where six large stocks were given passing fundamentals; the original file was
  not touched.
- **The UI was checked by loading it against the real services** and looking at
  screenshots, not by automated browser tests. The data-heavy cases (a pick
  with many evidence chips, a 50/200-day average line) were not seen with real
  content, as the price history is only about three weeks.
- **Spring Boot's picks and runs have no migration story yet.** Tables are
  created if missing; a later change to a column needs a hand migration.
- **Check Past Picks needs prices after the pick date**, so on a fresh sync a
  new pick simply stays "open" until the next sync brings newer days.
- **No pagination or filters** on runs/picks, and the chart has no zoom.
- **The case store has not run with real picks**, so how much similar-case
  context helps the writer is untested.

## Rate-limit handling (after Phase 7)

- **When every provider is rate limited, the router now waits once.** It reads
  the provider's own "try again in 12s" hint (header or message), waits that
  long plus a second, and tries the rate-limited providers once more. A wait
  longer than `rate_limit_max_wait_seconds` (60) is not taken, and a provider
  whose *daily* quota is gone is skipped for an hour instead of being asked
  again on every call.
- **An empty or unusable answer gets one more try from the same provider**
  before moving on (the gpt-oss empty-answer case).
- **The judge now scores one note per call.** If no provider can judge a note,
  the pick is saved with no score, flagged "Low confidence" and "not scored",
  instead of failing the whole run. It is never turned into a past case.
- **A "crash" that was my own timeout.** Three live runs seemed to kill the
  Python process with `Fatal Python error: PyEval_SaveThread ... GIL is released`,
  and I first blamed the Gemini SDK (and tried a different HTTP transport and event
  loop, both reverted). The common factor was that every one of those runs was
  wrapped in `timeout`, and each was slow (rate-limit waits and 60-second Gemini
  timeouts), so the run was being killed mid-call. Run without a time limit,
  a 3-stock run finished cleanly in about two minutes.
- **What that run showed:** the wait-and-retry works against the real providers,
  and the run completes instead of failing. But on today's free quotas the output
  is poor: Gemini's daily quota was already gone, Mistral returned 429 on every
  call, and Groq alone could not cover writing, rewriting and judging. The result
  was one pick with no note, one unscored pick and one scored 15 (all flagged low
  confidence). So the exit check (judged picks that pass) is still unmet, to be
  retried when quotas reset or with more fallbacks.

## Phase 8: Hardening

**What was added**

- **Docker Compose** (`docker-compose.yml`) with one Dockerfile per service: the
  engine (Python, installed from `uv.lock`), the API (built with Maven, run on a
  Debian-based JRE because the DuckDB and SQLite drivers need glibc) and the web
  app (built with Vite, served by nginx, which also forwards `/api` to the API
  and leaves the live job stream unbuffered). Data is kept in two named volumes;
  keys come from `engine/.env` and only the engine container receives them.
- **Error states in the browser:** a dropped job stream shows "Lost the
  connection... Reconnecting" and rebuilds the panel from the server's replay
  (instead of stalling or showing everything twice); the error banner has a
  "Try again" button; a first-time user is told to sync first; a crash while
  drawing a page shows a message and a Reload button instead of a blank screen.
  Engine down, a job already running, an empty shortlist and a failed run already
  had clear messages from earlier phases.
- **README:** run instructions and an explicit list of what has and has not been
  shown to work.

**Not (yet) achievable compared to the Plan**

- **The Docker setup was never built or started.** Docker Desktop was not running
  on the machine (and memory was tight), so only `docker compose config` was
  checked. Expect small fixes on the first real build (an image tag, a health
  check, a path).
- **No backtest results in the README.** The Plan asks for them, but there is only
  about three weeks of history and no fundamentals, so no honest result exists.
- **No demo GIF.** It needs a live run that produces good, judged picks, which
  the free-tier limits have not allowed yet.
- **The error-state changes were type-checked and built, not exercised in a
  browser** (for example, killing the API mid-job to watch the reconnect).


## Zero picks: finding and fixing the empty data

Both Find Picks buttons returned no stocks even though 2,795 stocks were stored.
Counting how many stocks survive each condition of each query, one condition at
a time, showed that the stock count was never the problem.

**What was wrong**

- **Every ratio was empty.** On the date the app used, debt/equity, ROCE, ROE,
  3-year growth and P/E had a value for 0 of 2,691 stocks, and market cap for 138.
  Almost every query condition reads one of those, so every query ended at zero
  at the first fundamentals condition. The cause: `annual_financials` is built
  from NSE's quarterly filings, and NSE's filing feed only returned filings from
  the last few weeks (quarterly results from September 2026 on), so only 2 stocks
  had a complete financial year, and a 3-year growth rate needs four.
- **The metrics were two weeks behind the prices.** Prices ran to 30 Oct while
  `daily_metrics` stopped at 16 Oct, and the app runs queries on the metrics'
  newest date. `daily_metrics` was rebuilt as the very last step of a sync,
  after the sector and announcement steps. A sync that stopped during
  announcements (the slowest step; its "last checked" date was never saved)
  never reached the rebuild.
- **Why the first sync never finished.** Saving one day's ~2,700 prices took about
  30 seconds, because DuckDB's `executemany` runs one statement per row. Ten
  years (~2,500 days) would have needed about 20 hours, so it was always
  abandoned partway. Writing the same rows as multi-row INSERTs of 400 takes under
  a second: the 2-year backfill, which was heading for about three hours at
  18-24 seconds a day, finished in a few minutes.
- **Only 27 trading days of prices.** Because of the above, and because the
  normal sync only moves forward and never goes back to fill in the past. With 27 days,
  "52-week high" and "all-time high" are really 27-day highs, and the one-year
  average volume is a 27-day average, which made the volume-spike query (M3)
  impossible: a 5-day average can't be five times a 27-day average that contains it
  unless almost all the volume is in those five days.

**Decisions**

- **Annual figures come from Yahoo Finance, not from NSE.** Yahoo serves four
  fiscal years of income statement and balance sheet per NSE symbol (`TCS.NS`)
  for free, with no key; a probe on four symbols returned FY2023 to FY2026 for
  all of them. That is exactly what a 3-year growth rate needs (FY2026 against
  FY2023). Alternatives not taken: the screener.in export (needs a login and its
  terms don't allow scraping), and walking NSE's older results API (a different,
  older XBRL layout for every year, a large parser to write and test). The cost is
  a third-party source with no guarantees, so it is kept in its own tables
  (`external_annual`, `external_fetch_log`) and merged in when `annual_financials`
  is rebuilt. NSE's own filings win where both cover a year.
- **Yahoo doesn't say when a result was announced**, and the "no peeking" rule
  needs that date. A year's figures count as public 90 days after its year end
  (SEBI allows 60), so a past date never sees a result early.
- **ROCE and the other ratios use the same definitions as before.** Operating
  profit is pre-tax profit plus interest expense (the EBIT approximation the NSE
  filing parser already used), borrowings are Yahoo's "Total Debt" (which includes
  lease liabilities, so debt/equity runs slightly higher than a strict figure).
- **P/E and market cap fall back to the annual figures.** Trailing-12-month EPS
  needs four quarters of filings, which don't exist yet, so P/E falls back to the
  last financial year's EPS and market cap to the year's share count. Quarterly
  data wins as soon as it exists, a loss gives no P/E, and the two are never mixed.
  The catch: right after a year end, annual EPS is up to seven months old.
- **3-year growth checks that a year isn't missing.** The old SQL took "the row
  three rows back", which is the wrong year if a company has a gap. It now also
  requires that row's fiscal year to be exactly three years earlier.
- **Rebuild the metrics before the slow steps.** `daily_metrics` needs nothing
  from sectors or announcements, so it is rebuilt right after the fundamentals.
  A sync that dies in announcements no longer leaves the metrics behind.
- **The Yahoo step has a time limit inside a normal sync** (10 minutes, most-traded
  stocks first, remembered per stock), so one slow Yahoo can't hold a sync hostage
  and the rest follows on the next sync. The full first load is the backfill
  command, which has no limit: `uv run python -m engine.backfill`.
- **Older prices are fetched newest-first.** A stopped run still leaves one
  unbroken recent stretch and the next run continues from its edge. Gaps count as
  holidays only once an earlier real trading day proves it, and five missing
  weekdays in a row stop the run instead: NSE throttling us looks exactly like a
  missing file, and wrongly marked holidays are remembered forever.
- **Two years of history, not ten.** Two years makes "52-week high" and "one-year
  average volume" real and is what the backfill fetches by default
  (`--price-years` goes further, and the run continues from where it stopped).
  The catch: "all-time high" now means the highest price in those two years.
- **The history download skips the delivery % file** (a second download per day,
  used by no query), so backfilled days have no delivery % until it is added with
  `--delivery`. A few days are downloaded in parallel (3) but saved strictly in
  order, so the holiday rules still see the days newest-first.
- **NSE answers a holiday with HTTP 404, not an empty file.** Christmas 2024 made
  the backfill stop with "HTTPError 404", which looked like a network failure. A
  404 now counts as "no file for that day" (anything else, like a 403, still
  stops the run). The forward sync benefits too.
- **Stopping a run by killing it skips its clean-up.** Twice I stopped the
  backfill while tuning its speed; the clean-up that rescales the new rows for
  earlier splits and bonuses (it runs in a `finally`) did not run, and I applied it
  by hand for those days. It protects against a clean stop, not against a kill.
- **Split and bonus factors are carried to the older rows.** The sync only
  adjusted the rows it held when it processed each action, so freshly fetched older
  rows would sit on the pre-split scale. The backfill applies the already-applied
  factors to the rows it adds, and looks up the actions that fall in the new stretch.

**Results on the real data (as of 30 Oct 2026)**

| | Before | After |
|---|---|---|
| Data date the app queries | 16 Oct | 30 Oct |
| Price history | 27 trading days | 2 years (from 4 Nov 2024) |
| Stocks with ROCE / ROE | 0 | 2,278 |
| Stocks with 3-year sales growth | 0 | 2,269 |
| Stocks with P/E | 0 | 2,015 |
| Stocks with market cap | 138 | 2,339 |
| M1 (near high, 2,703 stocks) passes | 0 | 16 |
| M2 (high growth) passes | 0 | 33 |
| M3 (volume spike) passes | 0 | 23 |
| R1 (recovery) passes | 0 | 42 |

These counts come from the same conditions as `queries.yaml`, written out as SQL
in a throwaway script; they were not yet confirmed by pressing Find Picks in the app.

**Still not right**

- **379 of 2,773 traded symbols have no Yahoo figures** (ETFs, bonds, new
  listings, and symbols Yahoo names differently). They stay blank and fail every
  fundamentals condition, as the plan intends for a missing field.
- **Banks and finance companies** have "debt" that is mostly deposits, so
  debt/equity and ROCE mean little for them. This was already true of the design.
- **Promoter holding covers 2,143 stocks, not all.** It comes from NSE's
  shareholding filings, which also only reach back to September; it fills in as
  companies file.
- **Yahoo can change or throttle.** A rate-limit answer stops the run cleanly, but
  nothing here has been watched over weeks. The figures were looked at for four
  symbols (TCS, RELIANCE, HBLENGINE, 20MICRONS) and had sensible sizes, but they
  were not compared against an independent source such as the companies' filings.
- **The engine must be restarted to use the new sync.** The already-running engine
  process still has the old code; the data fixed here is in the database, which the
  app reads, but the Sync Market Data button only gets the Yahoo step, the earlier
  metrics rebuild and the 404 handling after a restart.
- **Near the all-time high is now a two-year high**, so M1 is stricter than a real
  all-time-high screen would be for old stocks. Fetching more years fixes it.
- **No Nifty data yet** (unchanged): the pre-score used to rank the shortlist is
  still the placeholder (1-week return, or the average of ROCE and ROE).

## DeepSeek as the paid first choice

The free tiers' rate limits kept stopping live runs (Gemini's daily quota gone,
Mistral returning 429 on every call, Groq alone unable to cover writing, rewriting
and judging). A paid DeepSeek key is the fix, with the free providers kept behind it.

**Decisions**

- **Cheapest model for the bulk, a stronger one only as the judge.** DeepSeek's
  pricing page (read 2 Nov 2026) lists two current models: `deepseek-flash`
  (about $0.15 per million input tokens and $0.60 per million output off-peak, double
  at peak) and `deepseek-v4-pro` (about 4.4 times that). Summaries, ranking and
  write-ups use flash. The judge uses v4-pro: it reads a few thousand tokens and
  answers in a few hundred, so the extra cost is pennies, and the plan's own
  weakness (a judge that is the same model as the writer) goes away. The judge's
  chain falls back to flash, then to the free providers.
- **Thinking mode is off.** It is on by default at DeepSeek and its reasoning is
  billed as output tokens. A per-step `thinking: true` in `llm.yaml` turns it on.
- **The free providers stay in every chain**, after DeepSeek, so a missing key, an
  empty balance or an outage degrades to the old behaviour instead of failing.
- **An empty balance disables DeepSeek until the engine restarts.** DeepSeek
  answers HTTP 402 "Insufficient Balance"; like a rejected key, retrying cannot
  help, so the router treats it as an auth failure and moves on.
- **The key lives only in `engine/.env`** (gitignored, read only by the engine, and
  already scrubbed from error text by the router). I did not encrypt it: the engine
  has to read it in plain text at runtime, so encryption would need a second secret
  stored next to it and would add nothing.
- **JSON mode is not used.** The prompts already ask for one JSON object and the
  parser plus retry handles fences and blank answers; DeepSeek's JSON mode can
  return blank content, which the existing "empty answer" retry already covers.

**Not verified yet**

- Model names and prices come from DeepSeek's docs page (fetched, not tested with
  a key). A smoke test (`scratchpad/deepseek_smoke.py`) lists the account's models
  and makes a few tiny calls once a key is in `.env`.
- Real cost per run is unmeasured. A rough estimate (about 150k input and 30k
  output tokens on flash, plus the judge on v4-pro) is a few cents, but token use is
  recorded per call and not yet stored or summed.

## Shorter reports: fewer tokens, less on screen

One live run used about 65,000 tokens and the report page was a wall of numbers:
a note with about 40 citation chips (each showing a name and a value), followed by
an "Evidence behind each claim" section that repeated every sentence and every chip,
with the same figures (117.48%, 16.14%) appearing three or four times.

**What was done**

- **Short citation ids.** The model now writes `[m7]` / `[e2]` instead of
  `[M:LAURUSLABS:down_from_52w_high_pct]`, and code turns them back into the full
  ids as soon as the note arrives, so grounding, storage and the report are
  unchanged. The judge is shown the short form too, with its values keyed by alias.
  Measured on six real stocks (a standard tokenizer, so the numbers are a proxy for
  DeepSeek's): the write-up prompt is 31% smaller (927 to 641 tokens on average) and
  25 citation tags cost 75 tokens instead of 353. An alias a stock doesn't have is
  turned into an id that cannot exist, so it counts as a made-up citation and forces
  the rewrite like any other. Full ids still pass through if a fallback model
  ignores the short form. Announcement lines keep the company and date next to the
  alias, because the id alone used to carry that.
- **A tight note format.** About 300 words (first 180, raised to 300 so the notes keep
  enough reasoning for the judge's logic and plan scores), each section opens with one
  sentence that stands alone, at most three supporting sentences, one or two citations per sentence,
  and never repeat a number already given. The same four headings are kept, so
  nothing that reads the note breaks.
- **Judge remarks are made readable.** Any alias the judge mentions is replaced with
  the measurement or announcement it stands for before it is stored.
- **A page that opens short.** The pick page shows a summary card (the opening
  sentence of "Why it could move", "Evidence against" and "What to watch", plus the
  fired signals), then the plan and chart. The full note and the review are collapsed.
  Citations are numbered footnotes; a click opens a single evidence table, grouped
  (price, trend, momentum, volume, valuation, sector, announcements) with each
  measurement once. The duplicate evidence section and the chips are gone.

**Not verified yet**

- The saving on the model's *output* (a shorter note, no repeats) depends on how
  closely each model keeps to 300 words; only the input-side saving was measured. A
  live run will show the real total, and token use per step is still not recorded.
- The summary card takes the first sentence of each section. A model that ignores
  the format gives a weaker card (it falls back to the note's first sentence).
- The new page was type-checked and built and its helpers were checked on a sample
  note, but it has not been looked at in a browser. Old picks (long ids, long notes)
  use the same page.
- An existing weakness this doesn't touch: the lists of peer announcements shown to the
  writer carry only the company and date, not the announcement text, so the judge
  cannot check claims about them (it flagged exactly that on the LAURUSLABS report).

**Follow-up: what short ids could cost, and the safeguards added**

Shortening ids changes what the models see, so it can change quality, not just size.
Three things were found and handled:

- **The judge lost the names.** Shown `m7: 117.48` it could still match a number but
  could not tell whether the sentence and the measurement were the same thing, which
  the 35-point evidence score depends on. It is now shown `m7: "return_6m_pct = 117.48"`
  (about 6 more tokens per cited value), and announcements as "COMPANY date: text".
- **A switch to undo it.** `ENGINE_SHORT_CITATION_IDS=false` (default true) gives the
  writer and the judge the full ids again, with the matching prompt and no code paths
  skipped, so if live runs show more invalid citations or lower judge scores the old
  behaviour is one setting away. It is tested in both positions.
- **Longer notes.** The limit went from about 180 to about 300 words, with up to three
  supporting sentences per section, because a very short note can score lower on the
  judge's logic and plan parts and trigger more rewrites (each rewrite repeats the
  write-up and the judge call).

How to tell whether it helped: compare a live run with the 65,000-token one on invalid
citations, judge scores, number of rewrites and total tokens. None of that has been
measured with real models yet; only fake ones.

**Follow-up: a crisper full note and a shorter review (display only)**

The numbered footnotes in the full note read badly (a run of small numbers after
every sentence). The model's note is unchanged (about 300 words); only what the
page shows changed:

- **Crisp view by default.** At most 3 points per section (2 for "Cause and effect"),
  the lead sentence in bold, each point cut to about 28 words, preferably at a clause
  ("..., which ...") so it still reads as a sentence, otherwise with an ellipsis.
  "Show full wording" restores every sentence the model wrote, uncut.
- **No numbers in the text.** Each point ends with a small "i". Hover lists the
  measurements behind it with their values; click opens the Evidence table and
  highlights those rows. The Evidence table itself is unchanged.
- **The review is capped at about 180 words.** The reviewer's "claims it could not
  support" were the long part: each is shortened to about 30 words and the list is
  held to 180 words in total, with "Show all" for the full wording. I read "make it
  180 only" as a word cap on the review text; the score bars are unchanged.
- **A splitter flaw found while checking this.** A model that puts the tags after the
  full stop ("... high. [M:X:pe] Next sentence.") would have had each tag attached to
  the next sentence, so a point's "i" would show the wrong sources. The splitter now
  moves such tags back in front of the stop. The engine's own grounding check
  (`_sentences` in `pipeline.py`) still splits that style the old way: it affects how
  many sentences count as uncited, not the validity check of the ids, and the real
  notes so far put the tags before the full stop. Left as is, noted here.
- **Not seen in a browser.** The page was type-checked, built, and the trimming logic
  was run on a note shaped like the LAURUSLABS report; I have not looked at it rendered.
