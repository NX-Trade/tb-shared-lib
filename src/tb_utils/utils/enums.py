from enum import Enum, IntEnum, StrEnum


class SourceEnum(IntEnum):
    NSE = 1
    IB = 2
    ICICI = 3
    SENSIBULL = 4
    # Upstox candles are adjusted for splits and bonuses, unlike NSE's raw
    # prices — RELIANCE closes 2655.70 then 1334.35 across its 2024 1:1 bonus
    # ex-date in the NSE series. Recording the source makes the price basis of
    # any row an explicit, queryable fact rather than an assumption.
    UPSTOX = 5


class DateFormatEnum(Enum):
    TB_DATE = "%d-%m-%Y"  # 21-01-2021
    NSE_DATE = "%d-%b-%Y"
    FULL_TS = "%d-%b-%Y %H:%M:%S"
    FULL_TS_TZ = "%Y-%m-%dT%H:%M:%S.%fZ"


class TaskLogStatusEnum(IntEnum):
    PENDING = 0
    STARTED = 1
    SUCCESS = 2
    FAILED = 3
    RETRY = 4


class BrokerNameEnum(StrEnum):
    ANGELONE = "ANGELONE"
    IB = "IB"
    ICICI = "ICICI"
    MOTILAL_OSWAL = "MOTILAL_OSWAL"
    PAPER = "PAPER"
    UPSTOX = "UPSTOX"


class ExitReasonEnum(StrEnum):
    STOP_LOSS = "STOP_LOSS"
    TARGET = "TARGET"
    PARTIAL_TARGET = "PARTIAL_TARGET"
    DAILY_PROFIT_CAP = "DAILY_PROFIT_CAP"
    TIME_BARRIER = "TIME_BARRIER"
    TRAILING_STOP = "TRAILING_STOP"
    BROKER_STOP_LOSS = "BROKER_STOP_LOSS"
    LIQUIDATION = "LIQUIDATION"
    MANUAL = "MANUAL"
    AUTO_SQUARE_OFF = "AUTO_SQUARE_OFF"
    # A strategy-specific trend exit (e.g. STC's EMA21 cross / EFI sign flip),
    # evaluated by the strategy's own scan task rather than a fixed price level.
    DYNAMIC_EXIT = "DYNAMIC_EXIT"


class SignalExecutionStatusEnum(StrEnum):
    """Why a trading_signal left the pending execution queue.

    Written by tb-trade-engine to ``trading_signal.metadata["execution"]["status"]``
    and read by tb-backend / tb-ui, so a risk rejection or a skip is never
    mistaken for a real fill.
    """

    EXECUTED = "EXECUTED"
    EXECUTION_FAILED = "EXECUTION_FAILED"
    SKIPPED_DUPLICATE = "SKIPPED_DUPLICATE"
    SKIPPED_NO_SYMBOL = "SKIPPED_NO_SYMBOL"
    SKIPPED_NO_PRICE = "SKIPPED_NO_PRICE"
    SKIPPED_TIMEFRAME = "SKIPPED_TIMEFRAME"
    SKIPPED_NO_SUBSCRIBERS = "SKIPPED_NO_SUBSCRIBERS"
    REJECTED_CORRELATION = "REJECTED_CORRELATION"
    REJECTED_SIZING = "REJECTED_SIZING"
    ERROR = "ERROR"


class ExecutionPlanStateEnum(StrEnum):
    """Lifecycle of an ``execution_plan`` row (tb-trade-engine's entry state machine).

    ``LIMIT_ACTIVE`` → resting limit order being monitored until its deadline.
    ``TWAP_ACTIVE``  → limit cancelled, market slices being submitted one per tick.
    Terminal states are ``COMPLETED`` (fully or partially filled and booked),
    ``UNFILLED`` (nothing filled), ``FAILED`` and ``CANCELLED``.
    """

    LIMIT_ACTIVE = "LIMIT_ACTIVE"
    TWAP_ACTIVE = "TWAP_ACTIVE"
    COMPLETED = "COMPLETED"
    UNFILLED = "UNFILLED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"

    @classmethod
    def active(cls) -> tuple["ExecutionPlanStateEnum", ...]:
        """States the planner task still needs to advance."""
        return (cls.LIMIT_ACTIVE, cls.TWAP_ACTIVE)


class OrderIntentEnum(StrEnum):
    """What a trading_order does to the position book."""

    ENTRY = "ENTRY"
    EXIT = "EXIT"
    STOP = "STOP"
    TARGET = "TARGET"
    SPREAD_LEG = "SPREAD_LEG"


class InstrumentTypeEnum(StrEnum):
    """Type of tradeable contract on a position, order, or trade row.

    Values match ``TradingSignal.instrument_type`` so that signals flow
    into execution plans and positions without a mapping step.
    """

    EQUITY = "EQUITY"
    FUT = "FUT"
    CE = "CE"
    PE = "PE"
    STK = "STK"
    OPT = "OPT"
    IDX = "IDX"


class SignalActionEnum(StrEnum):
    """Direction of a trading signal / order."""

    BUY = "BUY"
    SELL = "SELL"
    EXIT = "EXIT"
    WATCH = "WATCH"


class TimeframeEnum(StrEnum):
    """Holding timeframe of a signal."""

    SCALPING = "SCALPING"
    INTRADAY = "INTRADAY"
    SWING = "SWING"
    POSITIONAL = "POSITIONAL"


class StrategyClusterEnum(StrEnum):
    """Broad quantitative engine / strategy family originating the signal."""

    SHORT_TERM_CLUSTER = "SHORT_TERM_CLUSTER"
    LONG_TERM_CLUSTER = "LONG_TERM_CLUSTER"
    DELIVERY_ACCUMULATION = "DELIVERY_ACCUMULATION"
    FNO_DERIVATIVES = "FNO_DERIVATIVES"
    INTRADAY_FNO_CLUSTER = "INTRADAY_FNO_CLUSTER"
    RESEARCH_CONFLUENCE = "RESEARCH_CONFLUENCE"


class SignalOutcomeStatusEnum(StrEnum):
    """Lifecycle status of a trading signal."""

    ACTIVE = "ACTIVE"
    TARGET_HIT = "TARGET_HIT"
    SL_HIT = "SL_HIT"
    # A strategy-specific trend exit (e.g. STC's EMA21 cross / EFI sign flip)
    # rather than a fixed target — see tb-trade-engine's ExitReasonEnum.DYNAMIC_EXIT,
    # the live-trade counterpart of this signal-level status.
    DYNAMIC_EXIT = "DYNAMIC_EXIT"
    EXPIRED = "EXPIRED"
    INVALIDATED = "INVALIDATED"


class GatekeeperVerdictEnum(StrEnum):
    """The LLM gatekeeper's call on a candidate signal. Categorical: it never produces a price."""

    APPROVE = "APPROVE"
    REJECT = "REJECT"
    WAIT_PULLBACK = "WAIT_PULLBACK"


class GatekeeperReasonEnum(StrEnum):
    """The closed vocabulary the gatekeeper may cite. An answer using any other code is invalid."""

    OVERHEAD_RESISTANCE = "OVERHEAD_RESISTANCE"
    FALLING_KNIFE = "FALLING_KNIFE"
    TREND_CONFIRMS = "TREND_CONFIRMS"
    TREND_CONTRADICTS = "TREND_CONTRADICTS"
    MARKET_TIDE_AGAINST = "MARKET_TIDE_AGAINST"
    MARKET_TIDE_WITH = "MARKET_TIDE_WITH"
    DERIVATIVES_CONFIRM = "DERIVATIVES_CONFIRM"
    DERIVATIVES_CONTRADICT = "DERIVATIVES_CONTRADICT"
    DELIVERY_ACCUMULATION = "DELIVERY_ACCUMULATION"
    DELIVERY_DISTRIBUTION = "DELIVERY_DISTRIBUTION"
    NEWS_SUPPORTS = "NEWS_SUPPORTS"
    NEWS_NEGATIVE = "NEWS_NEGATIVE"
    EVENT_RISK = "EVENT_RISK"
    PREMIUM_TOO_RICH = "PREMIUM_TOO_RICH"
    THETA_DECAY_RISK = "THETA_DECAY_RISK"
    LOW_LIQUIDITY = "LOW_LIQUIDITY"
    GAMMA_REGIME_RISK = "GAMMA_REGIME_RISK"
    POOR_RISK_REWARD = "POOR_RISK_REWARD"
    STRATEGY_RECORD_POOR = "STRATEGY_RECORD_POOR"
    STRATEGY_RECORD_STRONG = "STRATEGY_RECORD_STRONG"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
    OTHER = "OTHER"
