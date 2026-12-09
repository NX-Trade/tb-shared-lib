"""Persistence layer for TradingSignal records."""

# stdlib
import datetime as dt
import logging
from typing import Any, Optional

# third-party
from sqlalchemy.orm import Session

# internal
from tb_utils.models import TradingSignal
from tb_utils.models.signal import SignalCandidate
from tb_utils.redis import get_redis
from tb_utils.signal_alerts import notify_new_signals
from tb_utils.time import IST, now_ist, sql_ist_day_range
from tb_utils.utils import get_instrument_map, resolve_instrument_id
from tb_utils.utils.enums import InstrumentTypeEnum, SignalActionEnum, StrategyClusterEnum

logger = logging.getLogger(__name__)

SIGNALS_CACHE_VERSION_KEY = "signals:cache:version"
SIGNALS_CACHE_TTL_SECONDS = 6 * 3600


def bump_signals_cache_version(written: int = 1) -> None:
    """Increment the shared signals cache version in Redis so backend polls refresh immediately."""
    if written <= 0:
        return
    try:
        client = get_redis()
        client.incr(SIGNALS_CACHE_VERSION_KEY)
        client.expire(SIGNALS_CACHE_VERSION_KEY, SIGNALS_CACHE_TTL_SECONDS)
    except Exception:  # pylint: disable=broad-exception-caught
        logger.debug("Could not bump signals cache version in Redis.", exc_info=True)


def positive_price(val: Any) -> Optional[float]:
    """Validate and return positive float, or None."""
    if val is None:
        return None
    try:
        f = float(val)
        return f if f > 0 else None
    except (ValueError, TypeError):
        return None


def resolve_levels(
    action_val: str, entry_px: float, target_px: float, sl_px: float, dynamic_exit: bool = False
) -> tuple[float, float]:
    """The target and stop to store, filling what a signal left empty.

    The table cannot hold an empty target, so a missing one used to be filled with entry +/- 2 % and
    a missing stop with entry +/- 1.5 %. For most strategies that is a harmless default. For one
    that exits dynamically (``dynamic_exit``, as STC does) it is not: the invented target was
    shown, scored and armed as if it were a plan. Such a signal keeps its target at 0, meaning
    none. A missing
    stop is still filled, since every signal needs one.
    """
    if target_px <= 0 and not dynamic_exit:
        if action_val == SignalActionEnum.BUY.value:
            target_px = entry_px * 1.02
        elif action_val in (SignalActionEnum.EXIT.value, SignalActionEnum.SELL.value):
            target_px = entry_px * 0.98
        else:
            target_px = entry_px  # WATCH: no levels, the entry is its reference price
    if sl_px <= 0:
        if action_val == SignalActionEnum.BUY.value:
            sl_px = entry_px * 0.985
        elif action_val in (SignalActionEnum.EXIT.value, SignalActionEnum.SELL.value):
            sl_px = entry_px * 1.015
        else:
            sl_px = entry_px
    return max(target_px, 0.0), sl_px


def persist_approved_signals(  # pylint: disable=too-many-locals
    db: Session,
    approved_signals: list[dict[str, Any] | SignalCandidate],
    source: str,
    as_of: dt.date,
    default_instrument_type: InstrumentTypeEnum = InstrumentTypeEnum.STK,
    strategy_cluster: Optional[StrategyClusterEnum | str] = None,
    notify: bool = True,
) -> int:
    """Persist ensemble-approved signal candidates into the ``trading_signal`` DB table.

    Deduplicates candidates so that re-runs on the same trade date do not insert duplicate
    records for the same instrument, strategy_name, and action.

    Args:
        db: Active SQLAlchemy database session.
        approved_signals: Signal dicts or SignalCandidate instances approved by EnsembleGate.
        source: Scanner source identifier (e.g. "delivery_scanner", "fno_scanner").
        as_of: Trade date of the scan.
        default_instrument_type: Fallback instrument type if not specified in candidate.
        strategy_cluster: High-level classification cluster.
        notify: Send the Telegram alert for today's new BUY/SELL rows (``tb_utils.signal_alerts``).

    Returns:
        int: Count of TradingSignal records persisted.
    """
    if not approved_signals:
        return 0

    inst_map = get_instrument_map(db)

    # Load existing signal keys for this trade date to avoid inserting duplicates
    existing_records = (
        db.query(TradingSignal.instrument_id, TradingSignal.strategy_name, TradingSignal.action)
        .filter(sql_ist_day_range(TradingSignal.created_at, as_of))
        .all()
    )
    existing_keys = {
        (
            row.instrument_id,
            row.strategy_name,
            row.action.value if hasattr(row.action, "value") else str(row.action),
        )
        for row in existing_records
    }

    written = 0
    rejected = 0
    announced: list[dict[str, Any]] = []

    for item in approved_signals:
        s = item.to_dict() if isinstance(item, SignalCandidate) else item
        sym = s["symbol"]
        inst_id = resolve_instrument_id(sym, inst_map)

        strategy_name = s.get("strategy_name", f"{source}_signal")
        action_val = (
            s["action"].value
            if isinstance(s["action"], SignalActionEnum)
            else str(s["action"]).upper()
        )

        key = (inst_id, strategy_name, action_val)
        if key in existing_keys:
            logger.info(
                "Skipping duplicate signal for %s (strategy=%s, action=%s) on %s.",
                sym,
                strategy_name,
                action_val,
                as_of,
            )
            continue

        entry_px = positive_price(s.get("entry_price"))
        if entry_px is None:
            logger.warning(
                "Rejecting %s %s signal (strategy=%s): missing or non-positive entry_price=%r",
                action_val,
                sym,
                strategy_name,
                s.get("entry_price"),
            )
            rejected += 1
            continue

        target_px, sl_px = resolve_levels(
            action_val,
            entry_px,
            float(s.get("target_price") or 0.0),
            float(s.get("stop_loss") or 0.0),
            dynamic_exit=bool(s.get("dynamic_exit")),
        )

        inst_type_val = s.get("instrument_type")
        if isinstance(inst_type_val, InstrumentTypeEnum):
            inst_type_val = inst_type_val.value
        elif not inst_type_val:
            inst_type_val = default_instrument_type.value

        timeframe_val = s.get("timeframe", "SWING")
        if hasattr(timeframe_val, "value"):
            timeframe_val = timeframe_val.value

        cluster_val = s.get("strategy_cluster") or strategy_cluster
        if hasattr(cluster_val, "value"):
            cluster_val = cluster_val.value
        elif not cluster_val:
            src_lower = (source or "").lower()
            strat_lower = (strategy_name or "").lower()
            if "stc" in src_lower or "stc" in strat_lower:
                cluster_val = StrategyClusterEnum.SHORT_TERM_CLUSTER.value
            else:
                cluster_val = StrategyClusterEnum.RESEARCH_CONFLUENCE.value
        elif isinstance(cluster_val, str):
            cluster_val = cluster_val.upper()

        created_ts = (
            dt.datetime.combine(as_of, dt.time(15, 45), tzinfo=IST)
            if as_of < now_ist().date()
            else None
        )

        record = TradingSignal(
            instrument_id=inst_id,
            strategy_name=strategy_name,
            strategy_cluster=cluster_val,
            instrument_type=inst_type_val,
            strategy_type=s.get("strategy_type", "scanner"),
            strike_price=s.get("strike_price"),
            expiry_date=s.get("expiry_date"),
            action=action_val,
            timeframe=timeframe_val,
            entry_price=round(entry_px, 2),
            target_price=round(target_px, 2),
            stop_loss=round(sl_px, 2),
            confidence=float(s["confidence"]),
            reason=str(s.get("reason", "")),
            indicators={"symbol": sym, **s.get("indicators", {})},
            metadata_={
                "source": source,
                "trade_date": str(as_of),
                **s.get("metadata", {}),
            },
            is_executed=False,
            **({"created_at": created_ts} if created_ts is not None else {}),
        )
        db.add(record)
        existing_keys.add(key)
        written += 1
        if created_ts is None:  # today's signal, not a back-dated write
            announced.append(
                {
                    "symbol": sym,
                    "strategy_name": strategy_name,
                    "action": action_val,
                    "timeframe": timeframe_val,
                    "entry": record.entry_price,
                    "target": record.target_price,
                    "stop": record.stop_loss,
                    "reason": record.reason,
                }
            )

    db.commit()
    bump_signals_cache_version(written)
    if notify and announced:
        notify_new_signals(db, announced)
    logger.info(
        "Persisted %d signals for %s on %s (rejected=%d, duplicate=%d).",
        written,
        source,
        as_of,
        rejected,
        len(approved_signals) - written - rejected,
    )
    return written


__all__ = [
    "SIGNALS_CACHE_TTL_SECONDS",
    "SIGNALS_CACHE_VERSION_KEY",
    "bump_signals_cache_version",
    "persist_approved_signals",
    "positive_price",
]
