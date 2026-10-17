from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol


@dataclass(frozen=True)
class ShareholdingRecord:
    symbol: str
    quarter_end: date
    filed_date: date
    promoter_pct: float | None
    pledged_pct: float | None  # always None -- no free source found for this field yet


def _to_float(value) -> float | None:
    if value in (None, "", "-"):
        return None
    try:
        return float(value)
    except ValueError:
        return None


class ShareholdingFetcher(Protocol):
    def fetch(self, from_date: date, to_date: date) -> list[ShareholdingRecord]: ...


class NSEShareholdingFetcher:
    """Lists every shareholding-pattern filing in a date range, across all
    NSE companies, from NSE's own JSON summary (no XBRL parsing needed for
    promoter %). Pledged % isn't in this summary and the full XBRL that
    might have it wasn't checked -- left as a documented gap, not guessed.
    """

    def fetch(self, from_date: date, to_date: date) -> list[ShareholdingRecord]:
        from jugaad_data.nse import NSELive

        live = NSELive()
        url = live.base_url + "/corporate-share-holdings-master"
        params = {
            "index": "equities",
            "from_date": from_date.strftime("%d-%m-%Y"),
            "to_date": to_date.strftime("%d-%m-%Y"),
        }
        response = live.s.get(url, params=params, timeout=live.time_out)
        response.raise_for_status()

        records = []
        for row in response.json():
            symbol = row.get("symbol")
            if not symbol:
                continue
            try:
                quarter_end = datetime.strptime(row["date"], "%d-%b-%Y").date()
                filed_date = datetime.strptime(row["broadcastDate"].split()[0], "%d-%b-%Y").date()
            except (KeyError, ValueError, TypeError, AttributeError):
                continue  # a row with a missing/malformed date shouldn't abort the whole fetch
            records.append(
                ShareholdingRecord(
                    symbol=symbol,
                    quarter_end=quarter_end,
                    filed_date=filed_date,
                    promoter_pct=_to_float(row.get("pr_and_prgrp")),
                    pledged_pct=None,
                )
            )
        return records
