from __future__ import annotations

from datetime import date

import duckdb

from .financial_results import FinancialResult


def save_financial_results(con: duckdb.DuckDBPyConnection, results: list[FinancialResult]) -> None:
    if not results:
        return
    con.executemany(
        """
        INSERT INTO quarterly_results
            (symbol, quarter_end, announced_date, consolidated, sales, operating_profit,
             net_profit, eps, equity, borrowings, shares_outstanding)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (symbol, quarter_end) DO UPDATE SET
            announced_date = excluded.announced_date,
            consolidated = excluded.consolidated,
            sales = excluded.sales,
            operating_profit = excluded.operating_profit,
            net_profit = excluded.net_profit,
            eps = excluded.eps,
            equity = excluded.equity,
            borrowings = excluded.borrowings,
            shares_outstanding = excluded.shares_outstanding
        """,
        [
            [
                r.symbol, r.quarter_end, r.announced_date, r.consolidated, r.sales,
                r.operating_profit, r.net_profit, r.eps, r.equity, r.borrowings, r.shares_outstanding,
            ]
            for r in results
        ],
    )


def save_shareholding(con: duckdb.DuckDBPyConnection, records) -> None:
    if not records:
        return
    con.executemany(
        """
        INSERT INTO shareholding (symbol, quarter_end, filed_date, promoter_pct, pledged_pct)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT (symbol, quarter_end) DO UPDATE SET
            filed_date = excluded.filed_date,
            promoter_pct = excluded.promoter_pct,
            pledged_pct = excluded.pledged_pct
        """,
        [[r.symbol, r.quarter_end, r.filed_date, r.promoter_pct, r.pledged_pct] for r in records],
    )


def _fiscal_year(quarter_end: date) -> int:
    """India's fiscal year runs April-March; a 31-Mar quarter_end is that
    FY's last quarter, so it keeps that calendar year's number."""
    return quarter_end.year if quarter_end.month <= 3 else quarter_end.year + 1


def rebuild_annual_financials(con: duckdb.DuckDBPyConnection) -> int:
    """Rolls quarterly_results up into one row per symbol per fiscal year:
    sales/operating_profit/net_profit summed across all 4 quarters, equity
    and borrowings taken from the 31-March quarter (the only one with a
    full balance sheet, see financial_results.py). Only years where all 4
    quarters are present and the sum-worthy fields are non-null in every
    quarter are included -- a partial year never masquerades as a full one.
    """
    con.execute(
        """
        CREATE OR REPLACE TEMP TABLE _quarterly_with_fy AS
        SELECT *,
            CASE WHEN EXTRACT(month FROM quarter_end) <= 3
                 THEN CAST(EXTRACT(year FROM quarter_end) AS INTEGER)
                 ELSE CAST(EXTRACT(year FROM quarter_end) AS INTEGER) + 1
            END AS fiscal_year
        FROM quarterly_results
        """
    )
    con.execute("DELETE FROM annual_financials")
    con.execute(
        """
        INSERT INTO annual_financials
            (symbol, fiscal_year, effective_date, sales, operating_profit, net_profit, equity, borrowings)
        SELECT
            symbol,
            fiscal_year,
            MAX(CASE WHEN EXTRACT(month FROM quarter_end) = 3 THEN announced_date END) AS effective_date,
            CASE WHEN COUNT(sales) = 4 THEN SUM(sales) END AS sales,
            CASE WHEN COUNT(operating_profit) = 4 THEN SUM(operating_profit) END AS operating_profit,
            CASE WHEN COUNT(net_profit) = 4 THEN SUM(net_profit) END AS net_profit,
            MAX(CASE WHEN EXTRACT(month FROM quarter_end) = 3 THEN equity END) AS equity,
            MAX(CASE WHEN EXTRACT(month FROM quarter_end) = 3 THEN borrowings END) AS borrowings
        FROM _quarterly_with_fy
        GROUP BY symbol, fiscal_year
        HAVING COUNT(*) = 4
        """
    )
    return con.execute("SELECT count(*) FROM annual_financials").fetchone()[0]
