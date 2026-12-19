from __future__ import annotations

import argparse
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, timedelta

import duckdb

from . import db
from .bhavcopy import BhavcopyFetcher, BhavcopyUnavailable, NSEBhavcopyFetcher
from .config import settings
from .corporate_actions import CorporateActionsFetcher, NSECorporateActionsFetcher, apply_adjustments
from .external_fundamentals import YahooAnnualFetcher, sync_external_annual
from .fundamentals_sync import rebuild_annual_financials
from .holidays import HolidayCalendar
from .metrics import rebuild_daily_metrics
from .sync import save_prices

# Several "no file" weekdays in a row is not a run of holidays: NSE blocking
# or throttling us looks the same as a missing file. Stop instead of
# recording them as holidays.
MAX_CONSECUTIVE_MISSING = 5
CORPORATE_ACTIONS_CHUNK_DAYS = 180


@dataclass
class BackfillSummary:
    days_fetched: int = 0
    days_inferred_holiday: int = 0
    earliest: date | None = None  # oldest price day held after the run
    reached_target: bool = False
    stopped_reason: str | None = None
    corporate_actions_applied: int = 0
    corporate_actions_error: str | None = None

    def as_message(self) -> str:
        parts = [f"{self.days_fetched} older day(s) fetched, history now starts {self.earliest}"]
        if self.corporate_actions_applied:
            parts.append(f"{self.corporate_actions_applied} split/bonus adjusted")
        if self.corporate_actions_error:
            parts.append(f"corporate actions not checked ({self.corporate_actions_error})")
        if self.stopped_reason:
            parts.append(f"stopped: {self.stopped_reason}")
        return ", ".join(parts) + "."


def backfill_prices(
    con: duckdb.DuckDBPyConnection,
    calendar: HolidayCalendar,
    fetcher: BhavcopyFetcher,
    *,
    years_back: float = 2,
    target_start: date | None = None,
    today: date | None = None,
    max_seconds: float | None = None,
    workers: int = 3,
    corporate_actions_fetcher: CorporateActionsFetcher | None = None,
    on_progress=None,
) -> BackfillSummary:
    """Fetches the price days *before* the oldest one stored, newest first, so
    a run that is stopped (time, NSE, the network) still leaves one unbroken
    stretch of history and the next run carries on from its edge. The normal
    sync only moves forward, which is why a first sync that was cut short
    never filled in the past.

    Rows added here are raw prices, so the split/bonus factors already
    applied to the newer rows are applied to them too (see _catch_up)."""
    today = today or date.today()
    target_start = target_start or today - timedelta(days=round(365 * years_back))
    summary = BackfillSummary()

    row = con.execute("SELECT min(date) FROM daily_prices").fetchone()
    old_min = row[0] if row else None
    if old_min is None:
        summary.stopped_reason = "no prices stored yet; run Sync Market Data first"
        return summary
    summary.earliest = old_min

    days = calendar.trading_days_between(target_start - timedelta(days=1), old_min - timedelta(days=1))
    deadline = time.monotonic() + max_seconds if max_seconds is not None else None
    pending_holidays: list[date] = []  # only recorded once an earlier real trading day proves the gap was real
    consecutive_missing = 0

    def fetch_one(day):
        try:
            return fetcher.fetch_prices(day), None
        except BhavcopyUnavailable:
            return [], None
        except Exception as e:  # noqa: BLE001 - network trouble: reported, the days saved so far stay
            return None, e

    # A few days are downloaded at once (each download is slow and mostly
    # waiting), but they are looked at and saved strictly newest first, so the
    # holiday and "NSE is blocking us" rules below see the days in order.
    stopped = False
    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            upcoming = iter(reversed(days))
            window: deque = deque()

            def top_up():
                while len(window) < workers * 2:
                    day = next(upcoming, None)
                    if day is None:
                        return
                    window.append((day, pool.submit(fetch_one, day)))

            top_up()
            while window:
                day, future = window.popleft()
                if deadline is not None and time.monotonic() >= deadline:
                    summary.stopped_reason = "time limit reached; run it again to continue"
                    stopped = True
                    break
                rows, error = future.result()
                if error is not None:
                    summary.stopped_reason = f"{type(error).__name__} fetching {day}: {error}"
                    stopped = True
                    break

                if not rows:
                    consecutive_missing += 1
                    pending_holidays.append(day)
                    if consecutive_missing >= MAX_CONSECUTIVE_MISSING:
                        summary.stopped_reason = (
                            f"NSE had no file for {consecutive_missing} weekdays in a row ({pending_holidays[0]} back "
                            f"to {day}); it is probably limiting requests. Try again later"
                        )
                        pending_holidays.clear()
                        stopped = True
                        break
                    top_up()
                    continue

                for holiday in pending_holidays:
                    calendar.mark_holiday(holiday)
                summary.days_inferred_holiday += len(pending_holidays)
                pending_holidays.clear()
                consecutive_missing = 0

                save_prices(con, rows)
                summary.days_fetched += 1
                summary.earliest = day
                if on_progress and summary.days_fetched % 25 == 0:
                    on_progress(summary.days_fetched, day)
                top_up()
            for _, future in window:
                future.cancel()
        # A run of gaps that reaches the start of the target window can't be
        # proven (nothing earlier was fetched), so it is left unrecorded.
        summary.reached_target = not stopped
    finally:
        if summary.days_fetched:
            _catch_up(con, summary.earliest, old_min)
            _fetch_new_actions(con, summary, corporate_actions_fetcher or NSECorporateActionsFetcher(),
                               summary.earliest, old_min)
    return summary


def _catch_up(con: duckdb.DuckDBPyConnection, first_new: date, old_min: date) -> None:
    """Applies the already-applied split/bonus factors to the rows just added.
    apply_adjustments rescaled only the rows that existed when each action was
    processed, so rows older than that would stay on the pre-split scale."""
    applied = con.execute(
        "SELECT symbol, ex_date, ratio_or_amount FROM corporate_actions "
        "WHERE applied AND type IN ('split', 'bonus', 'consolidation') AND ex_date > ?",
        [first_new],
    ).fetchall()
    for symbol, ex_date, ratio in applied:
        con.execute(
            """
            UPDATE daily_prices
            SET open = open * ?, high = high * ?, low = low * ?, close = close * ?,
                volume = CAST(volume / ? AS BIGINT), adj_factor = adj_factor * ?
            WHERE symbol = ? AND date >= ? AND date < ? AND date < ?
            """,
            [ratio] * 6 + [symbol, first_new, old_min, ex_date],
        )


def _fetch_new_actions(
    con: duckdb.DuckDBPyConnection, summary: BackfillSummary, fetcher: CorporateActionsFetcher,
    first_new: date, old_min: date,
) -> None:
    """Splits and bonuses with an ex-date inside the newly filled stretch have
    never been looked up (the sync only asks about the days it fetches)."""
    start = first_new
    try:
        while start < old_min:
            end = min(start + timedelta(days=CORPORATE_ACTIONS_CHUNK_DAYS), old_min)
            summary.corporate_actions_applied += apply_adjustments(con, fetcher.fetch(start, end))
            start = end + timedelta(days=1)
    except Exception as e:  # noqa: BLE001 - prices stay saved; reported, not fatal
        summary.corporate_actions_error = str(e)


def backfill_corporate_actions(
    con: duckdb.DuckDBPyConnection,
    fetcher: CorporateActionsFetcher,
    start_date: date,
    end_date: date,
) -> tuple[int, int]:
    """Fetch and apply known-universe corporate actions in bounded date chunks."""
    if start_date > end_date:
        raise ValueError("Corporate-action start date must be on or before end date.")

    symbols = {row[0] for row in con.execute("SELECT symbol FROM stocks").fetchall()}
    fetched = applied = 0
    start = start_date
    while start <= end_date:
        end = min(start + timedelta(days=CORPORATE_ACTIONS_CHUNK_DAYS - 1), end_date)
        actions = [
            action for action in fetcher.fetch(start, end)
            if start <= action.ex_date <= end and action.symbol in symbols
        ]
        fetched += len(actions)
        applied += apply_adjustments(con, actions)
        print(f"  {start} to {end}: {len(actions)} actions, {applied} price adjustments applied so far", flush=True)
        start = end + timedelta(days=1)
    return fetched, applied


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Fill in history the normal sync doesn't fetch: older prices and annual company figures."
    )
    parser.add_argument("--price-years", type=float, default=2,
                        help="fetch daily prices back this many years (default 2; 0 = skip)")
    parser.add_argument("--delivery", action="store_true",
                        help="also download each old day's delivery %% file (doubles the time per day)")
    parser.add_argument("--no-fundamentals", action="store_true",
                        help="skip the annual figures from Yahoo Finance")
    parser.add_argument("--max-minutes", type=float, default=None,
                        help="stop each step after this long; run again to continue")
    parser.add_argument("--actions-from", type=date.fromisoformat,
                        help="fetch and apply historical NSE corporate actions from this date")
    parser.add_argument("--actions-to", type=date.fromisoformat,
                        help="fetch and apply historical NSE corporate actions through this date")
    args = parser.parse_args()
    if (args.actions_from is None) != (args.actions_to is None):
        parser.error("--actions-from and --actions-to must be provided together")
    limit = args.max_minutes * 60 if args.max_minutes else None

    con = db.connect(settings.duckdb_path, read_only=False)
    try:
        if not args.no_fundamentals:
            print("Annual company figures from Yahoo Finance (most-traded stocks first)...", flush=True)
            started = time.monotonic()
            result = sync_external_annual(
                con, YahooAnnualFetcher(), max_seconds=limit,
                on_progress=lambda done, total: print(
                    f"  {done}/{total} stocks, {(time.monotonic() - started) / 60:.1f} min", flush=True),
            )
            print(" ", result.as_message(), flush=True)

        if args.price_years > 0:
            print(f"Daily prices back {args.price_years:g} year(s), newest first...", flush=True)
            calendar = HolidayCalendar(settings.holiday_cache_path)
            result = backfill_prices(
                con, calendar, NSEBhavcopyFetcher(with_delivery=args.delivery), years_back=args.price_years,
                max_seconds=limit,
                on_progress=lambda n, day: print(f"  {n} days fetched, now at {day}", flush=True),
            )
            print(" ", result.as_message(), flush=True)

        if args.actions_from is not None:
            print(f"Fetching corporate actions from {args.actions_from} through {args.actions_to}...", flush=True)
            action_count, adjusted_count = backfill_corporate_actions(
                con, NSECorporateActionsFetcher(), args.actions_from, args.actions_to,
            )
            print(f"  {action_count} actions found; {adjusted_count} new price adjustments applied.", flush=True)

        print("Rebuilding annual figures and daily metrics...", flush=True)
        annual = rebuild_annual_financials(con)
        metrics = rebuild_daily_metrics(con)
        print(f"  {annual} annual rows, {metrics} metric rows.", flush=True)
    finally:
        con.close()


if __name__ == "__main__":
    main()
