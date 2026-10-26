# jobs

One button press = one job. Only one runs at a time.

- **`JobService.java`** — starts a job in the background, records it in
  SQLite, and keeps its events in memory so a browser that connects late (or
  after a refresh) is replayed everything from the start. A second press while
  one is running is refused with "Find Swing Picks is running, try again when
  it finishes." On startup, any job still marked "running" is marked failed
  ("Last job was interrupted. Run it again.") — nothing can really be running
  after a restart; whatever it saved stays saved.
- **`JobBusyException.java`** — what that refusal is.
- **`JobsController.java`** — `GET /api/jobs/{id}` and the live stream
  `GET /api/jobs/{id}/stream` (progress, shortlist_ready, step_start, text,
  pick_ready, judge_score, error, done). It also turns problems into plain
  `{"message": ...}` answers (409 busy / not ready, 400 bad request).
