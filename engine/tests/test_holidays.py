from datetime import date

from engine.holidays import HolidayCalendar


def test_weekends_are_not_trading_days(tmp_path):
    cal = HolidayCalendar(tmp_path / "cache.json", fetch_live=lambda year: [])
    saturday = date(2026, 10, 17)
    sunday = date(2026, 10, 18)
    assert saturday.weekday() == 5
    assert not cal.is_trading_day(saturday)
    assert not cal.is_trading_day(sunday)


def test_seeded_holiday_is_not_a_trading_day(tmp_path):
    cal = HolidayCalendar(tmp_path / "cache.json", fetch_live=lambda year: [])
    diwali_balipratipada = date(2026, 11, 10)  # from the bundled seed file
    assert diwali_balipratipada.weekday() < 5
    assert not cal.is_trading_day(diwali_balipratipada)


def test_ordinary_weekday_is_a_trading_day(tmp_path):
    cal = HolidayCalendar(tmp_path / "cache.json", fetch_live=lambda year: [])
    wednesday = date(2026, 10, 14)
    assert wednesday.weekday() == 2
    assert cal.is_trading_day(wednesday)


def test_unseeded_year_falls_back_when_live_fetch_fails(tmp_path):
    def failing_fetch(year):
        raise ConnectionError("no network")

    cal = HolidayCalendar(tmp_path / "cache.json", fetch_live=failing_fetch)
    # 2017 isn't in the seed and the live fetch fails -- should not raise,
    # just fall back to "weekends only" for that year.
    wednesday_2017 = date(2017, 3, 1)
    assert cal.is_trading_day(wednesday_2017)


def test_mark_holiday_persists_across_instances(tmp_path):
    cache_path = tmp_path / "cache.json"
    cal = HolidayCalendar(cache_path, fetch_live=lambda year: [])
    inferred_holiday = date(2018, 5, 1)
    cal.mark_holiday(inferred_holiday)

    cal2 = HolidayCalendar(cache_path, fetch_live=lambda year: [])
    assert not cal2.is_trading_day(inferred_holiday)


def test_trading_days_between_excludes_weekends_and_holidays(tmp_path):
    cal = HolidayCalendar(tmp_path / "cache.json", fetch_live=lambda year: [])
    # 2026-10-14 (Wed) .. 2026-10-20 (Tue, Dussehra holiday) spans a weekend
    # (17th, 18th) and a seeded holiday (20th).
    days = cal.trading_days_between(date(2026, 10, 14), date(2026, 10, 20))
    assert days == [
        date(2026, 10, 15),
        date(2026, 10, 16),
        date(2026, 10, 19),
    ]
