# store

- **`AppDatabaseConfig.java`** — creates the app's own SQLite file (`app.db`,
  by default `api/data/app.db`, override with `APP_DB_PATH`) and its tables
  (jobs, runs, shortlist, picks, pick_evidence) if they are missing. An
  existing file is never altered.
