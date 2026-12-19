from __future__ import annotations

from dataclasses import dataclass

# The HLD's "Check Past Picks: the exact rules", as one pure function so
# the backtest and (later) the live Check Past Picks button judge a pick
# identically.

TARGET_MULT = 1.10
STOP_MULT = 0.95
WINDOW_DAYS = {"swing": 30, "recovery": 60}


@dataclass(frozen=True)
class Bar:
    open: float
    high: float
    low: float
    close: float


@dataclass(frozen=True)
class Outcome:
    status: str  # win | loss | timeout | open | no_data
    days_taken: int | None
    max_gain_pct: float | None  # biggest high above entry during the walk
    max_drop_pct: float | None  # biggest low below entry during the walk (negative)
    end_return_pct: float | None  # the return actually realised (see label_pick)


def label_pick(entry: float, bars: list[Bar], window: int, stopped_trading: bool = False) -> Outcome:
    """Judge one pick from the trading days after the pick date.

    `bars` are those days, in order. `stopped_trading` says the stock has no
    price at the latest data date (suspended/delisted): a window cut short
    for that reason is `no_data`, not `open`.

    end_return_pct is what a trader following the rules would have made:
    win = +10%, loss = -5% -- except that a day which *opens* below the
    stop fills at that open (a gap-down is worse than -5%) -- and
    time-out = the return at the window's last close.
    """
    target, stop = entry * TARGET_MULT, entry * STOP_MULT
    max_gain = max_drop = 0.0

    for day, bar in enumerate(bars[:window], start=1):
        max_gain = max(max_gain, (bar.high / entry - 1) * 100)
        max_drop = min(max_drop, (bar.low / entry - 1) * 100)
        hit_target, hit_stop = bar.high >= target, bar.low <= stop
        if hit_stop:  # includes "both on the same day": assume the worse case
            fill = min(stop, bar.open)
            return Outcome("loss", day, max_gain, max_drop, (fill / entry - 1) * 100)
        if hit_target:
            return Outcome("win", day, max_gain, max_drop, (TARGET_MULT - 1) * 100)

    if len(bars) >= window:
        return Outcome("timeout", window, max_gain, max_drop, (bars[window - 1].close / entry - 1) * 100)
    if stopped_trading:
        return Outcome("no_data", None, None, None, None)
    return Outcome("open", None, max_gain if bars else None, max_drop if bars else None, None)
