# api (the app itself)

- **`ApiApplication.java`** — the entry point. Running this starts the
  whole Spring Boot service.

The actual work is organized into sub-folders by what they do:

- **`query/`** — understanding and running your Screener-style queries.
- **`shortlist/`** — combining several queries' results into one shortlist.
- **`db/`** — connecting to the shared DuckDB file the Python engine writes.
- **`status/`** — answering "what date is our data as of?".
- **`engine/`** — talking to the Python engine service over HTTP.

Each has its own README.
