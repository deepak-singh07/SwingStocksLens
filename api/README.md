# api

The Spring Boot (Java) service. It owns your stock-picking queries and
everything the browser will eventually see — the Python engine (`../engine`)
only fetches and computes data; this is where that data gets turned into a
shortlist of stocks.

## What's in this folder

- **`pom.xml`** — the list of Java libraries this service needs (Spring Boot,
  the query-language parser, the DuckDB driver) and how to build it.
- **`mvnw` / `mvnw.cmd`** — lets you build this project without installing
  Maven yourself; running either script downloads the right Maven version
  automatically the first time.
- **`.mvn/`** — small config files that make `mvnw` work. Generated
  automatically, not meant to be edited by hand.
- **`src/main/antlr4/`** — the grammar that turns your Screener-style query
  text into something the code can run. See its own README.
- **`src/main/java/`** — the actual service code. See its own README.
- **`src/main/resources/`** — settings and your saved queries. See its own README.
- **`src/test/java/`** — automated checks that the code works. See its own README.

## Running things

- Run the tests: `./mvnw test`
- Start the service: `./mvnw spring-boot:run` (needs `../engine/data/market.duckdb`
  to already exist — run a sync in the Python engine first)
