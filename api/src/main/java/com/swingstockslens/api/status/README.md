# status

- **`StatusController.java`** — answers `GET /api/status`: what date is
  our data as of, and is a job currently running? (The "is a job running"
  part always says no for now — that needs the job-tracking database
  table this phase doesn't build yet.) This is what powers the "Data as
  of" indicator next to the Sync Market Data button.
