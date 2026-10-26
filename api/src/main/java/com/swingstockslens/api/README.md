# api (the app itself)

- **`ApiApplication.java`** — the entry point. Running this starts the
  whole Spring Boot service.

The actual work is organized into sub-folders by what they do:

- **`query/`** — understanding and running your Screener-style queries.
- **`shortlist/`** — combining several queries' results into one shortlist.
- **`picks/`** — the Find Picks and Check Past Picks buttons, and saving/reading
  runs and picks.
- **`jobs/`** — running one button press at a time in the background and
  streaming its progress to the browser.
- **`store/`** — the app's own SQLite database (`app.db`).
- **`stocks/`** — price data for the stock chart.
- **`db/`** — connecting to the shared DuckDB file the Python engine writes.
- **`status/`** — answering "what date is our data as of?".
- **`engine/`** — talking to the Python engine service over HTTP.

Each has its own README.
