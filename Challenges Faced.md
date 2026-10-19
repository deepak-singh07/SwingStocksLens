# Challenges Faced

Oct 18, 2026 · @anjali · Companion to the Project Plan and HLD

## How to read this doc

For each phase actually built so far, this lists what turned out harder than
expected, what got fixed along the way, and — separately — what the Plan or
HLD describes that isn't fully there yet, with the honest reason why. Nothing
here is guessed or faked: every gap below is either a real limitation of a
free data source, or a deliberate "do this properly later" decision, called
out at the time it was made.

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

- **The queries live in Java, the backtest in Python.** Re-implementing the
  query language in Python would create a second copy that could drift from
  `queries.yaml`. Instead the backtest asks the running Spring Boot service
  for each past week's shortlist (its existing `asOf` option), so there is
  one source of truth for what a query means.
- **Not tuning on the test years.** The ranking weights are fixed constants
  chosen before seeing any results, and the report breaks results down by
  year so a one-year fluke is visible. A proper tune-then-test rolling split
  only makes sense once there are tunable parameters and years of data.

**Not (yet) achievable compared to the Plan**

- **No real backtest result exists yet.** The machine holds ~3 weeks of
  prices; the Plan's 5-year replay needs the 10-year first sync (an hour or
  more, plus disk space the laptop is short of) and the fundamentals
  backfill. The code is tested on made-up price histories only. The "metrics
  table for both modes" exit criterion is therefore **not met** -- there is
  nothing honest to write up yet.
- **Without years of fundamentals, the queries will return almost nothing
  in the early replay weeks**, so early dates will contribute few or no
  picks. This is expected, not a bug (see Phase 3).
- **"Does it work in bull vs bear markets" can't be answered yet:** it needs
  Nifty prices, still not fetched. Rows are labelled "unknown" until then.
- **Similar past cases aren't part of the ranking** (none exist yet), so the
  backtest tests features + signals + multi-query hits only.
- **Optimistic simplifications, stated in the report:** entry is the close
  on the day the signal is seen (the HLD's rule, but not tradable in
  practice); costs are an assumed 0.25% round trip; stops fill at the stop
  price unless the day opens below it.
- **The "all stocks" baseline is a seeded random sample of 100 per date**,
  not every stock, to keep the run time sensible.
- **Judge score vs outcome** needs the LLM pipeline (Phase 6).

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
- **Similar past cases and the `cases` collection are not used or filled
  yet.** There are no past picks to retrieve, and adding a pick to `cases`
  needs the pick id that Spring Boot assigns when it saves (Phase 7).
- **Spring Boot doesn't call or relay `/engine/research` yet** (the SSE
  relay is Phase 6's other half in the Plan), and nothing saves picks.
- **Token limits are estimated (characters / 3), not counted** with the
  token-counting API.
- **Cost** is zero on free tiers; token counts are recorded per call but not
  yet stored.

