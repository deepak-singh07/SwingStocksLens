# resources

Settings and data files, not code.

- **`application.properties`** — where things live and basic settings:
  the path to the shared DuckDB file, the Python engine's address, and
  the shortlist size cap (100, per the HLD's defaults).
- **`queries.yaml`** — your actual stock-picking queries (M1, M2, M3 for
  Find Swing Picks; R1 for Find Recovery Picks), in plain Screener-style
  text. Change a rule by editing this file, not the code — each query's
  version number is kept alongside it, so old results stay explainable
  even after a query changes.
