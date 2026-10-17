from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol

import requests

from .xbrl import extract_fact

# nsearchives.nseindia.com (where the actual XBRL files live) rejects
# requests carrying NSELive's www.nseindia.com-tuned headers (X-Requested-With
# etc.) with a 403 -- verified directly. A plain requests call with just a
# User-Agent works, so XBRL downloads use their own session, not live.s.
_ARCHIVE_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}

# SEBI's quarterly disclosure rules only require the full balance sheet
# (Equity, Borrowings) in the half-year (Sep) and year-end (Mar) filings --
# Q1/Q3 filings are P&L + EPS only. Verified against real TCS (Sep, has
# balance sheet), INFY and RELIANCE (Jun, doesn't) filings. So equity,
# borrowings and shares_outstanding below are often None, by design -- not
# a parsing failure.


@dataclass(frozen=True)
class FinancialResult:
    symbol: str
    quarter_end: date
    announced_date: date
    consolidated: bool
    sales: float | None
    operating_profit: float | None  # profit before tax + finance costs, an EBIT approximation
    net_profit: float | None
    eps: float | None
    equity: float | None
    borrowings: float | None
    shares_outstanding: int | None


def parse_financial_result(
    xml_text: str, symbol: str, quarter_end: date, announced_date: date, consolidated: bool
) -> FinancialResult:
    sales = extract_fact(xml_text, "RevenueFromOperations", "OneD")

    profit_before_tax = extract_fact(xml_text, "ProfitBeforeTax", "OneD")
    finance_costs = extract_fact(xml_text, "FinanceCosts", "OneD") or 0.0
    operating_profit = profit_before_tax + finance_costs if profit_before_tax is not None else None

    # Owners'-share profit when a company has non-controlling interests;
    # falls back to the total period profit when that split isn't reported.
    net_profit = extract_fact(xml_text, "ProfitOrLossAttributableToOwnersOfParent", "OneD")
    if net_profit is None:
        net_profit = extract_fact(xml_text, "ProfitLossForPeriod", "OneD")

    eps = extract_fact(xml_text, "BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations", "OneD")

    equity = extract_fact(xml_text, "Equity", "OneI")

    borrowings_current = extract_fact(xml_text, "BorrowingsCurrent", "OneI")
    borrowings_noncurrent = extract_fact(xml_text, "BorrowingsNoncurrent", "OneI")
    borrowings = None
    if borrowings_current is not None or borrowings_noncurrent is not None:
        borrowings = (borrowings_current or 0.0) + (borrowings_noncurrent or 0.0)

    # Different filers' XBRL tools tag share capital differently (verified:
    # TCS uses EquityShareCapital, INFY/RELIANCE use PaidUpValueOfEquityShareCapital).
    share_capital = extract_fact(xml_text, "EquityShareCapital", "OneI")
    if share_capital is None:
        share_capital = extract_fact(xml_text, "PaidUpValueOfEquityShareCapital", "OneI")
    if share_capital is None:
        share_capital = extract_fact(xml_text, "PaidUpValueOfEquityShareCapital", "OneD")

    face_value = extract_fact(xml_text, "FaceValueOfEquityShareCapital", "OneI")
    if face_value is None:
        face_value = extract_fact(xml_text, "FaceValueOfEquityShareCapital", "OneD")

    shares_outstanding = round(share_capital / face_value) if share_capital and face_value else None

    return FinancialResult(
        symbol=symbol,
        quarter_end=quarter_end,
        announced_date=announced_date,
        consolidated=consolidated,
        sales=sales,
        operating_profit=operating_profit,
        net_profit=net_profit,
        eps=eps,
        equity=equity,
        borrowings=borrowings,
        shares_outstanding=shares_outstanding,
    )


class FinancialResultsFetcher(Protocol):
    def fetch(self, from_date: date, to_date: date) -> list[FinancialResult]: ...


class NSEFinancialResultsFetcher:
    """Lists every SEBI 'Integrated Filing - Financials' filed by any NSE
    company in a date range, and parses each one's XBRL. Prefers the
    consolidated figures over standalone when a company files both for
    the same quarter (the usual convention for group-level ratios).

    Downloads one XBRL file per filing, so a wide date range (e.g. a
    multi-year backfill) means a correspondingly large number of
    requests -- fine for the incremental daily case, slow for backfills,
    same tradeoff Phase 1 accepted for bhavcopy history.
    """

    def __init__(self, page_size: int = 100):
        self._page_size = page_size
        self._archive_session = requests.Session()
        self._archive_session.headers.update(_ARCHIVE_HEADERS)

    def fetch(self, from_date: date, to_date: date) -> list[FinancialResult]:
        from jugaad_data.nse import NSELive

        live = NSELive()
        by_symbol_quarter: dict[tuple[str, date], FinancialResult] = {}

        page = 1
        while True:
            response = live.corporate_integrated_filing(
                index="equities",
                from_date=from_date,
                to_date=to_date,
                page=page,
                size=self._page_size,
            )
            rows = response.get("data", [])
            if not rows:
                break

            for row in rows:
                try:
                    quarter_end = datetime.strptime(row["qe_Date"], "%d-%b-%Y").date()
                    announced_date = datetime.strptime(row["broadcast_Date"].split()[0], "%d-%b-%Y").date()
                except (KeyError, ValueError, TypeError, AttributeError):
                    continue  # a row with a missing/malformed date shouldn't abort the whole fetch
                symbol = row.get("symbol")
                if not symbol:
                    continue
                consolidated = row.get("consolidated") == "Consolidated"
                key = (symbol, quarter_end)

                existing = by_symbol_quarter.get(key)
                if existing is not None and existing.consolidated and not consolidated:
                    continue  # already have the consolidated figure for this quarter

                xml_response = self._archive_session.get(row["xbrl"], timeout=live.time_out)
                xml_response.raise_for_status()
                by_symbol_quarter[key] = parse_financial_result(
                    xml_response.text, symbol, quarter_end, announced_date, consolidated
                )

            if len(rows) < self._page_size:
                break
            page += 1

        return list(by_symbol_quarter.values())
