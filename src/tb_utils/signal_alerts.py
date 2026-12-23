"""Telegram alert for every new BUY/SELL signal (owner's request, 9 Dec 2026).

Sent once per signal by tb-research-agent after the AI gatekeeper has answered (seconds), so the
message carries the verdict; a signal not answered within a few minutes is announced without one.
Each line says whether any account trades the strategy (``account_strategy_subscription``), so a
shadow signal is never mistaken for an order, and that for a stock the verdict is advisory (only
automatic option spreads require APPROVE). Formatting is
pure; :func:`notify_new_signals` never raises.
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
    """The message for ``signals``.

    Dicts: symbol, strategy_name, action, entry, target, stop, timeframe, reason, and optionally
    ``verdict``: {verdict, confidence, reasoning, degraded} or None when no model has answered.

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
            f"\n{icon} <b>{action} {escape_html(str(s.get('symbol') or '?'))}</b>"
            f" · {escape_html(label)}"
            f" · {escape_html(str(s.get('timeframe') or ''))}\n"
            f"Entry {_px(s.get('entry'))} · Target {_px(s.get('target'))}"
            f" · Stop {_px(s.get('stop'))}\n"
            f"<i>{escape_html(traded)}</i>"
        )
        lines.append(_verdict_line(s, traded=bool(n)))
        reason = str(s.get("reason") or "").strip()
        if reason:
            lines.append(escape_html(reason[:160]))
    if len(rows) > _MAX_LINES:
        lines.append(f"\n… and {len(rows) - _MAX_LINES} more")
    return "\n".join(lines)


SPREAD_STRATEGIES = (
    "index_options_regime",
)  # automatic option spreads: built only on a Gemini APPROVE
_VERDICT_ICON = {"APPROVE": "✅", "REJECT": "❌", "WAIT": "⏸"}


def _verdict_line(s: dict[str, Any], traded: bool) -> str:
    """The AI's answer and its effect: none for a stock order, decisive for an automatic spread."""
    v = s.get("verdict")
    if not v or v.get("degraded") or not v.get("verdict"):
        head = "🤖 AI check: no verdict (not answered in time)"
        verdict = None
    else:
        verdict = str(v["verdict"]).upper()
        conf = v.get("confidence")
        pct = f" {float(conf) * 100:.0f}%" if conf is not None else ""
        head = f"🤖 AI check: {_VERDICT_ICON.get(verdict, '')} {verdict}{pct}"
        why = str(v.get("reasoning") or "").strip()
        if why:
            head += f" — {escape_html(why[:200])}"
    if not traded:
        return head
    if str(s.get("strategy_name")) in SPREAD_STRATEGIES:
        note = "spread will be built" if verdict == "APPROVE" else "no spread without APPROVE"
    else:
        note = "advisory: the stock order is not blocked"
    return f"{head} <i>({note})</i>"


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
        return bool(message) and send_telegram_alert(message, channel=TelegramChannel.TRADES)
    except Exception:  # pylint: disable=broad-exception-caught
        logger.warning("Signal alert not sent", exc_info=True)
        return False
