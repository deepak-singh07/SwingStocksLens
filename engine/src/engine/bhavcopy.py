from __future__ import annotations

import io
from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol

import polars as pl
import requests

# The free "full bhavcopy with delivery" format (sec_bhavdata_full) isn't
# published before this date — verified by probing NSE's archive directly.
# Before it, delivery_pct simply stays NULL for that day (the HLD already
# treats a missing field as "doesn't pass that condition", same as Screener).
DELIVERY_DATA_START = date(2019, 7, 1)

# Equity series we treat as "the stock". Other series on NSE (debt, SGBs,
# ETFs, trade-for-trade 'BE', etc.) aren't part of the query universe.
EQUITY_SERIES = {"EQ"}


class BhavcopyUnavailable(Exception):
    """The bhavcopy file for a trading day isn't available from NSE.

    Could mean: NSE hasn't published it yet (very recent date), or the
    date turns out to actually be a holiday our calendar doesn't know
    about yet. The caller (sync.py) decides which, based on how old the
    date is.
    """


@dataclass(frozen=True)
class PriceRow:
    symbol: str
    date: date
    open: float
    high: float
    low: float
    close: float
    volume: int
    delivery_pct: float | None


class BhavcopyFetcher(Protocol):
    def fetch_prices(self, day: date) -> list[PriceRow]: ...


def _looks_like_csv(text: str) -> bool:
    first_line = text.splitlines()[0] if text else ""
    return not first_line.strip().lower().startswith("<!doctype")


def parse_price_csv(text: str, day: date) -> pl.DataFrame:
    """Normalizes either NSE bhavcopy format into symbol/open/high/low/close/volume.

    NSE switched formats on 2024-07-08 ("UDiff"); jugaad_data's bhavcopy_raw
    already picks whichever is available for `day`, so both must be handled.
    """
    if not _looks_like_csv(text):
        raise BhavcopyUnavailable(f"No bhavcopy file for {day}")

    header = text.splitlines()[0]
    df = pl.read_csv(io.StringIO(text))
    df.columns = [c.strip() for c in df.columns]

    if header.startswith("TradDt"):
        df = df.filter((pl.col("Sgmt") == "CM") & (pl.col("SctySrs").str.strip_chars() == "EQ"))
        df = df.select(
            pl.col("TckrSymb").str.strip_chars().alias("symbol"),
            pl.col("OpnPric").alias("open"),
            pl.col("HghPric").alias("high"),
            pl.col("LwPric").alias("low"),
            pl.col("ClsPric").alias("close"),
            pl.col("TtlTradgVol").cast(pl.Int64).alias("volume"),
        )
    else:
        df = df.filter(pl.col("SERIES").str.strip_chars() == "EQ")
        df = df.select(
            pl.col("SYMBOL").str.strip_chars().alias("symbol"),
            pl.col("OPEN").alias("open"),
            pl.col("HIGH").alias("high"),
            pl.col("LOW").alias("low"),
            pl.col("CLOSE").alias("close"),
            pl.col("TOTTRDQTY").cast(pl.Int64).alias("volume"),
        )
    return df.with_columns(pl.lit(day).alias("date"))


def parse_delivery_csv(text: str) -> pl.DataFrame | None:
    """Returns symbol/delivery_pct for a day, or None if NSE doesn't have
    this format for that date (older than DELIVERY_DATA_START)."""
    if not _looks_like_csv(text):
        return None
    df = pl.read_csv(io.StringIO(text))
    df.columns = [c.strip() for c in df.columns]
    df = df.filter(pl.col("SERIES").str.strip_chars() == "EQ")
    return df.select(
        pl.col("SYMBOL").str.strip_chars().alias("symbol"),
        pl.col("DELIV_PER").cast(pl.Utf8).str.strip_chars().cast(pl.Float64, strict=False).alias("delivery_pct"),
    )


class NSEBhavcopyFetcher:
    """Real fetcher, backed by jugaad_data's NSE archive client."""

    def __init__(self, with_delivery: bool = True):
        from jugaad_data.nse import NSEArchives

        self._archives = NSEArchives()
        # The delivery file is a second download per day. The history backfill
        # skips it: delivery % is a nice-to-have no query uses, and it
        # roughly halves the time per day.
        self._with_delivery = with_delivery

    def fetch_prices(self, day: date) -> list[PriceRow]:
        try:
            price_text = self._archives.bhavcopy_raw(day)
        except requests.HTTPError as e:
            # For a day with no file (a holiday) NSE sometimes answers 404
            # instead of an empty page; either way there is no data for it.
            if e.response is not None and e.response.status_code == 404:
                raise BhavcopyUnavailable(f"No bhavcopy file for {day}") from e
            raise
        prices = parse_price_csv(price_text, day)

        delivery_by_symbol: dict[str, float] = {}
        if self._with_delivery and day >= DELIVERY_DATA_START:
            try:
                delivery_text = self._archives.full_bhavcopy_raw(day)
                delivery_df = parse_delivery_csv(delivery_text)
                if delivery_df is not None:
                    delivery_by_symbol = dict(
                        zip(delivery_df["symbol"].to_list(), delivery_df["delivery_pct"].to_list())
                    )
            except Exception:
                pass  # delivery % is a nice-to-have; price data must not fail because of it

        return [
            PriceRow(
                symbol=row["symbol"],
                date=day,
                open=row["open"],
                high=row["high"],
                low=row["low"],
                close=row["close"],
                volume=row["volume"],
                delivery_pct=delivery_by_symbol.get(row["symbol"]),
            )
            for row in prices.iter_rows(named=True)
        ]
