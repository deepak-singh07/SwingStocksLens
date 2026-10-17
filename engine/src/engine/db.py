from __future__ import annotations

from pathlib import Path

import duckdb

# Only the tables Phase 1 (price data) needs. Fundamentals, signals, picks
# etc. are added in later phases per the HLD's "Where data lives" section.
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

CREATE TABLE IF NOT EXISTS sync_state (
    id INTEGER PRIMARY KEY DEFAULT 1,
    last_fetched_date DATE,
    last_sync_time TIMESTAMP
);
"""


def connect(path: Path, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(path), read_only=read_only)
    if not read_only:
        con.execute(SCHEMA)
        con.execute(
            "INSERT INTO sync_state (id, last_fetched_date, last_sync_time) "
            "VALUES (1, NULL, NULL) "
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
