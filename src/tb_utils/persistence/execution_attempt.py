"""The one write path for ``execution_attempt`` rows.

Recording an attempt must never break trading: it writes in its own short session, so a
failure here cannot roll back or poison the caller's transaction, and any error is logged
and swallowed.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from tb_utils.config.db_session import SessionLocal
from tb_utils.models import ExecutionAttempt

logger = logging.getLogger(__name__)

STAGES = frozenset({"GATE", "SIZING", "CLAIM", "BROKER", "STOP", "RECONCILE", "SPREAD", "PANIC"})
OUTCOMES = frozenset({"PLACED", "SKIPPED", "REJECTED", "ERROR"})
REASON_MAX = 1000


def record_execution_attempt(
    *,
    stage: str,
    outcome: str,
    code: str,
    reason: Optional[str] = None,
    signal_id: Optional[int] = None,
    account_id: Optional[int] = None,
    order_id: Optional[int] = None,
    strategy_name: Optional[str] = None,
    symbol: Optional[str] = None,
    side: Optional[str] = None,
    details: Optional[dict[str, Any]] = None,
    session_factory: Any = None,
) -> bool:
    """Append one attempt row. Returns False (and logs) instead of raising."""
    stage, outcome, code = stage.upper(), outcome.upper(), (code or "UNKNOWN").upper()[:40]
    if stage not in STAGES or outcome not in OUTCOMES:
        logger.warning(
            "execution_attempt: unknown stage/outcome %s/%s (code %s)", stage, outcome, code
        )
    try:
        with (session_factory or SessionLocal)() as db:
            db.add(
                ExecutionAttempt(
                    signal_id=signal_id,
                    account_id=account_id,
                    order_id=order_id,
                    strategy_name=(strategy_name or None) and str(strategy_name)[:50],
                    symbol=(symbol or None) and str(symbol)[:60],
                    side=(side or None) and str(side)[:4],
                    stage=stage[:16],
                    outcome=outcome[:10],
                    code=code,
                    reason=(reason or None) and str(reason)[:REASON_MAX],
                    details=details,
                )
            )
            db.commit()
        return True
    except Exception:
        logger.exception(
            "Could not record execution_attempt %s/%s/%s for signal %s account %s",
            stage,
            outcome,
            code,
            signal_id,
            account_id,
        )
        return False
