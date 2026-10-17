from datetime import date

from engine.financial_results import FinancialResult
from engine.fundamentals_sync import rebuild_annual_financials, save_financial_results, save_shareholding
from engine.shareholding import ShareholdingRecord


def _quarter(symbol, quarter_end, announced, sales, op, net, eps, equity=None, borrowings=None, shares=None):
    return FinancialResult(symbol, quarter_end, announced, True, sales, op, net, eps, equity, borrowings, shares)


def test_save_financial_results_upserts_on_rerun(con):
    r1 = _quarter("TCS", date(2026, 9, 30), date(2026, 10, 8), 100, 20, 10, 5)
    save_financial_results(con, [r1])
    row = con.execute("SELECT sales FROM quarterly_results WHERE symbol='TCS'").fetchone()
    assert row == (100.0,)

    r1_revised = _quarter("TCS", date(2026, 9, 30), date(2026, 10, 9), 105, 21, 11, 5.2)
    save_financial_results(con, [r1_revised])
    row = con.execute("SELECT sales, announced_date FROM quarterly_results WHERE symbol='TCS'").fetchone()
    assert row == (105.0, date(2026, 10, 9))
    assert con.execute("SELECT count(*) FROM quarterly_results").fetchone()[0] == 1


def test_save_shareholding_upserts(con):
    rec = ShareholdingRecord("TCS", date(2026, 6, 30), date(2026, 7, 21), 71.77, None)
    save_shareholding(con, [rec])
    row = con.execute("SELECT promoter_pct FROM shareholding WHERE symbol='TCS'").fetchone()
    assert row == (71.77,)


def test_rebuild_annual_financials_sums_four_complete_quarters(con):
    # Fiscal year 2026 = Apr 2025 - Mar 2026 -> quarters ending Jun/Sep/Dec 2025, Mar 2026
    quarters = [
        _quarter("TCS", date(2025, 6, 30), date(2025, 8, 1), 100, 20, 10, 2),
        _quarter("TCS", date(2025, 9, 30), date(2025, 11, 1), 110, 22, 11, 2.2, equity=1000, borrowings=200),
        _quarter("TCS", date(2025, 12, 31), date(2026, 2, 1), 120, 24, 12, 2.4),
        _quarter("TCS", date(2026, 3, 31), date(2026, 5, 1), 130, 26, 13, 2.6, equity=1200, borrowings=180),
    ]
    save_financial_results(con, quarters)

    count = rebuild_annual_financials(con)

    assert count == 1
    row = con.execute(
        "SELECT fiscal_year, effective_date, sales, operating_profit, net_profit, equity, borrowings "
        "FROM annual_financials WHERE symbol='TCS'"
    ).fetchone()
    assert row == (2026, date(2026, 5, 1), 460.0, 92.0, 46.0, 1200.0, 180.0)


def test_rebuild_annual_financials_skips_an_incomplete_year(con):
    # Only 3 quarters -- the fiscal year never gets a row.
    quarters = [
        _quarter("TCS", date(2025, 6, 30), date(2025, 8, 1), 100, 20, 10, 2),
        _quarter("TCS", date(2025, 9, 30), date(2025, 11, 1), 110, 22, 11, 2.2),
        _quarter("TCS", date(2025, 12, 31), date(2026, 2, 1), 120, 24, 12, 2.4),
    ]
    save_financial_results(con, quarters)

    count = rebuild_annual_financials(con)

    assert count == 0


def test_rebuild_annual_financials_nulls_sum_when_any_quarter_missing_a_field(con):
    quarters = [
        _quarter("TCS", date(2025, 6, 30), date(2025, 8, 1), 100, 20, 10, 2),
        _quarter("TCS", date(2025, 9, 30), date(2025, 11, 1), None, 22, 11, 2.2),  # sales missing this quarter
        _quarter("TCS", date(2025, 12, 31), date(2026, 2, 1), 120, 24, 12, 2.4),
        _quarter("TCS", date(2026, 3, 31), date(2026, 5, 1), 130, 26, 13, 2.6),
    ]
    save_financial_results(con, quarters)

    rebuild_annual_financials(con)

    row = con.execute("SELECT sales, operating_profit FROM annual_financials WHERE symbol='TCS'").fetchone()
    assert row[0] is None  # sales not silently understated
    assert row[1] == 92.0  # operating_profit was complete across all 4 quarters
