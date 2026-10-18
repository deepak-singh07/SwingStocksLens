from __future__ import annotations

from .features import Features
from .signals import SIGNALS

# The code-only ranking the backtest tests (Plan: "features, floor signals,
# similar cases"). Similar cases don't exist yet (no past picks), so this
# is features + signals + multi-query hits. The weights are fixed here, a
# priori, and are NOT tuned on backtest results -- tuning on the test years
# is one of the Plan's named traps.

MULTI_QUERY_BONUS = 2.0
SIGNAL_BONUS = 1.0
WARNING_PENALTY = 2.0
STRENGTH_DIVISOR = 10.0  # 3-month return of 20% adds 2 points


def code_score(features: Features, signals: list[str], queries_passed: int) -> float:
    score = MULTI_QUERY_BONUS * (queries_passed - 1)
    for name in signals:
        if name == "MULTI_QUERY_HIT":
            continue  # already counted above
        score += -WARNING_PENALTY if SIGNALS[name].warning else SIGNAL_BONUS
    strength = features.get("return_3m_pct")
    if strength is None:
        strength = features.get("return_1m_pct")
    return score + (strength or 0.0) / STRENGTH_DIVISOR
