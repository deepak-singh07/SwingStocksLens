# status

- **`StatusController.java`** — answers `GET /api/status`: what date is
  our data as of, and which job (if any) is running right now. This powers
  the "Data as of" indicator and keeps the buttons disabled while a job runs —
  including after the browser page is reloaded.
