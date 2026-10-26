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
- **`Challenges Faced.md`** — what turned out harder than expected while
  building each phase, and what the Plan/HLD describe that isn't fully
  working yet, with the honest reason why.
- **`engine/`** — the Python service that downloads market data, computes each
  stock's measurements and signals, and (soon) runs the AI research. See `engine/README.md`.
- **`api/`** — the Spring Boot (Java) service that owns your stock-picking
  queries and will serve the browser. See `api/README.md`.
- **`web/`** — the browser app (React): the four buttons, live research view,
  run and pick pages with chart and evidence. See `web/README.md`.
- **`.gitignore`** — files Git should never track (downloaded data,
  virtual environments, caches, secrets).

Running everything locally needs three terminals: the engine
(`uv run uvicorn engine.main:app --port 8000` in `engine/`), the API
(`./mvnw spring-boot:run` in `api/`) and the browser app (`npm run dev` in
`web/`). AI provider keys go in `engine/.env` (see `engine/.env.example`).
