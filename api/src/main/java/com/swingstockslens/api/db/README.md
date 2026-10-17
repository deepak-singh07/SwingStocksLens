# db

- **`DuckDbConnectionFactory.java`** — opens connections to `market.duckdb`,
  the shared database file the Python engine writes to and this service
  only ever reads from. Always opens it read-only, since only one program
  can write to a DuckDB file at a time (the Python engine, during a sync) —
  see the HLD's "DuckDB locking rule". Also answers "what's the newest
  date we have data for?", used to show "Data as of" in the app.
