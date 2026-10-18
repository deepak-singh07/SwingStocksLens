from __future__ import annotations

from dataclasses import dataclass

from .features import Features

# The Plan's floor-signal table. Each rule fires only on measured values;
# if any input it needs is None the signal stays off -- never fires on a
# guess. Thresholds marked "approximate" in the Plan are fixed here, in one
# place, so they can be tuned (on the walk-forward split) without hunting.


@dataclass(frozen=True)
class Signal:
    name: str
    modes: frozenset[str]
    warning: bool
    inputs: tuple[str, ...]  # feature names that justify it, for evidence ids


def _g(f: Features, name: str) -> float | None:
    return f.get(name)


def _stage2_breakout(f: Features, hits: int) -> bool:
    return (
        _g(f, "close_above_prior_20d_high") == 1.0
        and (_g(f, "breakout_volume_ratio") or 0) > 1.5
        and (_g(f, "price_vs_sma_50_pct") or 0) > 0
        and (_g(f, "price_vs_sma_200_pct") or 0) > 0
        and _g(f, "sma_50_rising") == 1.0
        and _g(f, "sma_200_rising") == 1.0
    )


def _near_ath(f: Features, hits: int) -> bool:
    down = _g(f, "down_from_ath_pct")
    return down is not None and down <= 5


def _earnings_acceleration(f: Features, hits: int) -> bool:
    q1, q2, q3 = (_g(f, f"profit_yoy_pct_q{i}") for i in (1, 2, 3))
    return None not in (q1, q2, q3) and q1 < q2 < q3


def _multi_query_hit(f: Features, hits: int) -> bool:
    return hits >= 2


def _below_200dma(f: Features, hits: int) -> bool:
    below = _g(f, "price_vs_sma_200_pct")
    return below is not None and below < 0 and _g(f, "sma_200_rising") == 0.0


def _market_wide_drawdown(f: Features, hits: int) -> bool:
    # "In line with" = within 10 points of both the Nifty's and the
    # sector's own fall from their 52-week highs. Needs both to be known.
    stock = _g(f, "down_from_52w_high_pct")
    nifty = _g(f, "nifty_down_from_52w_high_pct")
    sector = _g(f, "sector_down_from_52w_high_pct")
    if None in (stock, nifty, sector):
        return False
    return abs(stock - nifty) <= 10 and abs(stock - sector) <= 10


def _promoter_selling_or_pledge(f: Features, hits: int) -> bool:
    sold = _g(f, "promoter_pct_change")
    pledged = _g(f, "pledged_pct_change")
    return (sold is not None and sold < 0) or (pledged is not None and pledged > 0)


def _corporate_action(f: Features, hits: int) -> bool:
    days = _g(f, "days_since_corporate_action")
    return days is not None and days <= 10


_BOTH, _MOMENTUM, _RECOVERY = frozenset({"swing", "recovery"}), frozenset({"swing"}), frozenset({"recovery"})

_RULES = [
    (Signal("STAGE2_BREAKOUT", _MOMENTUM, False,
            ("close_above_prior_20d_high", "breakout_volume_ratio", "price_vs_sma_50_pct",
             "price_vs_sma_200_pct", "sma_50_rising", "sma_200_rising")), _stage2_breakout),
    (Signal("NEAR_ATH", _MOMENTUM, False, ("down_from_ath_pct",)), _near_ath),
    (Signal("EARNINGS_ACCELERATION", _BOTH, False,
            ("profit_yoy_pct_q1", "profit_yoy_pct_q2", "profit_yoy_pct_q3")), _earnings_acceleration),
    (Signal("MULTI_QUERY_HIT", _BOTH, False, ()), _multi_query_hit),
    (Signal("BELOW_200DMA", _BOTH, True, ("price_vs_sma_200_pct", "sma_200_rising")), _below_200dma),
    (Signal("MARKET_WIDE_DRAWDOWN", _RECOVERY, False,
            ("down_from_52w_high_pct", "nifty_down_from_52w_high_pct", "sector_down_from_52w_high_pct")),
     _market_wide_drawdown),
    (Signal("PROMOTER_SELLING_OR_PLEDGE", _BOTH, True, ("promoter_pct_change", "pledged_pct_change")),
     _promoter_selling_or_pledge),
    (Signal("CORPORATE_ACTION", _BOTH, False, ("days_since_corporate_action",)), _corporate_action),
]

SIGNALS = {s.name: s for s, _ in _RULES}


def evaluate_signals(features: Features, mode: str, queries_passed: int = 1) -> list[str]:
    """Names of the signals that fire for one stock, for `mode` ('swing' or
    'recovery'). `queries_passed` is how many of the mode's queries it hit."""
    if not features:
        return []
    return [s.name for s, rule in _RULES if mode in s.modes and rule(features, queries_passed)]
