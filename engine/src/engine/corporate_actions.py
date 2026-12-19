from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol

import duckdb

# "Bonus N:M" = N new shares for every M held. Pre-ex-date prices get
# multiplied by M/(N+M) so they're comparable to the post-bonus share count.
_BONUS_RE = re.compile(r"Bonus\s*[-:]?\s*(\d+)\s*:\s*(\d+)", re.IGNORECASE)

# Covers both a split ("From Rs 10/- Per Share To Rs 2/- Per Share", face
# value shrinks, share count grows) and a consolidation/reverse-split (face
# value grows, share count shrinks) with the same formula: pre-ex-date
# prices get multiplied by new_face/old_face.
_FACE_VALUE_RE = re.compile(
    r"From\s+R[se]\.?\s*(\d+(?:\.\d+)?)\s*/?-?\s*Per\s+Share\s+To\s+R[se]\.?\s*(\d+(?:\.\d+)?)",
    re.IGNORECASE,
)

_DIVIDEND_RE = re.compile(
    r"Dividend\s*[-:]?\s*R[se]\.?\s*(\d+(?:\.\d+)?)\s*Per\s+Share",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class CorporateAction:
    symbol: str
    ex_date: date
    type: str  # 'split' | 'bonus' | 'consolidation' | 'dividend' | 'other'
    ratio_or_amount: float | None  # price_factor for split/bonus/consolidation; per-share amount for dividend
    raw_subject: str


def parse_action(symbol: str, ex_date: date, subject: str) -> CorporateAction:
    """Compatibility helper for subjects that describe one corporate action."""
    return parse_actions(symbol, ex_date, subject)[0]


def parse_actions(symbol: str, ex_date: date, subject: str) -> list[CorporateAction]:
    """Parse each independently-described action in an NSE subject."""
    actions = []
    bonus_match = _BONUS_RE.search(subject)
    if bonus_match:
        new_shares, held_shares = (int(g) for g in bonus_match.groups())
        factor = held_shares / (new_shares + held_shares)
        actions.append(CorporateAction(symbol, ex_date, "bonus", factor, subject))

    face_value_match = _FACE_VALUE_RE.search(subject)
    if face_value_match:
        old_face, new_face = (float(g) for g in face_value_match.groups())
        factor = new_face / old_face
        action_type = "split" if new_face < old_face else "consolidation"
        actions.append(CorporateAction(symbol, ex_date, action_type, factor, subject))

    dividend_match = _DIVIDEND_RE.search(subject)
    if dividend_match or "dividend" in subject.lower():
        amount = float(dividend_match.group(1)) if dividend_match else None
        actions.append(CorporateAction(symbol, ex_date, "dividend", amount, subject))

    if not actions:
        actions.append(CorporateAction(symbol, ex_date, "other", None, subject))
    return actions


class CorporateActionsFetcher(Protocol):
    def fetch(self, from_date: date, to_date: date) -> list[CorporateAction]: ...


class NSECorporateActionsFetcher:
    """Real fetcher, using NSE's public corporate-actions API."""

    def __init__(self):
        from jugaad_data.nse import NSELive

        self._live = NSELive()
        self._live.s.headers.pop("Host", None)
        self._live.s.headers["Referer"] = "https://www.nseindia.com/get-quotes/equity?symbol=SBIN"
        # NSE's API requires a session cookie; warm the session before API calls.
        response = self._live.s.get("https://www.nseindia.com/", timeout=self._live.time_out)
        response.raise_for_status()

    def fetch(self, from_date: date, to_date: date) -> list[CorporateAction]:
        url = (
            "https://www.nseindia.com/api/corporates-corporateActions"
            f"?index=equities&from_date={from_date.strftime('%d-%m-%Y')}"
            f"&to_date={to_date.strftime('%d-%m-%Y')}"
        )
        response = self._live.s.get(url, timeout=self._live.time_out)
        response.raise_for_status()
        rows = response.json()
        actions = []
        for row in rows:
            if row.get("series") != "EQ" or not row.get("symbol"):
                continue
            try:
                ex_date = datetime.strptime(row["exDate"], "%d-%b-%Y").date()
            except (KeyError, ValueError):
                continue
            actions.extend(parse_actions(row["symbol"], ex_date, row.get("subject") or ""))
        return actions


def apply_adjustments(con: duckdb.DuckDBPyConnection, actions: list[CorporateAction]) -> int:
    """Rescales every price before `ex_date` for split/bonus/consolidation
    actions, so moving averages and all-time highs stay correct across the
    corporate action (see HLD "Split and bonus adjustment, with an example").
    Dividends and unparsed ('other') actions are stored but never rescale
    anything. Returns how many actions were newly applied.
    """
    applied_count = 0
    for action in actions:
        con.execute(
            """
            INSERT INTO corporate_actions (symbol, ex_date, type, ratio_or_amount, raw_subject, applied)
            VALUES (?, ?, ?, ?, ?, FALSE)
            ON CONFLICT (symbol, ex_date, type) DO NOTHING
            """,
            [action.symbol, action.ex_date, action.type, action.ratio_or_amount, action.raw_subject],
        )

        if action.type not in ("split", "bonus", "consolidation"):
            continue

        already_applied = con.execute(
            "SELECT applied FROM corporate_actions WHERE symbol = ? AND ex_date = ? AND type = ?",
            [action.symbol, action.ex_date, action.type],
        ).fetchone()
        if already_applied is None or already_applied[0]:
            continue

        con.execute(
            """
            UPDATE daily_prices
            SET open = open * ?, high = high * ?, low = low * ?, close = close * ?,
                volume = CAST(volume / ? AS BIGINT),
                adj_factor = adj_factor * ?
            WHERE symbol = ? AND date < ?
            """,
            [
                action.ratio_or_amount,
                action.ratio_or_amount,
                action.ratio_or_amount,
                action.ratio_or_amount,
                action.ratio_or_amount,
                action.ratio_or_amount,
                action.symbol,
                action.ex_date,
            ],
        )
        con.execute(
            "UPDATE corporate_actions SET applied = TRUE WHERE symbol = ? AND ex_date = ? AND type = ?",
            [action.symbol, action.ex_date, action.type],
        )
        applied_count += 1
    return applied_count
