from __future__ import annotations

from pathlib import Path

import duckdb

# Phase 1 (price data) + Phase 2 (fundamentals) tables. Signals, picks etc.
# are added in later phases per the HLD's "Where data lives" section.
#
# quarterly_results and shareholding carry a few extra columns beyond the
# HLD's listed "main columns" (equity, borrowings, shares_outstanding) --
# the HLD itself only promises those lists aren't exhaustive. They're kept
# here, rather than in a separate table, because NSE's filings report them
# at the same time as the P&L figures, and daily_metrics needs them.
SCHEMA = """
CREATE TABLE IF NOT EXISTS stocks (
    symbol VARCHAR PRIMARY KEY,
    name VARCHAR,
    sector VARCHAR,
    industry VARCHAR,
    listing_date DATE,
    status VARCHAR NOT NULL DEFAULT 'active'
);

CREATE TABLE IF NOT EXISTS daily_prices (
    symbol VARCHAR NOT NULL,
    date DATE NOT NULL,
    open DOUBLE,
    high DOUBLE,
    low DOUBLE,
    close DOUBLE,
    volume BIGINT,
    delivery_pct DOUBLE,
    adj_factor DOUBLE NOT NULL DEFAULT 1.0,
    PRIMARY KEY (symbol, date)
);

CREATE TABLE IF NOT EXISTS index_prices (
    index_name VARCHAR NOT NULL,
    date DATE NOT NULL,
    close DOUBLE,
    PRIMARY KEY (index_name, date)
);

CREATE TABLE IF NOT EXISTS corporate_actions (
    symbol VARCHAR NOT NULL,
    ex_date DATE NOT NULL,
    type VARCHAR NOT NULL,
    ratio_or_amount DOUBLE,
    raw_subject VARCHAR,
    applied BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY (symbol, ex_date, type)
);

CREATE TABLE IF NOT EXISTS quarterly_results (
    symbol VARCHAR NOT NULL,
    quarter_end DATE NOT NULL,
    announced_date DATE NOT NULL,
    consolidated BOOLEAN NOT NULL,
    sales DOUBLE,
    operating_profit DOUBLE,
    net_profit DOUBLE,
    eps DOUBLE,
    equity DOUBLE,
    borrowings DOUBLE,
    shares_outstanding BIGINT,
    PRIMARY KEY (symbol, quarter_end)
);

CREATE TABLE IF NOT EXISTS annual_financials (
    symbol VARCHAR NOT NULL,
    fiscal_year INTEGER NOT NULL,  -- the calendar year the fiscal year ends in (e.g. 2026 for Apr'25-Mar'26)
    effective_date DATE NOT NULL,  -- the Q4 filing's announced_date; when this row becomes usable without peeking
    sales DOUBLE,
    operating_profit DOUBLE,
    net_profit DOUBLE,
    equity DOUBLE,
    borrowings DOUBLE,
    eps DOUBLE,  -- the year's basic EPS; the PE fallback while a stock has no 4 quarters of EPS
    shares_outstanding BIGINT,  -- the market-cap fallback while quarterly filings carry no share count
    PRIMARY KEY (symbol, fiscal_year)
);

-- Annual figures from Yahoo Finance (see external_fundamentals.py): NSE's
-- filing feed only goes back a few weeks, so the 3-year growth rates and
-- the ratios behind most queries come from here. Kept apart from
-- annual_financials, which is rebuilt from scratch on every sync.
CREATE TABLE IF NOT EXISTS external_annual (
    symbol VARCHAR NOT NULL,
    fiscal_year INTEGER NOT NULL,
    period_end DATE NOT NULL,
    sales DOUBLE,
    operating_profit DOUBLE,
    net_profit DOUBLE,
    equity DOUBLE,
    borrowings DOUBLE,
    eps DOUBLE,
    shares_outstanding BIGINT,
    PRIMARY KEY (symbol, fiscal_year)
);

-- One row per symbol asked of Yahoo, so a sync (or a stopped backfill)
-- picks up where it left off and 'no_data' symbols (ETFs, bonds) aren't
-- asked again every time.
CREATE TABLE IF NOT EXISTS external_fetch_log (
    symbol VARCHAR PRIMARY KEY,
    fetched_at TIMESTAMP NOT NULL,
    status VARCHAR NOT NULL,  -- 'ok' | 'no_data'
    years INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS shareholding (
    symbol VARCHAR NOT NULL,
    quarter_end DATE NOT NULL,
    filed_date DATE NOT NULL,
    promoter_pct DOUBLE,
    pledged_pct DOUBLE,  -- not fetched yet (no free source found) -- always NULL for now
    PRIMARY KEY (symbol, quarter_end)
);

CREATE TABLE IF NOT EXISTS daily_metrics (
    symbol VARCHAR NOT NULL,
    date DATE NOT NULL,
    close DOUBLE,
    high_all_time DOUBLE,
    down_from_52w_high_pct DOUBLE,
    market_cap_cr DOUBLE,
    debt_to_equity DOUBLE,
    roce_pct DOUBLE,
    roe_pct DOUBLE,
    sales_cagr_3y_pct DOUBLE,
    profit_cagr_3y_pct DOUBLE,
    pe DOUBLE,
    promoter_pct DOUBLE,
    vol_avg_1w DOUBLE,
    vol_avg_1y DOUBLE,
    return_1w_pct DOUBLE,
    PRIMARY KEY (symbol, date)
);

CREATE TABLE IF NOT EXISTS sync_state (
    id INTEGER PRIMARY KEY DEFAULT 1,
    last_fetched_date DATE,
    last_sync_time TIMESTAMP,
    last_fundamentals_check DATE
);
"""

# sync_state predates these columns; CREATE TABLE IF NOT EXISTS won't add
# them to an existing database file, so they're added separately.
_MIGRATIONS = [
    "ALTER TABLE sync_state ADD COLUMN IF NOT EXISTS last_announcements_check DATE",
    "ALTER TABLE annual_financials ADD COLUMN IF NOT EXISTS eps DOUBLE",
    "ALTER TABLE annual_financials ADD COLUMN IF NOT EXISTS shares_outstanding BIGINT",
]


def connect(path: Path, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(path), read_only=read_only)
    if not read_only:
        con.execute(SCHEMA)
        for statement in _MIGRATIONS:
            con.execute(statement)
        con.execute(
            "INSERT INTO sync_state (id, last_fetched_date, last_sync_time, last_fundamentals_check) "
            "VALUES (1, NULL, NULL, NULL) "
            "ON CONFLICT (id) DO NOTHING"
        )
    return con


def get_last_fetched_date(con: duckdb.DuckDBPyConnection):
    row = con.execute("SELECT last_fetched_date FROM sync_state WHERE id = 1").fetchone()
    return row[0] if row else None


def set_last_fetched_date(con: duckdb.DuckDBPyConnection, day) -> None:
    con.execute(
        "UPDATE sync_state SET last_fetched_date = ?, last_sync_time = now() WHERE id = 1",
        [day],
    )


def get_last_fundamentals_check(con: duckdb.DuckDBPyConnection):
    row = con.execute("SELECT last_fundamentals_check FROM sync_state WHERE id = 1").fetchone()
    return row[0] if row else None


def set_last_fundamentals_check(con: duckdb.DuckDBPyConnection, day) -> None:
    con.execute("UPDATE sync_state SET last_fundamentals_check = ? WHERE id = 1", [day])


def get_last_announcements_check(con: duckdb.DuckDBPyConnection):
    row = con.execute("SELECT last_announcements_check FROM sync_state WHERE id = 1").fetchone()
    return row[0] if row else None


def set_last_announcements_check(con: duckdb.DuckDBPyConnection, day) -> None:
    con.execute("UPDATE sync_state SET last_announcements_check = ? WHERE id = 1", [day])
