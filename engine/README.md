# engine

The Python service. It talks to NSE directly to download prices, corporate
actions (splits/bonuses) and company fundamentals, and stores everything in
one DuckDB file. Later phases add the AI research pipeline here too.

## What's in this folder

- **`pyproject.toml`** — the list of Python packages this service needs, and
  its settings for running tests.
- **`uv.lock`** — the exact versions of every package, so the project installs
  identically on any machine. Generated automatically by `uv sync` — don't
  edit by hand.
- **`src/engine/`** — the actual code. See `src/engine/README.md`.
- **`tests/`** — automated checks that the code works. See `tests/README.md`.

## Running things

- Install dependencies: `uv sync`
- Run the tests: `uv run pytest`
- Start the service: `uv run uvicorn engine.main:app --reload`
