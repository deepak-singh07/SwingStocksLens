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
