# engine (talking to the Python service)

Not to be confused with the `engine/` project itself — this folder is the
small bit of Spring Boot code that calls it over the network.

- **`EngineClient.java`** — the only code in the Java service allowed to talk
  to Python (per the HLD, Spring Boot never calls an AI model directly). It can
  run a sync, check the engine is up, run the research and hand every live
  event to the caller as it arrives, and send closed picks so the engine's
  `cases` can learn from them. It speaks plain HTTP/1.1: the Java default
  (an HTTP/2 upgrade) makes the Python server drop the request body.
- **`SyncController.java`** — `POST /api/data/sync`, the Sync Market Data
  button. It answers at once with a job id; the sync runs in the background
  and the browser follows it on the job's stream. Pressing it while another
  job runs gets a 409.
