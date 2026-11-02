from datetime import date, timedelta

from engine.financial_results import FinancialResult
from engine.fundamentals_sync import save_financial_results
from engine.metrics import rebuild_daily_metrics
from engine.shareholding import ShareholdingRecord
from engine.fundamentals_sync import save_shareholding

SYMBOL = "TEST"


def _insert_prices(con, start: date, closes: list[float]):
    con.execute("INSERT INTO stocks (symbol) VALUES (?) ON CONFLICT DO NOTHING", [SYMBOL])
    rows = [
        [SYMBOL, start + timedelta(days=i), c, c, c, c, 1000]
        for i, c in enumerate(closes)
    ]
    con.executemany(
        "INSERT INTO daily_prices (symbol, date, open, high, low, close, volume) VALUES (?, ?, ?, ?, ?, ?, ?)",
        rows,
    )


def _quarter(quarter_end, announced, eps, equity=None, borrowings=None, shares=None):
    return FinancialResult(SYMBOL, quarter_end, announced, True, None, None, None, eps, equity, borrowings, shares)


def _metrics_row(con, day):
    return con.execute(
        "SELECT close, high_all_time, down_from_52w_high_pct, return_1w_pct, vol_avg_1w, "
        "pe, market_cap_cr, promoter_pct, roce_pct, roe_pct, debt_to_equity "
        "FROM daily_metrics WHERE symbol = ? AND date = ?",
        [SYMBOL, day],
    ).fetchone()


def test_price_derived_fields(con):
    start = date(2026, 1, 1)
    closes = [100.0 + i for i in range(10)]  # 100..109
    _insert_prices(con, start, closes)

    rebuild_daily_metrics(con)

    last_day = start + timedelta(days=9)  # close=109
    row = _metrics_row(con, last_day)
    close, high_all_time, down_from_52w, return_1w, vol_avg_1w = row[0], row[1], row[2], row[3], row[4]

    assert close == 109.0
    assert high_all_time == 109.0  # prices were monotonically rising
    assert down_from_52w == 0.0  # at its own all-time/52w high
    assert return_1w == (109.0 / 104.0 - 1) * 100  # vs close 5 trading days earlier (104)
    assert vol_avg_1w == 1000.0


def test_eps_and_pe_respect_announced_date_not_quarter_end(con):
    start = date(2026, 1, 1)
    _insert_prices(con, start, [100.0] * 10)  # flat price, so PE differences are only from EPS changing

    # Four consecutive quarters, each announced before the price window,
    # except the most recent one, which is announced mid-window.
    boundary_announce = start + timedelta(days=5)  # 2026-01-06
    quarters = [
        _quarter(date(2025, 3, 31), date(2025, 5, 1), eps=4.0, equity=800, borrowings=200, shares=48),
        _quarter(date(2025, 6, 30), date(2025, 8, 1), eps=4.5),
        _quarter(date(2025, 9, 30), date(2025, 11, 1), eps=5.0, shares=50),
        _quarter(date(2025, 12, 31), boundary_announce, eps=6.0),
    ]
    save_financial_results(con, quarters)

    rebuild_daily_metrics(con)

    before = _metrics_row(con, boundary_announce - timedelta(days=1))
    on_and_after = _metrics_row(con, boundary_announce)

    # Before the 4th quarter's announced_date, only 3 quarters of EPS are
    # known -- trailing EPS can't be computed, so PE must be NULL, not a
    # wrong number using 3 quarters as if it were 4.
    assert before[5] is None  # pe

    expected_eps_ttm = 4.0 + 4.5 + 5.0 + 6.0
    assert on_and_after[5] == 100.0 / expected_eps_ttm  # pe = close / eps_ttm


def test_shares_outstanding_forward_fills_for_market_cap(con):
    start = date(2026, 1, 1)
    _insert_prices(con, start, [100.0] * 10)
    quarters = [
        _quarter(date(2025, 3, 31), date(2025, 5, 1), eps=4.0, shares=48),
        _quarter(date(2025, 9, 30), date(2025, 11, 1), eps=5.0, shares=50),  # shares updated
        _quarter(date(2025, 12, 31), date(2025, 12, 20), eps=6.0, shares=None),  # no BS this quarter
    ]
    save_financial_results(con, quarters)

    rebuild_daily_metrics(con)

    row = _metrics_row(con, start)
    market_cap_cr = row[6]
    assert market_cap_cr == 100.0 * 50 / 1e7  # carries forward the last known share count (50), not None


def test_promoter_pct_respects_filed_date(con):
    start = date(2026, 1, 1)
    _insert_prices(con, start, [100.0] * 10)
    boundary = start + timedelta(days=4)
    save_shareholding(
        con,
        [
            ShareholdingRecord(SYMBOL, date(2025, 9, 30), date(2025, 11, 1), 70.0, None),
            ShareholdingRecord(SYMBOL, date(2025, 12, 31), boundary, 75.0, None),
        ],
    )

    rebuild_daily_metrics(con)

    before = _metrics_row(con, boundary - timedelta(days=1))
    on_day = _metrics_row(con, boundary)
    assert before[7] == 70.0
    assert on_day[7] == 75.0


def _annual(con, rows):
    con.executemany(
        "INSERT INTO annual_financials (symbol, fiscal_year, effective_date, sales, operating_profit, net_profit, "
        "equity, borrowings, eps, shares_outstanding) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )


def _growth_row(con, day):
    return con.execute(
        "SELECT sales_cagr_3y_pct, profit_cagr_3y_pct FROM daily_metrics WHERE symbol = ? AND date = ?",
        [SYMBOL, day],
    ).fetchone()


def test_three_year_growth_compares_with_the_fiscal_year_three_years_back(con):
    start = date(2026, 1, 1)
    _insert_prices(con, start, [100.0] * 3)
    _annual(con, [
        [SYMBOL, 2023, date(2023, 6, 1), 1000.0, 0, 100.0, 500, 0, None, None],
        [SYMBOL, 2024, date(2024, 6, 1), 1200.0, 0, 130.0, 500, 0, None, None],
        [SYMBOL, 2025, date(2025, 6, 1), 1500.0, 0, 160.0, 500, 0, None, None],
        [SYMBOL, 2026, date(2025, 12, 1), 2000.0, 0, 200.0, 500, 0, None, None],
    ])

    rebuild_daily_metrics(con)

    sales, profit = _growth_row(con, start)
    assert round(sales, 4) == round(((2000.0 / 1000.0) ** (1 / 3) - 1) * 100, 4)
    assert round(profit, 4) == round(((200.0 / 100.0) ** (1 / 3) - 1) * 100, 4)


def test_three_year_growth_is_blank_when_a_year_is_missing_in_between(con):
    start = date(2026, 1, 1)
    _insert_prices(con, start, [100.0] * 3)
    # Four rows, but FY2024 is absent: the row three back is FY2022, not FY2023.
    _annual(con, [
        [SYMBOL, 2022, date(2022, 6, 1), 1000.0, 0, 100.0, 500, 0, None, None],
        [SYMBOL, 2023, date(2023, 6, 1), 1100.0, 0, 110.0, 500, 0, None, None],
        [SYMBOL, 2025, date(2025, 6, 1), 1500.0, 0, 150.0, 500, 0, None, None],
        [SYMBOL, 2026, date(2025, 12, 1), 2000.0, 0, 200.0, 500, 0, None, None],
    ])

    rebuild_daily_metrics(con)

    assert _growth_row(con, start) == (None, None)


def test_pe_and_market_cap_fall_back_to_the_annual_figures(con):
    start = date(2026, 1, 1)
    _insert_prices(con, start, [100.0] * 3)
    _annual(con, [[SYMBOL, 2025, date(2025, 6, 1), 1000.0, 0, 100.0, 500, 0, 5.0, 40_000_000]])

    rebuild_daily_metrics(con)

    row = _metrics_row(con, start)
    assert row[5] == 100.0 / 5.0  # pe from the year's EPS
    assert row[6] == 100.0 * 40_000_000 / 1e7  # market cap from the year's share count


def test_quarterly_figures_win_over_the_annual_fallback_and_a_loss_gives_no_pe(con):
    start = date(2026, 1, 1)
    _insert_prices(con, start, [100.0] * 3)
    _annual(con, [[SYMBOL, 2025, date(2025, 6, 1), 1000.0, 0, 100.0, 500, 0, 5.0, 40_000_000]])
    save_financial_results(con, [
        _quarter(date(2025, 3, 31), date(2025, 5, 1), eps=-1.0, shares=48_000_000),
        _quarter(date(2025, 6, 30), date(2025, 8, 1), eps=-1.0),
        _quarter(date(2025, 9, 30), date(2025, 11, 1), eps=-1.0),
        _quarter(date(2025, 12, 31), date(2025, 12, 20), eps=-1.0),
    ])

    rebuild_daily_metrics(con)

    row = _metrics_row(con, start)
    assert row[5] is None  # four quarters of losses: no PE, and not the older annual EPS either
    assert row[6] == 100.0 * 48_000_000 / 1e7


def test_annual_ratios_respect_effective_date(con):
    start = date(2026, 1, 1)
    _insert_prices(con, start, [100.0] * 10)
    boundary = start + timedelta(days=6)
    con.executemany(
        "INSERT INTO annual_financials (symbol, fiscal_year, effective_date, sales, operating_profit, "
        "net_profit, equity, borrowings) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            [SYMBOL, 2025, date(2025, 5, 1), 1000, 200, 100, 800, 200],
            [SYMBOL, 2026, boundary, 1300, 300, 150, 900, 180],
        ],
    )

    rebuild_daily_metrics(con)

    before = _metrics_row(con, boundary - timedelta(days=1))
    on_day = _metrics_row(con, boundary)

    assert before[8] == (200 / (800 + 200)) * 100  # roce_pct from FY2025
    assert before[9] == (100 / 800) * 100  # roe_pct from FY2025
    assert before[10] == 200 / 800  # debt_to_equity from FY2025

    assert on_day[8] == (300 / (900 + 180)) * 100  # roce_pct switches to FY2026 on its effective_date
    assert on_day[9] == (150 / 900) * 100
    assert on_day[10] == 180 / 900
