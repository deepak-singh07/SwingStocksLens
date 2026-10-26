# tests

Automated checks, one file per thing being tested. None of these call the
real NSE website — they use fake stand-ins so they run instantly and the
same way every time. (`main.py` fetches real data; the only way to check
that it's genuinely working is to try it, which isn't a thing a test suite
does — the Phase 1 write-up has the manual check that was run instead.)

- **`conftest.py`** — shared setup used by every test file: a throwaway
  DuckDB database that's created fresh for each test and thrown away after.
- **`test_db.py`** — checks the database tables get created correctly, and
  that "last fetched date" can be saved and read back.
- **`test_holidays.py`** — checks weekends and known holidays are correctly
  skipped, ordinary weekdays aren't, and a newly-discovered holiday is
  remembered for next time.
- **`test_bhavcopy.py`** — checks NSE's price files (both the old and new
  formats) are read correctly, non-stock entries (bonds, gold bonds) are
  filtered out, and a missing file is detected instead of being
  misread as real data.
- **`test_corporate_actions.py`** — checks that split/bonus/consolidation
  announcements are correctly turned into a price-adjustment number, and
  that applying the same adjustment twice doesn't double-adjust anything.
- **`test_sync.py`** — checks the full day-by-day sync process: it saves
  progress as it goes, resumes correctly next time, stops and reports a
  clear message if a recent day's file is missing, fetches fundamentals on
  their own schedule, rebuilds the daily metrics table afterwards, and
  doesn't lose already-fetched data if a later step (corporate actions or
  fundamentals) fails.
- **`test_xbrl.py`** — checks the generic filing-number reader pulls out
  the right value for the right reporting period, and doesn't choke on a
  field that isn't a number or isn't present at all.
- **`test_financial_results.py`** — checks quarterly results are read
  correctly, including the real-world messiness: different companies tag
  the same number differently, and most quarters simply don't include a
  balance sheet (see `src/engine/README.md`).
- **`test_shareholding.py`** — checks NSE's "no value" placeholder ("-")
  and missing fields are treated as unknown, not as zero.
- **`test_fundamentals_sync.py`** — checks saving results twice updates
  the existing row instead of duplicating it, and that rolling quarters up
  into a full year only happens when all 4 quarters are actually present
  and complete — a year is never silently understated or faked as whole.
- **`test_metrics.py`** — the most important one: checks that every
  computed number (P/E, ROE, promoter %, etc.) only ever reflects what was
  actually known on that date, switching to a new value exactly on the day
  it was announced/filed — never a day earlier. Also checks share counts
  and ratios correctly carry forward between the infrequent filings that
  update them.
- **`test_features.py`** — checks the per-stock measurements: blank (not
  guessed) when history is too short, correct returns and distance from
  highs, breakout volume that excludes today from its own average, and
  earnings/promoter figures that only use filings already announced.
- **`test_signals.py`** — checks each yes/no flag fires only when every
  input it needs is present and past its threshold.
- **`test_graph.py`** — checks sector themes, peer order-win spillover (and
  that a stock's own or stale news isn't counted as a peer's), and
  event-near-move-start.
- **`test_announcements.py`** — checks announcements are split into chunks
  with stable ids, re-ingesting the same day doesn't duplicate, and lookups
  by stock/date/meaning work (using a fake text-embedder so no model is
  downloaded).
- **`test_research_prep.py`** — checks the bundled research output end to
  end, sector saving, and that sync fetches sectors/announcements only when
  given the fetchers, resumes from the last check, and reports (doesn't
  die on) a failed announcement fetch.
- **`test_outcomes.py`** — checks the win/loss/time-out rules: target and
  stop hits, same-day touch counted as a loss, gap-down fills, time-out
  return, and open vs no-data when the window is cut short.
- **`test_backtest.py`** — checks one replay date per week with room for the
  full window, the ranking score, that picks / shortlist / universe are all
  labelled, that costs come off decided picks, and that the report only
  counts decided picks.
- **`test_pipeline.py`** — checks the research pipeline with a scripted
  fake in place of the model (no network, no cost): the budget-trimming rule,
  that made-up citations are caught and zero the evidence score, that
  entry/target/stop come from code, that a weak or badly-cited note is
  rewritten exactly once (with the reviewer's reasons) and then saved as
  "low confidence" if still weak, that a declined note isn't retried, and
  that fired signals are listed even if the note ignores them, that the
  judge is always its own call, and that each pick records which provider and
  model wrote it.
- **`test_cases.py`** — the case-score rules from the HLD table (including its
  own 80 -> 68 example), that sending the same pick twice doesn't double-count,
  that low-confidence picks are never added, and that similar-case lookup
  filters by mode and drops weak cases.
- **`test_llm.py`** — checks the model layer with scripted fake chat models:
  config validation, providers disabled without a key (no key value ever
  logged), rate limits moving on without retrying, 5xx errors retried with
  2s/4s backoff, a bad key disabling a provider for good, every provider
  failing, unusable JSON falling to the next provider, mid-stream failure
  clearing the partial text, mock and offline modes, and the health endpoint.

