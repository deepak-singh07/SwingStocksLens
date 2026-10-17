from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path

_SEED_PATH = Path(__file__).parent / "data" / "nse_holidays_seed.json"


def _load_seed() -> dict[str, list[str]]:
    return json.loads(_SEED_PATH.read_text())


def fetch_live_holiday_list(year: int) -> list[str]:
    """Pull NSE's CM (equities) trading-holiday list and keep only `year`.

    NSE's holiday-master endpoint only ever returns the current year's
    calendar in practice, so this is a no-op (returns []) for any other
    year — those are not expected to succeed and the caller falls back
    to inferring holidays from missing bhavcopy files instead (see
    `sync.py`).
    """
    from jugaad_data.nse import NSELive

    live = NSELive()
    data = live.get("holiday_list")
    cm = data.get("CM", [])
    out = []
    for row in cm:
        d = datetime.strptime(row["tradingDate"], "%d-%b-%Y").date()
        if d.year == year:
            out.append(d.isoformat())
    return sorted(out)


class HolidayCalendar:
    """Which days NSE's equity segment is closed, beyond weekends.

    Backed by a small on-disk cache (`cache_path`) so a day's trading
    status never depends on the network being up. The bundled seed file
    (fetched from NSE on 2026-10-17, see nse_holidays_seed.json) covers
    2025-2026 so a first run works offline too. Years further back aren't
    seeded — NSE's live endpoint only ever serves the current year's list,
    so there's no free source for older holiday calendars. `sync.py`
    covers that gap: a weekday whose bhavcopy genuinely isn't published,
    for a date old enough to be fully settled, is treated as an inferred
    holiday and added to this cache via `mark_holiday`.
    """

    def __init__(self, cache_path: Path, fetch_live=fetch_live_holiday_list):
        self._cache_path = cache_path
        self._fetch_live = fetch_live
        self._by_year: dict[str, list[str]] = self._load_cache()

    def _load_cache(self) -> dict[str, list[str]]:
        if self._cache_path.exists():
            return json.loads(self._cache_path.read_text())
        seed = _load_seed()
        self._save_cache(seed)
        return seed

    def _save_cache(self, data: dict[str, list[str]] | None = None) -> None:
        self._cache_path.parent.mkdir(parents=True, exist_ok=True)
        self._cache_path.write_text(json.dumps(data if data is not None else self._by_year, indent=2))

    def ensure_year(self, year: int) -> None:
        """Fetch+cache that year's holidays from NSE if we don't have them yet."""
        if str(year) in self._by_year:
            return
        try:
            dates = self._fetch_live(year)
        except Exception:
            dates = []
        self._by_year[str(year)] = dates
        self._save_cache()

    def is_known_holiday(self, day: date) -> bool:
        self.ensure_year(day.year)
        return day.isoformat() in self._by_year.get(str(day.year), [])

    def is_trading_day(self, day: date) -> bool:
        if day.weekday() >= 5:  # Saturday, Sunday
            return False
        return not self.is_known_holiday(day)

    def mark_holiday(self, day: date) -> None:
        """Record a date we've inferred is a holiday (bhavcopy genuinely
        missing for a weekday old enough to be fully settled), so future
        syncs skip it without a wasted network round-trip."""
        key = str(day.year)
        days = self._by_year.setdefault(key, [])
        if day.isoformat() not in days:
            days.append(day.isoformat())
            days.sort()
            self._save_cache()

    def trading_days_between(self, start: date, end: date) -> list[date]:
        """Every trading day strictly after `start` up to and including `end`."""
        days = []
        d = start + timedelta(days=1)
        while d <= end:
            if self.is_trading_day(d):
                days.append(d)
            d += timedelta(days=1)
        return days
