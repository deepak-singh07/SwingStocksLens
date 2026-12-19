from datetime import date, timedelta

from engine import db
from engine.backfill import MAX_CONSECUTIVE_MISSING, backfill_corporate_actions, backfill_prices
from engine.bhavcopy import BhavcopyUnavailable, PriceRow
from engine.corporate_actions import CorporateAction
from engine.holidays import HolidayCalendar

TODAY = date(2026, 1, 30)
OLDEST_HELD = date(2026, 1, 19)  # a Monday


class Prices:
    def __init__(self, missing=(), fail_on=None):
        self.missing, self.fail_on, self.calls = set(missing), fail_on, []

    def fetch_prices(self, day):
        self.calls.append(day)
        if day == self.fail_on:
            raise ConnectionError("network down")
        if day in self.missing:
            raise BhavcopyUnavailable(str(day))
        return [PriceRow("ABC", day, 100.0, 100.0, 100.0, 100.0, 1000, None)]


class Actions:
    def __init__(self, actions=()):
        self.actions, self.calls = list(actions), []

    def fetch(self, from_date, to_date):
        self.calls.append((from_date, to_date))
        return [a for a in self.actions if from_date <= a.ex_date <= to_date]


def _calendar(tmp_path):
    return HolidayCalendar(tmp_path / "cache.json", fetch_live=lambda year: [])


def _hold(con, day=OLDEST_HELD, close=100.0):
    con.execute("INSERT INTO stocks (symbol) VALUES ('ABC') ON CONFLICT DO NOTHING")
    con.execute(
        "INSERT INTO daily_prices (symbol, date, open, high, low, close, volume) VALUES ('ABC', ?, ?, ?, ?, ?, 1000)",
        [day, close, close, close, close],
    )


def _run(con, tmp_path, prices, actions=None, **kwargs):
    kwargs.setdefault("workers", 1)
    kwargs.setdefault("target_start", date(2026, 1, 5))  # Monday: two weeks of weekdays before OLDEST_HELD
    return backfill_prices(
        con, _calendar(tmp_path), prices, today=TODAY,
        corporate_actions_fetcher=actions or Actions(), **kwargs,
    )


def test_fetches_the_days_before_the_oldest_one_newest_first(con, tmp_path):
    _hold(con)
    prices = Prices()

    summary = _run(con, tmp_path, prices)

    # 15 Jan 2026 is an NSE holiday in the bundled calendar, so it is never asked for.
    assert prices.calls == [
        date(2026, 1, 16), date(2026, 1, 14), date(2026, 1, 13), date(2026, 1, 12),
        date(2026, 1, 9), date(2026, 1, 8), date(2026, 1, 7), date(2026, 1, 6), date(2026, 1, 5),
    ]
    assert summary.days_fetched == 9 and summary.reached_target
    assert summary.earliest == date(2026, 1, 5)
    assert con.execute("SELECT min(date), count(*) FROM daily_prices").fetchone() == (date(2026, 1, 5), 10)


def test_running_again_continues_from_the_new_edge(con, tmp_path):
    _hold(con)
    _run(con, tmp_path, Prices(), target_start=date(2026, 1, 12))

    prices = Prices()
    _run(con, tmp_path, prices, target_start=date(2026, 1, 5))

    assert prices.calls[0] == date(2026, 1, 9)  # picks up just before the oldest day now held


def test_a_gap_is_recorded_as_a_holiday_only_once_an_earlier_day_proves_it(con, tmp_path):
    _hold(con)
    holiday = date(2026, 1, 14)
    calendar = _calendar(tmp_path)

    backfill_prices(con, calendar, Prices(missing={holiday}), today=TODAY, target_start=date(2026, 1, 5), workers=1,
                    corporate_actions_fetcher=Actions())

    assert not calendar.is_trading_day(holiday)


def test_a_run_of_missing_days_is_treated_as_blocking_and_not_recorded(con, tmp_path):
    _hold(con)
    blocked = {date(2026, 1, 16), date(2026, 1, 14), date(2026, 1, 13), date(2026, 1, 12), date(2026, 1, 9)}
    assert len(blocked) == MAX_CONSECUTIVE_MISSING
    calendar = _calendar(tmp_path)

    summary = backfill_prices(con, calendar, Prices(missing=blocked), today=TODAY, target_start=date(2026, 1, 5), workers=1,
                              corporate_actions_fetcher=Actions())

    assert summary.days_fetched == 0 and "in a row" in summary.stopped_reason
    assert all(calendar.is_trading_day(d) for d in blocked)  # not mistaken for holidays


def test_a_network_error_stops_but_keeps_the_days_already_saved(con, tmp_path):
    _hold(con)

    summary = _run(con, tmp_path, Prices(fail_on=date(2026, 1, 13)))

    assert summary.days_fetched == 2  # the 16th and 14th were saved before the 13th failed
    assert summary.earliest == date(2026, 1, 14)
    assert "ConnectionError" in summary.stopped_reason


def test_older_rows_get_the_split_factor_already_applied_to_newer_ones(con, tmp_path):
    _hold(con, close=100.0)
    ex_date = date(2026, 1, 13)
    # A 1:2 split (price factor 0.5) that the sync already applied to the rows it held.
    con.execute(
        "INSERT INTO corporate_actions (symbol, ex_date, type, ratio_or_amount, raw_subject, applied) "
        "VALUES ('ABC', ?, 'split', 0.5, 'split', TRUE)", [ex_date],
    )

    _run(con, tmp_path, Prices())

    closes = dict(con.execute("SELECT date, close FROM daily_prices").fetchall())
    assert closes[date(2026, 1, 12)] == 50.0  # before the ex-date: rescaled
    assert closes[date(2026, 1, 5)] == 50.0
    assert closes[date(2026, 1, 13)] == 100.0  # on and after it: untouched
    assert closes[date(2026, 1, 14)] == 100.0
    assert closes[OLDEST_HELD] == 100.0


def test_new_splits_in_the_filled_stretch_are_looked_up_and_applied(con, tmp_path):
    _hold(con)
    split = CorporateAction("ABC", date(2026, 1, 9), "split", 0.1, "From Rs 10/- Per Share To Rs 1/- Per Share")

    summary = _run(con, tmp_path, Prices(), actions=Actions([split]))

    assert summary.corporate_actions_applied == 1
    closes = dict(con.execute("SELECT date, close FROM daily_prices").fetchall())
    assert closes[date(2026, 1, 8)] == 10.0
    assert closes[date(2026, 1, 9)] == 100.0


def test_historical_actions_are_fetched_in_chunks_and_applied_once(con):
    ex_date = date(2017, 1, 5)
    _hold(con, day=ex_date - timedelta(days=1), close=100.0)
    con.execute(
        "INSERT INTO daily_prices (symbol, date, open, high, low, close, volume) "
        "VALUES ('ABC', ?, 100, 100, 100, 100, 1000)",
        [ex_date],
    )
    split = CorporateAction("ABC", ex_date, "split", 0.1, "From Rs 10 Per Share To Rs 1 Per Share")
    actions = Actions([split])

    fetched, applied = backfill_corporate_actions(
        con, actions, date(2016, 12, 20), date(2017, 7, 1),
    )
    fetched_again, applied_again = backfill_corporate_actions(
        con, actions, date(2016, 12, 20), date(2017, 7, 1),
    )

    assert fetched == 1 and applied == 1
    assert fetched_again == 1 and applied_again == 0
    assert len(actions.calls) == 4
    before = con.execute(
        "SELECT close, adj_factor FROM daily_prices WHERE symbol='ABC' AND date=?",
        [ex_date - timedelta(days=1)],
    ).fetchone()
    after = con.execute(
        "SELECT close, adj_factor FROM daily_prices WHERE symbol='ABC' AND date=?",
        [ex_date],
    ).fetchone()
    assert before == (10.0, 0.1)
    assert after == (100.0, 1.0)


def test_nothing_to_anchor_on_when_no_prices_are_stored(con, tmp_path):
    summary = _run(con, tmp_path, Prices())

    assert summary.days_fetched == 0 and "Sync" in summary.stopped_reason
