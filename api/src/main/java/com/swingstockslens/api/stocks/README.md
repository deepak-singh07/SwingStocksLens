# stocks

- **`ChartController.java`** — `GET /api/stocks/{symbol}/chart`: daily prices
  with 50- and 200-day averages for the pick page's chart. An average is left
  empty until there are enough days to compute it.
