from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Protocol

import duckdb

from .fundamentals_sync import _fiscal_year

# NSE's filing feed (financial_results.py) only reaches back a few weeks, so
# it can't give the 3-year growth rates or a full year of ratios that most of
# queries.yaml needs. Yahoo Finance serves the last four fiscal years of
# income statement and balance sheet for NSE symbols ("TCS.NS"), free and
# without a key. Those annual figures are stored here and merged into
# annual_financials by rebuild_annual_financials (NSE's own figures win
# where both exist).

NO_DATA_RETRY_DAYS = 30
REFRESH_DAYS = 100  # a new fiscal year appears about once a year; 100 days keeps it fresh without hammering Yahoo


class RateLimited(Exception):
    """Yahoo is refusing requests for now. Stop and try again later."""


@dataclass(frozen=True)
class AnnualRecord:
    symbol: str
    period_end: date
    sales: float | None
    operating_profit: float | None  # profit before tax + interest, the same EBIT approximation as financial_results.py
    net_profit: float | None
    equity: float | None
    borrowings: float | None
    eps: float | None
    shares_outstanding: int | None


class AnnualFundamentalsFetcher(Protocol):
    def fetch(self, symbol: str) -> list[AnnualRecord]: ...


def _pick(frame, *names):
    """The first of `names` that is a row of `frame` (Yahoo's statements have
    one row per line item, one column per fiscal year end)."""
    if frame is None:
        return None
    for name in names:
        if name in frame.index:
            return frame.loc[name]
    return None


def _num(series, column) -> float | None:
    if series is None:
        return None
    try:
        value = series.get(column)
    except (KeyError, TypeError):
        return None
    if value is None or value != value:  # NaN
        return None
    return float(value)


def records_from_frames(symbol: str, income, balance) -> list[AnnualRecord]:
    """Turns Yahoo's income-statement and balance-sheet tables into one record
    per fiscal year end. A year Yahoo has nothing in at all for is dropped."""
    sales = _pick(income, "Total Revenue", "Operating Revenue")
    pretax = _pick(income, "Pretax Income")
    interest = _pick(income, "Interest Expense")
    ebit = _pick(income, "EBIT")
    net = _pick(income, "Net Income Common Stockholders", "Net Income")
    eps = _pick(income, "Basic EPS")
    equity = _pick(balance, "Stockholders Equity", "Common Stock Equity")
    debt = _pick(balance, "Total Debt")
    shares = _pick(balance, "Ordinary Shares Number", "Share Issued")

    columns = set()
    for frame in (income, balance):
        if frame is not None:
            columns.update(frame.columns)

    records = []
    for column in sorted(columns):
        pre = _num(pretax, column)
        operating_profit = pre + (_num(interest, column) or 0.0) if pre is not None else _num(ebit, column)
        share_count = _num(shares, column)
        record = AnnualRecord(
            symbol=symbol,
            period_end=column.date() if hasattr(column, "date") else column,
            sales=_num(sales, column),
            operating_profit=operating_profit,
            net_profit=_num(net, column),
            equity=_num(equity, column),
            borrowings=_num(debt, column),
            eps=_num(eps, column),
            shares_outstanding=round(share_count) if share_count is not None else None,
        )
        if any(v is not None for v in (record.sales, record.net_profit, record.equity)):
            records.append(record)
    return records


class YahooAnnualFetcher:
    def fetch(self, symbol: str) -> list[AnnualRecord]:
        import yfinance as yf
        from yfinance.exceptions import YFRateLimitError

        try:
            ticker = yf.Ticker(f"{symbol}.NS")
            income, balance = ticker.income_stmt, ticker.balance_sheet
        except YFRateLimitError as e:
            raise RateLimited(str(e)) from e
        return records_from_frames(symbol, income, balance)


@dataclass
class ExternalSummary:
    fetched: int = 0  # symbols that came back with at least one year
    no_data: int = 0  # symbols Yahoo has no statements for (ETFs, bonds, new listings)
    errors: int = 0  # network / parsing failures, retried on the next run
    remaining: int = 0  # symbols still waiting for their turn
    rate_limited: bool = False
    stopped_for_time: bool = False

    def as_message(self) -> str:
        parts = [f"{self.fetched} stocks' annual figures fetched"]
        if self.no_data:
            parts.append(f"{self.no_data} without any")
        if self.errors:
            parts.append(f"{self.errors} failed")
        if self.rate_limited:
            parts.append("stopped: Yahoo asked us to slow down")
        elif self.remaining:
            parts.append(f"{self.remaining} still to fetch on the next sync")
        return ", ".join(parts)


# Most-traded stocks first, so a time-limited run covers the ones that can
# actually become picks before the thinly traded tail.
_PENDING_SQL = """
SELECT s.symbol
FROM stocks s
JOIN (
    SELECT symbol, sum(volume * close) AS turnover
    FROM daily_prices
    WHERE date > (SELECT max(date) FROM daily_prices) - INTERVAL 30 DAY
    GROUP BY symbol
) t ON t.symbol = s.symbol
LEFT JOIN external_fetch_log l ON l.symbol = s.symbol
WHERE s.status = 'active'
  AND (l.symbol IS NULL
       OR (l.status = 'ok' AND l.fetched_at < ?)
       OR (l.status <> 'ok' AND l.fetched_at < ?))
ORDER BY t.turnover DESC
"""


def _save(con: duckdb.DuckDBPyConnection, symbol: str, records: list[AnnualRecord], now: datetime) -> None:
    by_year: dict[int, AnnualRecord] = {}
    for record in sorted(records, key=lambda r: r.period_end):
        by_year[_fiscal_year(record.period_end)] = record  # a changed year end: the later date wins

    con.execute("DELETE FROM external_annual WHERE symbol = ?", [symbol])
    if by_year:
        con.executemany(
            """
            INSERT INTO external_annual
                (symbol, fiscal_year, period_end, sales, operating_profit, net_profit, equity, borrowings,
                 eps, shares_outstanding)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                [symbol, year, r.period_end, r.sales, r.operating_profit, r.net_profit, r.equity, r.borrowings,
                 r.eps, r.shares_outstanding]
                for year, r in by_year.items()
            ],
        )
    con.execute(
        """
        INSERT INTO external_fetch_log (symbol, fetched_at, status, years) VALUES (?, ?, ?, ?)
        ON CONFLICT (symbol) DO UPDATE SET
            fetched_at = excluded.fetched_at, status = excluded.status, years = excluded.years
        """,
        [symbol, now, "ok" if by_year else "no_data", len(by_year)],
    )


def sync_external_annual(
    con: duckdb.DuckDBPyConnection,
    fetcher: AnnualFundamentalsFetcher,
    *,
    max_seconds: float | None = None,
    refresh_days: int = REFRESH_DAYS,
    no_data_retry_days: int = NO_DATA_RETRY_DAYS,
    workers: int = 3,
    chunk: int = 30,
    now: datetime | None = None,
    on_progress=None,
) -> ExternalSummary:
    """Asks Yahoo for the annual figures of every stock that has none yet (or
    whose figures are older than `refresh_days`), most-traded first, until
    done or `max_seconds` is up. Everything fetched so far stays saved, so a
    stopped run is simply continued by the next one."""
    now = now or datetime.now()
    symbols = [
        row[0]
        for row in con.execute(
            _PENDING_SQL, [now - timedelta(days=refresh_days), now - timedelta(days=no_data_retry_days)]
        ).fetchall()
    ]
    summary = ExternalSummary(remaining=len(symbols))
    deadline = time.monotonic() + max_seconds if max_seconds is not None else None

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for start in range(0, len(symbols), chunk):
            if deadline is not None and time.monotonic() >= deadline:
                summary.stopped_for_time = True
                break
            batch = symbols[start:start + chunk]
            futures = [(symbol, pool.submit(fetcher.fetch, symbol)) for symbol in batch]
            for symbol, future in futures:
                try:
                    records = future.result()
                except RateLimited:
                    summary.rate_limited = True
                    continue
                except Exception:  # noqa: BLE001 - one bad symbol must not stop the run
                    summary.errors += 1
                    continue
                _save(con, symbol, records, now)
                summary.remaining -= 1
                if records:
                    summary.fetched += 1
                else:
                    summary.no_data += 1
            if on_progress:
                on_progress(len(symbols) - summary.remaining, len(symbols))
            if summary.rate_limited:
                break
    return summary
