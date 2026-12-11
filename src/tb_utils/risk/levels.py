"""ATR and the default stop / target for an equity entry — pure, shared by tb-backend and tb-trade-engine.

The trade engine's sizer stops a trade ``ATR_STOP_MULTIPLIER`` x ATR(14) from the entry when its signal brings no usable
stop, and puts the target ``DEFAULT_REWARD_RISK`` times that distance away. A portal trade entered without levels gets
the same numbers from the backend, so the signal it writes shows the levels the engine will trade.
"""

from collections.abc import Sequence
from typing import Optional

from .regime_rules import ATR_STOP_MULTIPLIER

ATR_WINDOW = 14
DEFAULT_REWARD_RISK = 2.0


def average_true_range(
    highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], window: int = ATR_WINDOW
) -> float:
    """Simple-average ATR of the last ``window`` true ranges, oldest bar first; 0.0 with fewer bars than ``window``.

    The first bar's true range is its high - low (no previous close), as a pandas rolling mean computes it.
    """
    n = min(len(highs), len(lows), len(closes))
    if n < window:
        return 0.0
    ranges: list[float] = []
    for i in range(n):
        span = highs[i] - lows[i]
        if i == 0:
            ranges.append(span)
            continue
        prev = closes[i - 1]
        ranges.append(max(span, abs(highs[i] - prev), abs(lows[i] - prev)))
    last = ranges[-window:]
    return float(sum(last) / window)


def default_levels(
    entry: float,
    is_buy: bool,
    atr: float,
    stop_multiple: float = ATR_STOP_MULTIPLIER,
    reward_risk: float = DEFAULT_REWARD_RISK,
) -> Optional[tuple[float, float]]:
    """(stop, target) for an entry with no levels of its own, or None when there is no price or ATR."""
    if entry <= 0 or atr <= 0:
        return None
    distance = atr * stop_multiple
    if is_buy:
        return round(entry - distance, 2), round(entry + distance * reward_risk, 2)
    return round(entry + distance, 2), round(entry - distance * reward_risk, 2)
