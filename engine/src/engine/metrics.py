from __future__ import annotations

import duckdb

# Rebuilds the whole daily_metrics table from scratch every time, rather
# than only the new dates the HLD describes. Simpler and correct; costs
# more time as the price history grows. A later optimization, same as
# index_prices being deferred in Phase 1 -- not done here.
#
# Every fundamentals figure is joined with an ASOF JOIN on the date the
# filing was *announced* (never the quarter/year it covers), so a query
# run for a past date only ever sees what was actually public then --
# the HLD's "no peeking" rule.

_REBUILD_SQL = """
CREATE OR REPLACE TEMP TABLE _price_metrics AS
SELECT
    symbol,
    date,
    close,
    MAX(high) OVER (
        PARTITION BY symbol ORDER BY date ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
    ) AS high_all_time,
    MAX(high) OVER (
        PARTITION BY symbol ORDER BY date ROWS BETWEEN 249 PRECEDING AND CURRENT ROW
    ) AS high_52w,
    AVG(volume) OVER (
        PARTITION BY symbol ORDER BY date ROWS BETWEEN 4 PRECEDING AND CURRENT ROW
    ) AS vol_avg_1w,
    AVG(volume) OVER (
        PARTITION BY symbol ORDER BY date ROWS BETWEEN 249 PRECEDING AND CURRENT ROW
    ) AS vol_avg_1y,
    LAG(close, 5) OVER (PARTITION BY symbol ORDER BY date) AS close_1w_ago
FROM daily_prices;

CREATE OR REPLACE TEMP TABLE _quarterly_filled AS
SELECT
    symbol,
    announced_date,
    CASE WHEN COUNT(eps) OVER (
            PARTITION BY symbol ORDER BY quarter_end ROWS BETWEEN 3 PRECEDING AND CURRENT ROW
         ) = 4
         THEN SUM(eps) OVER (
            PARTITION BY symbol ORDER BY quarter_end ROWS BETWEEN 3 PRECEDING AND CURRENT ROW
         )
    END AS eps_ttm,
    LAST_VALUE(shares_outstanding IGNORE NULLS) OVER (
        PARTITION BY symbol ORDER BY quarter_end
    ) AS shares_outstanding
FROM quarterly_results
ORDER BY symbol, announced_date;

CREATE OR REPLACE TEMP TABLE _annual_with_ratios AS
SELECT
    symbol,
    effective_date,
    CASE WHEN equity > 0 THEN (operating_profit / (equity + COALESCE(borrowings, 0))) * 100 END AS roce_pct,
    CASE WHEN equity > 0 THEN (net_profit / equity) * 100 END AS roe_pct,
    CASE WHEN equity > 0 THEN borrowings / equity END AS debt_to_equity,
    -- LAG(.., 3) is the row three rows back; it is only "three years ago" if
    -- no year is missing in between, hence the fiscal_year check.
    CASE
        WHEN sales > 0 AND LAG(fiscal_year, 3) OVER w = fiscal_year - 3 AND LAG(sales, 3) OVER w > 0
        THEN (POW(sales / LAG(sales, 3) OVER w, 1.0 / 3) - 1) * 100
    END AS sales_cagr_3y_pct,
    CASE
        WHEN net_profit > 0 AND LAG(fiscal_year, 3) OVER w = fiscal_year - 3 AND LAG(net_profit, 3) OVER w > 0
        THEN (POW(net_profit / LAG(net_profit, 3) OVER w, 1.0 / 3) - 1) * 100
    END AS profit_cagr_3y_pct,
    eps,
    shares_outstanding
FROM annual_financials
WINDOW w AS (PARTITION BY symbol ORDER BY fiscal_year)
ORDER BY symbol, effective_date;

DELETE FROM daily_metrics;

INSERT INTO daily_metrics (
    symbol, date, close, high_all_time, down_from_52w_high_pct, market_cap_cr,
    debt_to_equity, roce_pct, roe_pct, sales_cagr_3y_pct, profit_cagr_3y_pct,
    pe, promoter_pct, vol_avg_1w, vol_avg_1y, return_1w_pct
)
SELECT
    p.symbol,
    p.date,
    p.close,
    p.high_all_time,
    CASE WHEN p.high_52w > 0 THEN (p.high_52w - p.close) / p.high_52w * 100 END,
    CASE WHEN COALESCE(q.shares_outstanding, a.shares_outstanding) IS NOT NULL
         THEN p.close * COALESCE(q.shares_outstanding, a.shares_outstanding) / 1e7 END,
    a.debt_to_equity,
    a.roce_pct,
    a.roe_pct,
    a.sales_cagr_3y_pct,
    a.profit_cagr_3y_pct,
    -- Trailing-12-month EPS when four quarters are known; until then the
    -- last financial year's EPS, never a mix. A loss gives no PE either way.
    CASE
        WHEN q.eps_ttm IS NOT NULL THEN CASE WHEN q.eps_ttm > 0 THEN p.close / q.eps_ttm END
        WHEN a.eps > 0 THEN p.close / a.eps
    END,
    s.promoter_pct,
    p.vol_avg_1w,
    p.vol_avg_1y,
    CASE WHEN p.close_1w_ago > 0 THEN (p.close / p.close_1w_ago - 1) * 100 END
FROM _price_metrics p
ASOF LEFT JOIN _quarterly_filled q ON p.symbol = q.symbol AND p.date >= q.announced_date
ASOF LEFT JOIN _annual_with_ratios a ON p.symbol = a.symbol AND p.date >= a.effective_date
ASOF LEFT JOIN shareholding s ON p.symbol = s.symbol AND p.date >= s.filed_date;
"""


def rebuild_daily_metrics(con: duckdb.DuckDBPyConnection) -> int:
    con.execute(_REBUILD_SQL)
    return con.execute("SELECT count(*) FROM daily_metrics").fetchone()[0]
