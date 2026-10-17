from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import date, timedelta

import duckdb

from . import db
from .bhavcopy import BhavcopyFetcher, BhavcopyUnavailable, NSEBhavcopyFetcher
from .corporate_actions import CorporateActionsFetcher, NSECorporateActionsFetcher, apply_adjustments
from .holidays import HolidayCalendar

# A date older than this many calendar days is "settled" -- NSE has
# definitely finished publishing it, so a missing file means the date was
# a holiday our calendar doesn't know about yet, not that NSE is running
# late. Settled dates aren't retried (retrying a permanently-missing file
# only wastes time); unsettled ones are, since the file may simply not be
# up yet.
SETTLED_AFTER_DAYS = 3
RETRIES_FOR_UNSETTLED_DAY = 3
RETRY_WAIT_SECONDS = 2


class SyncStopped(Exception):
    """A recent trading day's file is missing. Per the HLD, the whole sync
    stops here rather than guessing; whatever ran before stays saved."""

    def __init__(self, stopped_at: date):
        self.stopped_at = stopped_at
        super().__init__(f"Stopped at {stopped_at}: NSE file not available. Press Sync again later.")


@dataclass
class SyncSummary:
    days_fetched: list[date] = field(default_factory=list)
    days_inferred_holiday: list[date] = field(default_factory=list)
    new_stocks: set[str] = field(default_factory=set)
    corporate_actions_applied: int = 0
    corporate_actions_error: str | None = None

    def as_message(self) -> str:
        parts = [f"Fetched {len(self.days_fetched)} day(s)"]
        if self.corporate_actions_applied:
            parts.append(f"{self.corporate_actions_applied} split/bonus adjusted")
        if self.corporate_actions_error:
            parts.append(f"corporate actions not checked ({self.corporate_actions_error})")
        if self.days_inferred_holiday:
            parts.append(f"{len(self.days_inferred_holiday)} inferred holiday(s)")
        if self.days_fetched:
            parts.append(f"data as of {self.days_fetched[-1]}")
        return ", ".join(parts) + "."


def _fetch_prices(fetcher: BhavcopyFetcher, day: date, settled: bool) -> list:
    retries = 1 if settled else RETRIES_FOR_UNSETTLED_DAY
    last_error = None
    for attempt in range(retries):
        try:
            return fetcher.fetch_prices(day)
        except BhavcopyUnavailable as e:
            last_error = e
            if attempt < retries - 1:
                time.sleep(RETRY_WAIT_SECONDS)
    raise last_error


def sync_market_data(
    con: duckdb.DuckDBPyConnection,
    calendar: HolidayCalendar,
    price_fetcher: BhavcopyFetcher | None = None,
    corporate_actions_fetcher: CorporateActionsFetcher | None = None,
    today: date | None = None,
    first_sync_years_back: int = 10,
) -> SyncSummary:
    price_fetcher = price_fetcher or NSEBhavcopyFetcher()
    corporate_actions_fetcher = corporate_actions_fetcher or NSECorporateActionsFetcher()
    today = today or date.today()
    summary = SyncSummary()

    last_fetched = db.get_last_fetched_date(con)
    start = last_fetched or (today - timedelta(days=365 * first_sync_years_back))

    for day in calendar.trading_days_between(start, today):
        settled = (today - day).days > SETTLED_AFTER_DAYS
        try:
            rows = _fetch_prices(price_fetcher, day, settled)
        except BhavcopyUnavailable:
            rows = []

        if not rows:
            if not settled:
                raise SyncStopped(day)
            calendar.mark_holiday(day)
            summary.days_inferred_holiday.append(day)
            continue

        con.executemany(
            "INSERT INTO stocks (symbol, status) VALUES (?, 'active') "
            "ON CONFLICT (symbol) DO NOTHING",
            [[r.symbol] for r in rows],
        )
        con.executemany(
            """
            INSERT INTO daily_prices (symbol, date, open, high, low, close, volume, delivery_pct)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (symbol, date) DO UPDATE SET
                open = excluded.open, high = excluded.high, low = excluded.low,
                close = excluded.close, volume = excluded.volume, delivery_pct = excluded.delivery_pct
            """,
            [[r.symbol, r.date, r.open, r.high, r.low, r.close, r.volume, r.delivery_pct] for r in rows],
        )
        summary.new_stocks.update(r.symbol for r in rows)
        summary.days_fetched.append(day)

        # Saved per day, per the HLD: "if day 4 of 5 fails, days 1-3 stay saved."
        db.set_last_fetched_date(con, day)

    if summary.days_fetched:
        try:
            actions = corporate_actions_fetcher.fetch(summary.days_fetched[0], summary.days_fetched[-1])
            summary.corporate_actions_applied = apply_adjustments(con, actions)
        except Exception as e:
            # Prices for this run are already saved; a corporate-actions
            # hiccup shouldn't throw that away. It's retried on the next sync.
            summary.corporate_actions_error = str(e)

    return summary
