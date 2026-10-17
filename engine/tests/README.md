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
  clear message if a recent day's file is missing, and doesn't lose
  already-fetched data if a later step (like corporate actions) fails.
