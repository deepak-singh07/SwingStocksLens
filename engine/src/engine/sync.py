from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import date, timedelta

import duckdb

from . import db
from .announcements import AnnouncementFetcher, EvidenceStore, sync_announcements
from .bhavcopy import BhavcopyFetcher, BhavcopyUnavailable, NSEBhavcopyFetcher
from .corporate_actions import CorporateActionsFetcher, NSECorporateActionsFetcher, apply_adjustments
from .external_fundamentals import AnnualFundamentalsFetcher, ExternalSummary, sync_external_annual
from .financial_results import FinancialResultsFetcher, NSEFinancialResultsFetcher
from .fundamentals_sync import rebuild_annual_financials, save_financial_results, save_shareholding
from .holidays import HolidayCalendar
from .metrics import rebuild_daily_metrics
from .sectors import SectorFetcher, save_sectors
from .shareholding import NSEShareholdingFetcher, ShareholdingFetcher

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
    quarterly_results_fetched: int = 0
    shareholding_fetched: int = 0
    annual_financials_rows: int = 0
    daily_metrics_rows: int = 0
    fundamentals_error: str | None = None
    sectors_assigned: int = 0
    sectors_error: str | None = None
    announcement_chunks: int = 0
    announcements_error: str | None = None
    external: ExternalSummary | None = None
    external_error: str | None = None

    def as_message(self) -> str:
        parts = [f"Fetched {len(self.days_fetched)} day(s)"]
        if self.corporate_actions_applied:
            parts.append(f"{self.corporate_actions_applied} split/bonus adjusted")
        if self.corporate_actions_error:
            parts.append(f"corporate actions not checked ({self.corporate_actions_error})")
        if self.days_inferred_holiday:
            parts.append(f"{len(self.days_inferred_holiday)} inferred holiday(s)")
        if self.quarterly_results_fetched or self.shareholding_fetched:
            parts.append(
                f"{self.quarterly_results_fetched} new results, {self.shareholding_fetched} shareholding filings"
            )
        if self.fundamentals_error:
            parts.append(f"fundamentals not checked ({self.fundamentals_error})")
        if self.external and (self.external.fetched or self.external.no_data or self.external.errors):
            parts.append(self.external.as_message())
        if self.external_error:
            parts.append(f"annual figures not fetched ({self.external_error})")
        if self.sectors_error:
            parts.append(f"sectors not updated ({self.sectors_error})")
        if self.announcement_chunks:
            parts.append(f"{self.announcement_chunks} announcement chunks")
        if self.announcements_error:
            parts.append(f"announcements not fetched ({self.announcements_error})")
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


_ROWS_PER_INSERT = 400


def _insert_in_batches(con: duckdb.DuckDBPyConnection, head: str, one_row: str, tail: str, rows: list) -> None:
    """One INSERT per few hundred rows. DuckDB's executemany runs a statement
    per row and took ~30 seconds for a day's 2,700 prices; the same rows as
    multi-row INSERTs take a fraction of a second."""
    for start in range(0, len(rows), _ROWS_PER_INSERT):
        part = rows[start:start + _ROWS_PER_INSERT]
        con.execute(head + ", ".join([one_row] * len(part)) + tail, [value for row in part for value in row])


def save_prices(con: duckdb.DuckDBPyConnection, rows: list) -> None:
    _insert_in_batches(
        con, "INSERT INTO stocks (symbol, status) VALUES ", "(?, 'active')", " ON CONFLICT (symbol) DO NOTHING",
        [[r.symbol] for r in rows],
    )
    _insert_in_batches(
        con,
        "INSERT INTO daily_prices (symbol, date, open, high, low, close, volume, delivery_pct) VALUES ",
        "(?, ?, ?, ?, ?, ?, ?, ?)",
        """ ON CONFLICT (symbol, date) DO UPDATE SET
            open = excluded.open, high = excluded.high, low = excluded.low,
            close = excluded.close, volume = excluded.volume, delivery_pct = excluded.delivery_pct""",
        [[r.symbol, r.date, r.open, r.high, r.low, r.close, r.volume, r.delivery_pct] for r in rows],
    )


def sync_market_data(
    con: duckdb.DuckDBPyConnection,
    calendar: HolidayCalendar,
    price_fetcher: BhavcopyFetcher | None = None,
    corporate_actions_fetcher: CorporateActionsFetcher | None = None,
    financial_results_fetcher: FinancialResultsFetcher | None = None,
    shareholding_fetcher: ShareholdingFetcher | None = None,
    today: date | None = None,
    first_sync_years_back: int = 10,
    sector_fetcher: SectorFetcher | None = None,
    announcement_fetcher: AnnouncementFetcher | None = None,
    evidence_store: EvidenceStore | None = None,
    announcements_days_back: int = 90,
    annual_fetcher: AnnualFundamentalsFetcher | None = None,
    annual_max_seconds: float | None = None,
) -> SyncSummary:
    price_fetcher = price_fetcher or NSEBhavcopyFetcher()
    corporate_actions_fetcher = corporate_actions_fetcher or NSECorporateActionsFetcher()
    financial_results_fetcher = financial_results_fetcher or NSEFinancialResultsFetcher()
    shareholding_fetcher = shareholding_fetcher or NSEShareholdingFetcher()
    today = today or date.today()
    summary = SyncSummary()

    last_fetched = db.get_last_fetched_date(con)
    start = last_fetched or (today - timedelta(days=365 * first_sync_years_back))

    # NSE publishes a day's bhavcopy after trading closes. Don't request
    # today's file while the session is still in progress.
    price_cutoff = today - timedelta(days=1)
    for day in calendar.trading_days_between(start, price_cutoff):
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

        save_prices(con, rows)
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
            # hiccup shouldn't throw that away. Retrying this date range
            # requires an explicit backfill; normal sync only fetches new days.
            summary.corporate_actions_error = str(e)

    # Fundamentals run on their own clock (filings trickle in year-round,
    # independent of which price days were just fetched), so this isn't
    # gated on summary.days_fetched -- it always checks for anything new
    # since the last fundamentals check.
    last_fundamentals_check = db.get_last_fundamentals_check(con)
    fundamentals_start = last_fundamentals_check or (today - timedelta(days=365 * first_sync_years_back))
    try:
        results = financial_results_fetcher.fetch(fundamentals_start, today)
        save_financial_results(con, results)
        summary.quarterly_results_fetched = len(results)

        shareholding_records = shareholding_fetcher.fetch(fundamentals_start, today)
        save_shareholding(con, shareholding_records)
        summary.shareholding_fetched = len(shareholding_records)

        db.set_last_fundamentals_check(con, today)
    except Exception as e:
        # Same principle as corporate actions: don't lose the price sync
        # over a fundamentals hiccup. last_fundamentals_check is only
        # advanced on success, so nothing in this window is skipped next time.
        summary.fundamentals_error = str(e)

    # Annual figures from Yahoo (opt-in like the Phase 4 inputs below). Time
    # limited: the most-traded stocks go first and the rest follow on the
    # next sync, so one slow Yahoo never holds the whole sync hostage.
    if annual_fetcher is not None:
        try:
            summary.external = sync_external_annual(con, annual_fetcher, max_seconds=annual_max_seconds)
        except Exception as e:
            summary.external_error = str(e)

    summary.annual_financials_rows = rebuild_annual_financials(con)
    # The metrics need nothing from the slow steps below (sectors,
    # announcements), so they are rebuilt now: a sync cut short there must
    # not leave daily_metrics weeks behind the prices.
    summary.daily_metrics_rows = rebuild_daily_metrics(con)

    # Phase 4 inputs. Opt-in (None = skipped) so a sync that doesn't pass
    # them -- notably every pre-Phase-4 test -- never touches the network
    # or ChromaDB. Like the steps above, a failure here is reported, not fatal.
    if sector_fetcher is not None:
        try:
            summary.sectors_assigned = save_sectors(con, sector_fetcher.fetch())
        except Exception as e:
            summary.sectors_error = str(e)

    if announcement_fetcher is not None and evidence_store is not None:
        last_check = db.get_last_announcements_check(con)
        ann_start = last_check or (today - timedelta(days=announcements_days_back))
        try:
            summary.announcement_chunks = sync_announcements(evidence_store, announcement_fetcher, ann_start, today)
            db.set_last_announcements_check(con, today)
        except Exception as e:
            summary.announcements_error = str(e)

    return summary
