from datetime import date, timedelta

from engine.features import compute_features, feature_id, find_move_start
from engine.financial_results import FinancialResult
from engine.fundamentals_sync import save_financial_results, save_shareholding
from engine.metrics import rebuild_daily_metrics
from engine.shareholding import ShareholdingRecord

START = date(2025, 1, 1)


def _prices(con, symbol, closes, volumes=None, deliveries=None, highs=None):
    con.execute("INSERT INTO stocks (symbol) VALUES (?) ON CONFLICT DO NOTHING", [symbol])
    rows = []
    for i, c in enumerate(closes):
        rows.append([
            symbol, START + timedelta(days=i), c, (highs or closes)[i], c, c,
            (volumes or [1000] * len(closes))[i], (deliveries or [None] * len(closes))[i],
        ])
    con.executemany(
        "INSERT INTO daily_prices (symbol, date, open, high, low, close, volume, delivery_pct) VALUES (?,?,?,?,?,?,?,?)",
        rows,
    )
    return START + timedelta(days=len(closes) - 1)


def test_feature_id_format():
    assert feature_id("TATAMOTORS", "return_1w_pct") == "M:TATAMOTORS:return_1w_pct"


def test_short_history_gives_none_not_a_guess(con):
    as_of = _prices(con, "AAA", [100.0 + i for i in range(30)])
    f = compute_features(con, ["AAA"], as_of)["AAA"]
    assert f["close"] == 129.0
    assert f["sma_20"] is not None
    assert f["sma_200"] is None and f["price_vs_sma_200_pct"] is None
    assert f["return_12m_pct"] is None
    assert f["return_1m_pct"] is not None
    assert f["pe_5y_median"] is None
    assert f["nifty_above_200dma"] is None  # no index data loaded


def test_returns_and_distance_from_highs(con):
    closes = [100.0] * 25 + [110.0]
    as_of = _prices(con, "AAA", closes)
    f = compute_features(con, ["AAA"], as_of)["AAA"]
    assert round(f["return_1m_pct"], 6) == 10.0
    assert f["down_from_ath_pct"] == 0.0
    assert f["close_above_prior_20d_high"] == 1.0


def test_breakout_volume_ratio_excludes_today_from_the_average(con):
    volumes = [1000] * 59 + [3000]
    as_of = _prices(con, "AAA", [100.0] * 60, volumes=volumes)
    f = compute_features(con, ["AAA"], as_of)["AAA"]
    assert f["breakout_volume_ratio"] == 3.0


def test_symbol_without_a_price_on_as_of_date_gets_empty_features(con):
    as_of = _prices(con, "AAA", [100.0] * 5)
    assert compute_features(con, ["AAA"], as_of + timedelta(days=3))["AAA"] == {}


def test_earnings_use_only_results_announced_by_as_of(con):
    as_of = _prices(con, "AAA", [100.0] * 5)  # Jan 5, 2025

    def q(qe, ann, profit):
        return FinancialResult("AAA", qe, ann, True, 100.0, None, profit, 1.0, None, None, None)

    save_financial_results(con, [
        q(date(2023, 12, 31), date(2024, 1, 20), 10.0),
        q(date(2024, 12, 31), date(2025, 1, 3), 15.0),
        q(date(2025, 3, 31), date(2025, 4, 20), 99.0),  # future: must be ignored
    ])
    f = compute_features(con, ["AAA"], as_of)["AAA"]
    assert round(f["latest_qtr_profit_yoy_pct"], 6) == 50.0
    assert f["days_since_results"] == 2.0


def test_promoter_change_between_last_two_filings(con):
    as_of = _prices(con, "AAA", [100.0] * 5)
    save_shareholding(con, [
        ShareholdingRecord("AAA", date(2024, 9, 30), date(2024, 10, 15), 60.0, None),
        ShareholdingRecord("AAA", date(2024, 12, 31), date(2025, 1, 2), 57.5, None),
    ])
    f = compute_features(con, ["AAA"], as_of)["AAA"]
    assert f["promoter_pct"] == 57.5
    assert f["promoter_pct_change"] == -2.5
    assert f["pledged_pct_change"] is None


def test_pe_comes_from_daily_metrics(con):
    as_of = _prices(con, "AAA", [100.0] * 5)
    save_financial_results(con, [
        FinancialResult("AAA", date(2024, m, 28), date(2024, m, 28), True, None, None, None, 5.0, None, None, 1_000_000)
        for m in (3, 6, 9, 12)
    ])
    rebuild_daily_metrics(con)
    assert compute_features(con, ["AAA"], as_of)["AAA"]["pe"] == 5.0


def test_find_move_start():
    dates = [START + timedelta(days=i) for i in range(6)]
    assert find_move_start(dates, [100, 90, 91, 95, 99, 104]) == dates[1]
    assert find_move_start(dates, [100, 100, 100, 100, 100, 102]) is None
