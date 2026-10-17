# query tests

- **`FieldCatalogTest.java`** — checks known field names resolve
  correctly, lookups ignore case/spacing, and a typo gets a sensible
  suggestion (or no suggestion at all, if nothing's close enough to guess).
- **`QueryEngineTest.java`** — the main one: checks real query text parses
  and runs correctly against sample data — `AND`/`OR` precedence,
  brackets, both orders of "number times field", percent signs, dates
  being respected correctly, and that bad input produces a clear error
  instead of a wrong answer.
- **`QueryCatalogTest.java`** — checks the real `queries.yaml` file loads
  and every query in it actually parses, and that a broken query fails
  loudly the moment the app starts rather than silently later.
