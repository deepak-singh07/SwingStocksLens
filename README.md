# SwingStocksLens

A personal stock research tool for the Indian market. It scans NSE stocks against
a set of rules (momentum breakouts, beaten-down-but-strong companies), then uses
an LLM to research and explain the best candidates — always backed by real
numbers, never an invented claim.

## What's in this folder

- **`Swing Setup Scanner — Project Plan.md`** — what the app does, the four
  buttons, the stock-picking rules, and the week-by-week build plan.
- **`Query-Driven Stock Research Agent — HLD.md`** — how the pieces work
  together: the three services, the database tables, the APIs, and the exact
  rules for scoring and checking picks.
- **`engine/`** — the Python service that downloads market data and (soon)
  runs the AI research. See `engine/README.md`.
- **`.gitignore`** — files Git should never track (downloaded data,
  virtual environments, caches, secrets).

The Spring Boot (Java) and React (frontend) services described in the two
plan documents haven't been started yet — `engine/` is the only code so far.
