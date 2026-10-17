# query (the code)

Turns your Screener-style query text into SQL, runs it, and keeps the
master list of queries. See the HLD's "The query language" section.

- **`FieldCatalog.java`** — the only list of field names your queries are
  allowed to use (e.g. "Current price", "Return on equity") and which
  database column each one reads from. If you typo a field name, this is
  what notices and suggests the closest real one.
- **`QuerySyntaxException.java`** — thrown when query text is simply
  broken (missing a comparison, unbalanced brackets, etc).
- **`UnknownFieldException.java`** — thrown when a field name isn't in
  FieldCatalog, with a "did you mean...?" suggestion when one's close enough.
- **`SqlFragment.java`** — a small helper: a piece of SQL text plus the
  values it needs, kept together so they can be safely combined.
- **`QuerySqlBuilder.java`** — walks through a parsed query and builds the
  actual SQL `WHERE` clause from it.
- **`QueryEngine.java`** — ties it all together: takes query text, parses
  it (catching bad grammar or unknown fields with a clear error), and runs
  it against the database for one date, returning the matching stocks.
- **`QueryDefinition.java`** — one saved query: which mode it belongs to
  (swing or recovery), its name (like "M1"), its version, and its text.
- **`QueryCatalog.java`** — loads all the queries from `queries.yaml` when
  the app starts, and double-checks every single one actually parses
  correctly right away — so a typo in that file is caught immediately,
  not the first time someone presses a button.
