"""Telegram alert for every new BUY/SELL signal, sent once by the signal writer (owner's request, 9 Dec 2026).

One message per writer call (a 5-minute run's signals together), on the ALPHA channel. Each line says whether any
account trades the strategy, read from ``account_strategy_subscription``, so a shadow signal is never mistaken for an
order. WATCH rows and back-dated writes are not announced. Formatting is pure; :func:`notify_new_signals` never
raises: a Telegram or database failure must not stop a signal being written.
"""

import logging
from collections.abc import Sequence
from typing import Any, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from tb_utils.strategy_catalog import get_strategy
from tb_utils.telegram import TelegramChannel, escape_html, send_telegram_alert

logger = logging.getLogger(__name__)

ALERT_ACTIONS = ("BUY", "SELL")
_MAX_LINES = 15  # a long batch is cut, with a count of the rest


def _px(value: Any) -> str:
    return "-" if value in (None, 0) else f"{float(value):,.2f}"


def format_signal_alert(
    signals: Sequence[dict[str, Any]], subscribers: dict[str, int]
) -> Optional[str]:
    """The message for ``signals`` (dicts: symbol, strategy_name, action, entry, target, stop, timeframe, reason).

    ``subscribers`` maps a strategy name to the number of accounts with an enabled subscription.
    None when there is nothing to announce.
    """
    rows = [s for s in signals if str(s.get("action", "")).upper() in ALERT_ACTIONS]
    if not rows:
        return None
    lines = [f"🔔 <b>{len(rows)} new signal{'s' if len(rows) > 1 else ''}</b>"]
    for s in rows[:_MAX_LINES]:
        name = str(s.get("strategy_name") or "")
        info = get_strategy(name)
        label = info.label if info else name
        n = subscribers.get(name, 0)
        traded = (
            f"trades on {n} account{'s' if n > 1 else ''}"
            if n
            else "not traded (no account subscribes)"
        )
        action = str(s["action"]).upper()
        icon = "🟢" if action == "BUY" else "🔴"
        lines.append(
            f"\n{icon} <b>{action} {escape_html(str(s.get('symbol') or '?'))}</b> · {escape_html(label)}"
            f" · {escape_html(str(s.get('timeframe') or ''))}\n"
            f"Entry {_px(s.get('entry'))} · Target {_px(s.get('target'))} · Stop {_px(s.get('stop'))}\n"
            f"<i>{escape_html(traded)}</i>"
        )
        reason = str(s.get("reason") or "").strip()
        if reason:
            lines.append(escape_html(reason[:160]))
    if len(rows) > _MAX_LINES:
        lines.append(f"\n… and {len(rows) - _MAX_LINES} more")
    return "\n".join(lines)


def subscriber_counts(db: Session, names: Sequence[str]) -> dict[str, int]:
    """Enabled subscriptions per strategy name."""
    from tb_utils.models.account_strategy_subscription import (  # pylint: disable=import-outside-toplevel
        AccountStrategySubscription as Sub,
    )

    rows = (
        db.query(Sub.strategy_name, func.count(Sub.id))  # pylint: disable=not-callable
        .filter(Sub.strategy_name.in_(list(set(names))), Sub.is_enabled.is_(True))
        .group_by(Sub.strategy_name)
        .all()
    )
    return {name: int(count) for name, count in rows}


def notify_new_signals(db: Session, signals: Sequence[dict[str, Any]]) -> bool:
    """Send the alert for ``signals``; True when a message went out. Never raises."""
    try:
        rows = [s for s in signals if str(s.get("action", "")).upper() in ALERT_ACTIONS]
        if not rows:
            return False
        message = format_signal_alert(
            rows, subscriber_counts(db, [str(s.get("strategy_name")) for s in rows])
        )
        return bool(message) and send_telegram_alert(message, channel=TelegramChannel.ALPHA)
    except Exception:  # pylint: disable=broad-exception-caught
        logger.warning("Signal alert not sent", exc_info=True)
        return False
