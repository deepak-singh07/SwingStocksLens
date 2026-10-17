from datetime import date

import pytest

from engine.corporate_actions import CorporateAction, apply_adjustments, parse_action


@pytest.mark.parametrize(
    "subject,expected_type,expected_factor",
    [
        ("Bonus 1:1", "bonus", 0.5),
        ("Bonus 1:2", "bonus", 2 / 3),
        (
            "Face Value Split (Sub-Division) - From Rs 10/- Per Share To Rs 2/- Per Share",
            "split",
            0.2,
        ),
        (
            "Consolidation Of Equity Shares From Re 1 Per Share To Rs 10 Per Share",
            "consolidation",
            10.0,
        ),
    ],
)
def test_parse_action_computes_price_factor(subject, expected_type, expected_factor):
    action = parse_action("TATAMOTORS", date(2026, 10, 16), subject)
    assert action.type == expected_type
    assert action.ratio_or_amount == pytest.approx(expected_factor)


def test_parse_action_dividend_is_flagged_not_rescaled():
    action = parse_action("TATAMOTORS", date(2026, 10, 16), "Dividend Rs 5 Per Share")
    assert action.type == "dividend"
    assert action.ratio_or_amount == pytest.approx(5.0)


def test_parse_action_unrecognized_subject_is_other():
    action = parse_action("TATAMOTORS", date(2026, 10, 16), "Rights 1:2 @ Premium Rs 1/")
    assert action.type == "other"
    assert action.ratio_or_amount is None


def test_apply_adjustments_rescales_prices_before_ex_date_only(con):
    con.execute(
        "INSERT INTO stocks (symbol) VALUES ('TATAMOTORS')"
    )
    con.executemany(
        "INSERT INTO daily_prices (symbol, date, open, high, low, close, volume) VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            ["TATAMOTORS", date(2026, 3, 9), 1000, 1010, 990, 1000, 1000],
            ["TATAMOTORS", date(2026, 3, 10), 500, 505, 495, 500, 2000],
        ],
    )
    action = CorporateAction("TATAMOTORS", date(2026, 3, 10), "split", 0.5, "1:2 split")

    applied = apply_adjustments(con, [action])

    assert applied == 1
    before = con.execute(
        "SELECT close, volume, adj_factor FROM daily_prices WHERE symbol='TATAMOTORS' AND date=?",
        [date(2026, 3, 9)],
    ).fetchone()
    assert before == (500.0, 2000, 0.5)

    after = con.execute(
        "SELECT close, volume, adj_factor FROM daily_prices WHERE symbol='TATAMOTORS' AND date=?",
        [date(2026, 3, 10)],
    ).fetchone()
    assert after == (500.0, 2000, 1.0)


def test_apply_adjustments_is_idempotent(con):
    con.execute("INSERT INTO stocks (symbol) VALUES ('TATAMOTORS')")
    con.execute(
        "INSERT INTO daily_prices (symbol, date, open, high, low, close, volume) VALUES "
        "('TATAMOTORS', '2026-03-09', 1000, 1010, 990, 1000, 1000)"
    )
    action = CorporateAction("TATAMOTORS", date(2026, 3, 10), "split", 0.5, "1:2 split")

    apply_adjustments(con, [action])
    applied_second_time = apply_adjustments(con, [action])

    assert applied_second_time == 0
    close = con.execute(
        "SELECT close FROM daily_prices WHERE symbol='TATAMOTORS' AND date='2026-03-09'"
    ).fetchone()[0]
    assert close == 500.0  # not halved twice
