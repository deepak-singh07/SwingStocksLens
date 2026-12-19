from datetime import date

import pytest

from engine import db
from engine.bhavcopy import BhavcopyUnavailable, PriceRow
from engine.holidays import HolidayCalendar
from engine.sync import SyncStopped, save_prices, sync_market_data


class FakePriceFetcher:
    """Days in `unavailable_days` raise; days in `rows_by_day` return those
    rows; any other day defaults to one generic row, so tests that only
    care about one specific day don't need to hand-configure every day
    in the walked range."""

    def __init__(self, rows_by_day=None, unavailable_days=None):
        self.rows_by_day = rows_by_day or {}
        self.unavailable_days = unavailable_days or set()
        self.calls = []

    def fetch_prices(self, day):
        self.calls.append(day)
        if day in self.unavailable_days:
            raise BhavcopyUnavailable(f"no file for {day}")
        return self.rows_by_day.get(day, [_row("DEFAULT", day)])


class FakeCorporateActionsFetcher:
    def __init__(self, actions=None):
        self.actions = actions or []
        self.calls = []

    def fetch(self, from_date, to_date):
        self.calls.append((from_date, to_date))
        return self.actions


class FakeFinancialResultsFetcher:
    def __init__(self, results=None):
        self.results = results or []
        self.calls = []

    def fetch(self, from_date, to_date):
        self.calls.append((from_date, to_date))
        return self.results


class FakeShareholdingFetcher:
    def __init__(self, records=None):
        self.records = records or []
        self.calls = []

    def fetch(self, from_date, to_date):
        self.calls.append((from_date, to_date))
        return self.records


def _sync(con, calendar, **kwargs):
    """sync_market_data with no-op fundamentals fetchers by default, so
    tests that only care about price/corporate-action behaviour don't hit
    the real NSE endpoints."""
    kwargs.setdefault("financial_results_fetcher", FakeFinancialResultsFetcher())
    kwargs.setdefault("shareholding_fetcher", FakeShareholdingFetcher())
    return sync_market_data(con, calendar, **kwargs)


def _calendar(tmp_path):
    return HolidayCalendar(tmp_path / "cache.json", fetch_live=lambda year: [])


def _row(symbol, day, close=100.0):
    return PriceRow(symbol=symbol, date=day, open=close, high=close, low=close, close=close, volume=1000, delivery_pct=None)


def test_sync_saves_each_day_and_advances_last_fetched_date(con, tmp_path):
    calendar = _calendar(tmp_path)
    day1, day2 = date(2026, 10, 12), date(2026, 10, 13)  # Mon, Tue -- ordinary weekdays
    fetcher = FakePriceFetcher(rows_by_day={day1: [_row("TCS", day1)], day2: [_row("TCS", day2)]})
    db.set_last_fetched_date(con, date(2026, 10, 11))

    summary = _sync(
        con, calendar, price_fetcher=fetcher, corporate_actions_fetcher=FakeCorporateActionsFetcher(),
        today=date(2026, 10, 14),
    )

    assert summary.days_fetched == [day1, day2]
    assert db.get_last_fetched_date(con) == day2
    rows = con.execute("SELECT date, close FROM daily_prices ORDER BY date").fetchall()
    assert rows == [(day1, 100.0), (day2, 100.0)]


def test_resuming_sync_only_fetches_new_days(con, tmp_path):
    calendar = _calendar(tmp_path)
    day1 = date(2026, 10, 12)
    fetcher = FakePriceFetcher(rows_by_day={day1: [_row("TCS", day1)]})
    db.set_last_fetched_date(con, date(2026, 10, 11))

    summary = _sync(
        con, calendar, price_fetcher=fetcher, corporate_actions_fetcher=FakeCorporateActionsFetcher(),
        today=date(2026, 10, 13),
    )
    assert summary.days_fetched == [day1]

    # Calling again with the same "today" should be a no-op: last_fetched_date
    # already covers everything.
    summary2 = _sync(
        con, calendar, price_fetcher=fetcher, corporate_actions_fetcher=FakeCorporateActionsFetcher(),
        today=date(2026, 10, 13),
    )
    assert summary2.days_fetched == []


def test_sync_does_not_request_today_and_rebuilds_stale_metrics(con, tmp_path):
    calendar = _calendar(tmp_path)
    yesterday, today = date(2026, 12, 16), date(2026, 12, 17)
    save_prices(con, [_row("TCS", yesterday, close=123.0)])
    db.set_last_fetched_date(con, yesterday)
    con.execute(
        "INSERT INTO daily_metrics (symbol, date, close) VALUES ('TCS', ?, 100.0)",
        [date(2026, 10, 30)],
    )
    fetcher = FakePriceFetcher(unavailable_days={today})

    summary = _sync(
        con, calendar, price_fetcher=fetcher, corporate_actions_fetcher=FakeCorporateActionsFetcher(),
        today=today,
    )

    assert today not in fetcher.calls
    assert summary.daily_metrics_rows == 1
    assert con.execute("SELECT date, close FROM daily_metrics WHERE symbol='TCS'").fetchone() == (yesterday, 123.0)


def test_missing_file_for_a_recent_day_stops_the_sync_but_keeps_earlier_days(con, tmp_path):
    calendar = _calendar(tmp_path)
    day1, day2 = date(2026, 10, 12), date(2026, 10, 13)
    fetcher = FakePriceFetcher(
        rows_by_day={day1: [_row("TCS", day1)]},
        unavailable_days={day2},
    )
    db.set_last_fetched_date(con, date(2026, 10, 11))

    with pytest.raises(SyncStopped) as exc_info:
        _sync(
            con, calendar, price_fetcher=fetcher, corporate_actions_fetcher=FakeCorporateActionsFetcher(),
            today=date(2026, 10, 14),  # day2 is yesterday, not settled, so don't infer a holiday
        )

    assert exc_info.value.stopped_at == day2
    # day1 was saved before the stop.
    assert db.get_last_fetched_date(con) == day1


def test_missing_file_for_an_old_settled_day_is_treated_as_an_inferred_holiday(con, tmp_path):
    calendar = _calendar(tmp_path)
    old_day = date(2018, 5, 1)  # Tuesday
    today = date(2018, 5, 8)  # a week later, so old_day is well past SETTLED_AFTER_DAYS
    fetcher = FakePriceFetcher(unavailable_days={old_day})
    db.set_last_fetched_date(con, date(2018, 4, 30))

    summary = _sync(
        con, calendar, price_fetcher=fetcher, corporate_actions_fetcher=FakeCorporateActionsFetcher(),
        today=today,
    )

    assert old_day in summary.days_inferred_holiday
    assert not calendar.is_trading_day(old_day)
    # The old settled day shouldn't have been retried 3 times.
    assert fetcher.calls.count(old_day) == 1


def test_corporate_actions_are_fetched_for_the_synced_date_range_and_applied(con, tmp_path):
    from engine.corporate_actions import CorporateAction

    calendar = _calendar(tmp_path)
    day1, day2 = date(2026, 10, 12), date(2026, 10, 13)
    price_fetcher = FakePriceFetcher(rows_by_day={day1: [_row("TCS", day1)], day2: [_row("TCS", day2)]})
    action = CorporateAction("TCS", day2, "bonus", 0.5, "Bonus 1:1")
    ca_fetcher = FakeCorporateActionsFetcher(actions=[action])
    db.set_last_fetched_date(con, date(2026, 10, 11))

    summary = _sync(
        con, calendar, price_fetcher=price_fetcher, corporate_actions_fetcher=ca_fetcher,
        today=date(2026, 10, 14),
    )

    assert ca_fetcher.calls == [(day1, day2)]
    assert summary.corporate_actions_applied == 1
    close_before = con.execute(
        "SELECT close FROM daily_prices WHERE symbol='TCS' AND date=?", [day1]
    ).fetchone()[0]
    assert close_before == 50.0  # rescaled by the bonus factor


def test_corporate_actions_failure_does_not_lose_already_saved_prices(con, tmp_path):
    calendar = _calendar(tmp_path)
    day1 = date(2026, 10, 12)
    price_fetcher = FakePriceFetcher(rows_by_day={day1: [_row("TCS", day1)]})

    class BrokenCorporateActionsFetcher:
        def fetch(self, from_date, to_date):
            raise ConnectionError("NSE unreachable")

    db.set_last_fetched_date(con, date(2026, 10, 11))
    summary = _sync(
        con, calendar, price_fetcher=price_fetcher, corporate_actions_fetcher=BrokenCorporateActionsFetcher(),
        today=date(2026, 10, 13),
    )

    assert summary.days_fetched == [day1]
    assert summary.corporate_actions_error == "NSE unreachable"
    assert db.get_last_fetched_date(con) == day1


def test_fundamentals_are_fetched_and_saved_and_advance_their_own_cursor(con, tmp_path):
    from engine.financial_results import FinancialResult
    from engine.shareholding import ShareholdingRecord

    calendar = _calendar(tmp_path)
    day1 = date(2026, 10, 12)
    price_fetcher = FakePriceFetcher(rows_by_day={day1: [_row("TCS", day1)]})
    result = FinancialResult("TCS", date(2026, 9, 30), date(2026, 10, 8), True, 100, 20, 10, 5, 800, 200, 48)
    share = ShareholdingRecord("TCS", date(2026, 9, 30), date(2026, 10, 8), 71.0, None)
    fr_fetcher = FakeFinancialResultsFetcher(results=[result])
    sh_fetcher = FakeShareholdingFetcher(records=[share])
    db.set_last_fetched_date(con, date(2026, 10, 11))
    db.set_last_fundamentals_check(con, date(2026, 9, 1))

    summary = sync_market_data(
        con, calendar, price_fetcher=price_fetcher,
        corporate_actions_fetcher=FakeCorporateActionsFetcher(),
        financial_results_fetcher=fr_fetcher, shareholding_fetcher=sh_fetcher,
        today=date(2026, 10, 13),
    )

    assert fr_fetcher.calls == [(date(2026, 9, 1), date(2026, 10, 13))]
    assert sh_fetcher.calls == [(date(2026, 9, 1), date(2026, 10, 13))]
    assert summary.quarterly_results_fetched == 1
    assert summary.shareholding_fetched == 1
    assert db.get_last_fundamentals_check(con) == date(2026, 10, 13)
    assert con.execute("SELECT promoter_pct FROM shareholding WHERE symbol='TCS'").fetchone() == (71.0,)


def test_fundamentals_failure_does_not_lose_already_saved_prices_or_advance_cursor(con, tmp_path):
    calendar = _calendar(tmp_path)
    day1 = date(2026, 10, 12)
    price_fetcher = FakePriceFetcher(rows_by_day={day1: [_row("TCS", day1)]})

    class BrokenFinancialResultsFetcher:
        def fetch(self, from_date, to_date):
            raise ConnectionError("NSE unreachable")

    db.set_last_fetched_date(con, date(2026, 10, 11))
    db.set_last_fundamentals_check(con, date(2026, 9, 1))

    summary = sync_market_data(
        con, calendar, price_fetcher=price_fetcher,
        corporate_actions_fetcher=FakeCorporateActionsFetcher(),
        financial_results_fetcher=BrokenFinancialResultsFetcher(),
        shareholding_fetcher=FakeShareholdingFetcher(),
        today=date(2026, 10, 13),
    )

    assert summary.days_fetched == [day1]  # price sync unaffected
    assert summary.fundamentals_error == "NSE unreachable"
    assert db.get_last_fundamentals_check(con) == date(2026, 9, 1)  # not advanced, so retried next time


def test_daily_metrics_is_rebuilt_after_a_sync(con, tmp_path):
    calendar = _calendar(tmp_path)
    day1 = date(2026, 10, 12)
    price_fetcher = FakePriceFetcher(rows_by_day={day1: [_row("TCS", day1, close=100.0)]})
    db.set_last_fetched_date(con, date(2026, 10, 11))

    summary = _sync(con, calendar, price_fetcher=price_fetcher,
                     corporate_actions_fetcher=FakeCorporateActionsFetcher(), today=date(2026, 10, 13))

    assert summary.daily_metrics_rows == 1
    row = con.execute("SELECT close FROM daily_metrics WHERE symbol='TCS'").fetchone()
    assert row == (100.0,)


class _NoStore:
    def add(self, chunks):
        return 0


class _AnnouncementsThatNeverFinish:
    def fetch(self, from_date, to_date):
        raise KeyboardInterrupt  # what a stopped or killed sync looks like from inside


def test_daily_metrics_is_rebuilt_before_the_slow_announcements_step(con, tmp_path):
    """A sync cut short during announcements (the slowest step) used to leave
    daily_metrics weeks behind the prices, so queries ran on stale data."""
    calendar = _calendar(tmp_path)
    day1 = date(2026, 10, 12)
    price_fetcher = FakePriceFetcher(rows_by_day={day1: [_row("TCS", day1, close=100.0)]})
    db.set_last_fetched_date(con, date(2026, 10, 11))

    with pytest.raises(KeyboardInterrupt):
        _sync(con, calendar, price_fetcher=price_fetcher, corporate_actions_fetcher=FakeCorporateActionsFetcher(),
              today=date(2026, 10, 13), announcement_fetcher=_AnnouncementsThatNeverFinish(), evidence_store=_NoStore())

    assert con.execute("SELECT close FROM daily_metrics WHERE symbol='TCS'").fetchone() == (100.0,)


def test_save_prices_handles_more_rows_than_one_insert_batch_and_upserts(con):
    from engine.sync import save_prices

    day = date(2026, 10, 12)
    rows = [_row(f"S{i:04d}", day, close=float(i)) for i in range(1000)]  # more than one batch of rows

    save_prices(con, rows)
    save_prices(con, [_row("S0007", day, close=999.0)])  # a re-fetch of one day updates, not duplicates

    assert con.execute("SELECT count(*) FROM daily_prices").fetchone()[0] == 1000
    assert con.execute("SELECT count(*) FROM stocks").fetchone()[0] == 1000
    assert con.execute("SELECT close FROM daily_prices WHERE symbol = 'S0007'").fetchone() == (999.0,)
    assert con.execute("SELECT close FROM daily_prices WHERE symbol = 'S0999'").fetchone() == (999.0,)
