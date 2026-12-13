"""What a ``trading_order.strategy_id`` tag says about the order (pure).

``trading_order`` has no intent column, so tb-trade-engine tags every exit-type order it writes
(stop, target, square-off, holding exit, panic, spread close) and classifies orders by that tag.
This is the one definition of those tags: the engine's ``execution/order_intent.py`` builds on it,
and tb-collector's attribution monitor uses it to leave exits out (an exit order is written with
``signal_id`` NULL on purpose; the trade it closes carries the signal).
"""

from typing import Optional

from tb_utils.utils.enums import ExitReasonEnum, OrderIntentEnum

STOP_PREFIXES = ("sl_", "monitor_stop")
TARGET_PREFIXES = ("target_",)
SPREAD_PREFIXES = ("close_spread_", "option_strategy")
EXIT_TAGS = frozenset({r.value.lower() for r in ExitReasonEnum} | {"manual_square_off"})
EXIT_SUBSTRINGS = ("close", "square_off", "liquidat")


def tag_intent(strategy_id: Optional[str]) -> Optional[OrderIntentEnum]:
    """STOP / TARGET / SPREAD_LEG / EXIT when the tag alone says so, else None (an entry)."""
    tag = str(strategy_id or "").lower()
    if tag.startswith(STOP_PREFIXES):
        return OrderIntentEnum.STOP
    if tag.startswith(TARGET_PREFIXES):
        return OrderIntentEnum.TARGET
    if tag.startswith(SPREAD_PREFIXES):
        return OrderIntentEnum.SPREAD_LEG
    if tag in EXIT_TAGS or any(s in tag for s in EXIT_SUBSTRINGS):
        return OrderIntentEnum.EXIT
    return None
