from engine.signals import evaluate_signals


def test_missing_inputs_never_fire_a_signal():
    assert evaluate_signals({}, "swing") == []
    assert evaluate_signals({"close": 100.0, "sma_200": None}, "swing") == []


def test_near_ath_is_a_momentum_signal_only():
    f = {"down_from_ath_pct": 3.0}
    assert evaluate_signals(f, "swing") == ["NEAR_ATH"]
    assert evaluate_signals(f, "recovery") == []


def test_stage2_breakout_needs_every_condition():
    f = {
        "close_above_prior_20d_high": 1.0, "breakout_volume_ratio": 2.0,
        "price_vs_sma_50_pct": 5.0, "price_vs_sma_200_pct": 10.0,
        "sma_50_rising": 1.0, "sma_200_rising": 1.0,
    }
    assert "STAGE2_BREAKOUT" in evaluate_signals(f, "swing")
    assert "STAGE2_BREAKOUT" not in evaluate_signals({**f, "breakout_volume_ratio": 1.4}, "swing")
    assert "STAGE2_BREAKOUT" not in evaluate_signals({**f, "sma_200_rising": 0.0}, "swing")


def test_earnings_acceleration_requires_three_rising_quarters():
    rising = {"profit_yoy_pct_q1": 5.0, "profit_yoy_pct_q2": 12.0, "profit_yoy_pct_q3": 30.0}
    assert "EARNINGS_ACCELERATION" in evaluate_signals(rising, "recovery")
    assert "EARNINGS_ACCELERATION" not in evaluate_signals({**rising, "profit_yoy_pct_q2": 40.0}, "recovery")
    assert "EARNINGS_ACCELERATION" not in evaluate_signals({**rising, "profit_yoy_pct_q1": None}, "recovery")


def test_multi_query_hit():
    assert "MULTI_QUERY_HIT" in evaluate_signals({"close": 1.0}, "swing", queries_passed=2)
    assert "MULTI_QUERY_HIT" not in evaluate_signals({"close": 1.0}, "swing", queries_passed=1)


def test_below_200dma_needs_a_falling_average():
    assert "BELOW_200DMA" in evaluate_signals({"price_vs_sma_200_pct": -4.0, "sma_200_rising": 0.0}, "swing")
    assert "BELOW_200DMA" not in evaluate_signals({"price_vs_sma_200_pct": -4.0, "sma_200_rising": 1.0}, "swing")


def test_market_wide_drawdown_needs_nifty_and_sector():
    f = {"down_from_52w_high_pct": 25.0, "nifty_down_from_52w_high_pct": 20.0, "sector_down_from_52w_high_pct": 28.0}
    assert "MARKET_WIDE_DRAWDOWN" in evaluate_signals(f, "recovery")
    assert "MARKET_WIDE_DRAWDOWN" not in evaluate_signals({**f, "sector_down_from_52w_high_pct": None}, "recovery")
    assert "MARKET_WIDE_DRAWDOWN" not in evaluate_signals({**f, "nifty_down_from_52w_high_pct": 5.0}, "recovery")


def test_promoter_selling_or_pledge():
    assert "PROMOTER_SELLING_OR_PLEDGE" in evaluate_signals({"promoter_pct_change": -1.0}, "swing")
    assert "PROMOTER_SELLING_OR_PLEDGE" in evaluate_signals({"pledged_pct_change": 2.0}, "swing")
    assert "PROMOTER_SELLING_OR_PLEDGE" not in evaluate_signals({"promoter_pct_change": 0.5}, "swing")


def test_corporate_action_within_ten_days():
    assert "CORPORATE_ACTION" in evaluate_signals({"days_since_corporate_action": 3.0}, "swing")
    assert "CORPORATE_ACTION" not in evaluate_signals({"days_since_corporate_action": 30.0}, "swing")
