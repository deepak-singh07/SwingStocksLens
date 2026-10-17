# engine (talking to the Python service)

Not to be confused with the `engine/` project itself — this folder is the
small bit of Spring Boot code that calls it over the network.

- **`EngineClient.java`** — makes the actual HTTP call to the Python
  engine's `/engine/sync` endpoint. This is the only code in the whole
  Java service allowed to talk to Python, per the HLD's "only the Python
  service has the Claude API key, Spring Boot never calls Claude
  directly" rule — Spring Boot asks Python to do work, never the other
  way around.
- **`SyncController.java`** — the web address (`/api/data/sync`) the Sync
  Market Data button calls. Right now it's a direct pass-through to
  Python; the "only one job runs at a time" locking described in the HLD
  comes in a later phase, once there's a jobs table to track that in.
