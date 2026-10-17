# engine (the code)

Each file does one job in the "Sync Market Data" flow described in the HLD.

- **`__init__.py`** — marks this folder as a Python package. Empty on purpose.
- **`config.py`** — where to find things: the data folder, the DuckDB file,
  the holiday cache file. One place to change if any of that moves.
- **`db.py`** — creates the DuckDB tables (stocks, daily prices, index
  prices, corporate actions, sync bookkeeping) and connects to the database.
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
- **`sync.py`** — the conductor: figures out which days of data are missing
  since the last sync, downloads them one at a time (saving as it goes, so
  a failure partway through doesn't lose anything already fetched), and
  applies any new corporate actions.
- **`main.py`** — the web server. Exposes `/engine/health` (is it running?)
  and `/engine/sync` (go fetch the latest data).
- **`data/`** — small reference files bundled with the code. See
  `data/README.md`.
