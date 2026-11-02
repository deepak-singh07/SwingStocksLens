from datetime import date, datetime, timedelta

import pandas as pd

from engine.external_fundamentals import (
    AnnualRecord,
    RateLimited,
    records_from_frames,
    sync_external_annual,
)
from engine.fundamentals_sync import rebuild_annual_financials, save_financial_results
from engine.financial_results import FinancialResult

NOW = datetime(2026, 11, 2, 12, 0)


def _frames():
    years = [pd.Timestamp("2026-03-31"), pd.Timestamp("2025-03-31"), pd.Timestamp("2024-03-31")]
    income = pd.DataFrame(
        {
            years[0]: {"Total Revenue": 300.0, "Pretax Income": 60.0, "Interest Expense": 5.0,
                       "Net Income Common Stockholders": 45.0, "Basic EPS": 4.5},
            years[1]: {"Total Revenue": 250.0, "Pretax Income": 50.0, "Interest Expense": 4.0,
                       "Net Income Common Stockholders": 38.0, "Basic EPS": 3.8},
            years[2]: {"Total Revenue": float("nan"), "Pretax Income": float("nan"), "Interest Expense": float("nan"),
                       "Net Income Common Stockholders": float("nan"), "Basic EPS": float("nan")},
        }
    )
    balance = pd.DataFrame(
        {
            years[0]: {"Stockholders Equity": 400.0, "Total Debt": 100.0, "Ordinary Shares Number": 10_000_000.0},
            years[1]: {"Stockholders Equity": 350.0, "Total Debt": 120.0, "Ordinary Shares Number": 10_000_000.0},
        }
    )
    return income, balance


def test_records_from_frames_maps_yahoo_rows_and_drops_empty_years():
    income, balance = _frames()

    records = records_from_frames("ABC", income, balance)

    assert [r.period_end for r in records] == [date(2025, 3, 31), date(2026, 3, 31)]  # FY2024 is all-NaN: dropped
    latest = records[-1]
    assert latest == AnnualRecord(
        symbol="ABC", period_end=date(2026, 3, 31), sales=300.0,
        operating_profit=65.0,  # pretax 60 + interest 5, the same EBIT approximation the NSE filings use
        net_profit=45.0, equity=400.0, borrowings=100.0, eps=4.5, shares_outstanding=10_000_000,
    )


def test_records_from_frames_with_nothing_returns_empty():
    assert records_from_frames("ETF", pd.DataFrame(), pd.DataFrame()) == []


class FakeFetcher:
    def __init__(self, data=None, rate_limit_on=None, fail_on=None):
        self.data = data or {}
        self.rate_limit_on = rate_limit_on
        self.fail_on = fail_on
        self.calls = []

    def fetch(self, symbol):
        self.calls.append(symbol)
        if symbol == self.rate_limit_on:
            raise RateLimited("slow down")
        if symbol == self.fail_on:
            raise ConnectionError("network")
        return self.data.get(symbol, [])


def _record(symbol, year, sales=100.0):
    return AnnualRecord(symbol, date(year, 3, 31), sales, 20.0, 10.0, 80.0, 30.0, 2.0, 5_000_000)


def _stocks(con, turnovers):
    """symbol -> turnover; one price row each, the volume carrying the turnover."""
    for symbol, turnover in turnovers.items():
        con.execute("INSERT INTO stocks (symbol) VALUES (?)", [symbol])
        con.execute(
            "INSERT INTO daily_prices (symbol, date, close, volume) VALUES (?, ?, 1.0, ?)",
            [symbol, date(2026, 11, 1), turnover],
        )


def test_most_traded_stocks_are_fetched_first_and_saved(con):
    _stocks(con, {"SMALL": 10, "BIG": 1000, "MID": 100})
    fetcher = FakeFetcher({"BIG": [_record("BIG", 2025), _record("BIG", 2026)], "MID": [_record("MID", 2026)]})

    summary = sync_external_annual(con, fetcher, workers=1, now=NOW)

    assert fetcher.calls == ["BIG", "MID", "SMALL"]
    assert (summary.fetched, summary.no_data, summary.remaining) == (2, 1, 0)
    assert con.execute("SELECT count(*) FROM external_annual WHERE symbol = 'BIG'").fetchone()[0] == 2
    log = dict(con.execute("SELECT symbol, status FROM external_fetch_log").fetchall())
    assert log == {"BIG": "ok", "MID": "ok", "SMALL": "no_data"}


def test_fresh_symbols_are_skipped_and_stale_ones_asked_again(con):
    _stocks(con, {"AAA": 100, "BBB": 50})
    fetcher = FakeFetcher({"AAA": [_record("AAA", 2026)], "BBB": [_record("BBB", 2026)]})
    sync_external_annual(con, fetcher, workers=1, now=NOW)

    again = FakeFetcher()
    sync_external_annual(con, again, workers=1, now=NOW + timedelta(days=10))
    assert again.calls == []  # both fetched 10 days ago

    later = FakeFetcher({"AAA": [_record("AAA", 2026, sales=999.0)], "BBB": [_record("BBB", 2026)]})
    sync_external_annual(con, later, workers=1, now=NOW + timedelta(days=101))
    assert sorted(later.calls) == ["AAA", "BBB"]
    assert con.execute("SELECT sales FROM external_annual WHERE symbol = 'AAA'").fetchone()[0] == 999.0


def test_symbols_without_data_are_retried_sooner_than_those_with(con):
    _stocks(con, {"ETF": 100})
    sync_external_annual(con, FakeFetcher(), workers=1, now=NOW)

    soon = FakeFetcher()
    sync_external_annual(con, soon, workers=1, now=NOW + timedelta(days=29))
    assert soon.calls == []
    later = FakeFetcher()
    sync_external_annual(con, later, workers=1, now=NOW + timedelta(days=31))
    assert later.calls == ["ETF"]


def test_rate_limit_stops_the_run_and_keeps_what_was_saved(con):
    _stocks(con, {"AAA": 300, "BBB": 200, "CCC": 100})
    fetcher = FakeFetcher({"AAA": [_record("AAA", 2026)]}, rate_limit_on="BBB")

    summary = sync_external_annual(con, fetcher, workers=1, chunk=1, now=NOW)

    assert summary.rate_limited
    assert fetcher.calls == ["AAA", "BBB"]  # CCC never asked
    assert summary.remaining == 2
    assert [r[0] for r in con.execute("SELECT symbol FROM external_fetch_log").fetchall()] == ["AAA"]


def test_a_failed_symbol_is_counted_and_asked_again_next_time(con):
    _stocks(con, {"AAA": 200, "BBB": 100})
    fetcher = FakeFetcher({"BBB": [_record("BBB", 2026)]}, fail_on="AAA")

    summary = sync_external_annual(con, fetcher, workers=1, now=NOW)

    assert (summary.errors, summary.fetched) == (1, 1)
    assert [r[0] for r in con.execute("SELECT symbol FROM external_fetch_log").fetchall()] == ["BBB"]


def test_time_limit_stops_between_batches(con):
    _stocks(con, {"AAA": 200, "BBB": 100})
    fetcher = FakeFetcher()

    summary = sync_external_annual(con, fetcher, max_seconds=0, workers=1, now=NOW)

    assert summary.stopped_for_time
    assert fetcher.calls == []
    assert summary.remaining == 2


def test_stocks_that_do_not_trade_are_not_asked_about(con):
    _stocks(con, {"LIVE": 100})
    con.execute("INSERT INTO stocks (symbol) VALUES ('GONE')")
    con.execute("INSERT INTO daily_prices (symbol, date, close, volume) VALUES ('GONE', '2026-01-02', 1.0, 5)")
    fetcher = FakeFetcher()

    sync_external_annual(con, fetcher, workers=1, now=NOW)

    assert fetcher.calls == ["LIVE"]


def test_rebuild_fills_years_the_filings_do_not_cover_and_prefers_the_filings(con):
    quarters = [
        FinancialResult("ABC", date(2025, 6, 30), date(2025, 8, 1), True, 100, 20, 10, 2, None, None, None),
        FinancialResult("ABC", date(2025, 9, 30), date(2025, 11, 1), True, 110, 22, 11, 2.2, 1000, 200, 7_000_000),
        FinancialResult("ABC", date(2025, 12, 31), date(2026, 2, 1), True, 120, 24, 12, 2.4, None, None, None),
        FinancialResult("ABC", date(2026, 3, 31), date(2026, 5, 1), True, 130, 26, 13, 2.6, 1200, 180, 7_500_000),
    ]
    save_financial_results(con, quarters)
    con.executemany(
        "INSERT INTO external_annual (symbol, fiscal_year, period_end, sales, operating_profit, net_profit, equity, "
        "borrowings, eps, shares_outstanding) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            ["ABC", 2025, date(2025, 3, 31), 400.0, 80.0, 40.0, 900.0, 150.0, 8.0, 7_000_000],
            ["ABC", 2026, date(2026, 3, 31), 9999.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1],  # the filings cover FY2026
        ],
    )

    rebuild_annual_financials(con)

    rows = con.execute(
        "SELECT fiscal_year, effective_date, sales, eps, shares_outstanding FROM annual_financials ORDER BY fiscal_year"
    ).fetchall()
    assert rows[0] == (2025, date(2025, 3, 31) + timedelta(days=90), 400.0, 8.0, 7_000_000)
    assert rows[1] == (2026, date(2026, 5, 1), 460.0, 2.0 + 2.2 + 2.4 + 2.6, 7_500_000)
