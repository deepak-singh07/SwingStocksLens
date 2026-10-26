# picks

The two research buttons and everything the browser reads about runs and picks.

- **`FindPicksService.java`** — Find Swing / Recovery Picks: run the queries,
  save the shortlist at once, hand it to the Python engine, and save each pick
  the moment the engine reports it. If the run fails part way, pressing the
  button again (before the next sync) continues the same run: stocks that
  already have a pick are not sent again, and the engine is told how many
  picks are still wanted.
- **`ValidateService.java`** — Check Past Picks: for each open pick, one at a
  time, walk the days after the pick through the price data and save the result
  immediately (win, loss, time-out, no data, or still open). Then it sends newly
  closed picks to the engine so its `cases` learn from them; if that fails the
  results stay saved and are sent next time.
- **`OutcomeLabeler.java`** — the exact win/loss/time-out rules from the HLD
  (same-day touch counts as a loss, a gap below the stop fills at the open).
  The Python backtest uses the same rules.
- **`PickStore.java`** — all reads and writes of runs, shortlists, picks and
  the claims behind each thesis.
- **`PicksController.java`** — the web addresses: `POST /api/picks/swing`,
  `/recovery`, `/validate` (each answers at once with a job id),
  `GET /api/runs`, `/api/runs/{id}`, `/api/picks?status=`, `/api/picks/{id}`,
  and `POST /api/picks/{id}/feedback` (thumbs up/down).
