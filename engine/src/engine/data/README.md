# data

Small reference files bundled with the code itself (not downloaded market
data — that lives outside the repo, see the root `.gitignore`).

- **`nse_holidays_seed.json`** — NSE's trading-holiday dates for 2025 and
  2026, fetched by hand on 2026-10-17 so the app has a correct holiday
  calendar even before it's ever been run (no network needed on first
  use). `holidays.py` copies this into its live cache file and keeps it
  up to date from there.
