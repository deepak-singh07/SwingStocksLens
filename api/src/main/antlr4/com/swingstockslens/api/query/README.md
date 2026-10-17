# query (grammar)

- **`Query.g4`** — the rulebook for understanding your Screener-style query
  text (e.g. `"Current price > 0.95 * High price all time"`). Describes
  what's allowed: field names, comparisons (`>`, `<`, `>=`, `<=`, `=`),
  `AND`/`OR`, brackets for grouping, and a right-hand side that can be a
  plain number, another field, or a field multiplied by a number.

  This file isn't Java — a build tool (ANTLR) reads it and generates the
  actual Java parsing code automatically when the project builds (into
  `target/generated-sources`, which is why you won't find that code
  checked into the repo).
