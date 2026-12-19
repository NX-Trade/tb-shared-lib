"""Every strategy name a signal can carry, and whether an account may subscribe to it.

A ``trading_signal`` row is identified by its free-text ``strategy_name``; an account trades it only through an
``account_strategy_subscription`` with the same name. This catalog is the one list of names that exist, so a
subscription can never point at a name nothing produces (``research_watchlist`` did, silently, for months).

Status:

* ``LIVE``: produced now and traded by every account that subscribes.
* ``SHADOW``: produced now and measured, traded by no account yet. Subscribing makes it trade: that is the owner's
  decision after the shadow review.
* ``measure_only``: a SHADOW strategy whose backtest lost; produced and scored, never subscribable (the movers were
  subscribed by mistake on 9 Dec 2026 and one SELL reached account 2's gate).
* ``RETIRED``: no longer produced. Kept so old signals and subscriptions can be explained; never subscribable.

Producers live in tb-research-agent (``tasks/extreme_signals.py`` ``_STRATEGY_NAME_MAP``,
``alpha/extreme_intraday_trigger.py``, ``alpha/event_trigger.py``, ``alpha/index_options_scanner.py``,
``alpha/oi_buildup_shadow.py``). A new producer adds its name here in the same change. Backtest evidence:
tb-ai-brain/strategies/STRATEGIES.md §9 Part D.
"""

from dataclasses import asdict, dataclass
from typing import Any, Optional

LIVE = "LIVE"
SHADOW = "SHADOW"
RETIRED = "RETIRED"

# An equity trade a person places from the portal (tb-backend POST /trading/manual-trades): the signal names the
# accounts itself (metadata ``account_ids``), and the trade engine trades it as intraday or delivery cash on those only.
MANUAL_STRATEGY = "manual_portal"


@dataclass(frozen=True)
class StrategyInfo:
    name: str
    label: str
    status: str  # LIVE | SHADOW | RETIRED
    horizon: str  # SWING | INTRADAY | OPTIONS
    producer: str
    schedule: str
    rule: str
    evidence: str
    measure_only: bool = False
    # Placed by a person from the portal on the accounts they pick: never reached through a subscription.
    portal_only: bool = False

    @property
    def subscribable(self) -> bool:
        return self.status in (LIVE, SHADOW) and not self.measure_only and not self.portal_only

    def as_dict(self) -> dict[str, Any]:
        return {**asdict(self), "subscribable": self.subscribable}


_WATCHLIST_TRIGGER = (
    "WATCH row from the 20:40 IST Extreme Watchlist, promoted to BUY by the 5-minute trigger within 7 days "
    "(5m confluence, daily EMA20, GEX wall room, beats NIFTY, 1:2 R:R); held up to 10 sessions."
)
_WATCHLIST_EVIDENCE = (
    "Watchlist trigger, all setups together (2,860 trades 2022-2026): +0.39% a trade before Jul 2024, "
    "-0.19% after (t -1.5). Moved to shadow 9 Dec 2026 (owner): still produced and scored, traded by no account."
)

CATALOG: tuple[StrategyInfo, ...] = (
    StrategyInfo(
        name=MANUAL_STRATEGY,
        label="Manual (portal)",
        status=LIVE,
        horizon="EQUITY",
        producer="tb-backend POST /trading/manual-trades (a person, from the Trading page)",
        schedule="on demand, in market hours",
        rule=(
            "A BUY or SELL a person places on the accounts they pick, intraday or positional. Sized by each account's "
            "risk per trade (or a quantity given, held to the margin limit), behind the same loss limit, open-trade cap "
            "and sector cap as any signal; exits by the intraday or holding rules. A SELL is always an intraday cash short."
        ),
        evidence="Not a strategy: the person's own decision.",
        portal_only=True,
    ),
    StrategyInfo(
        name="multi_week_reversal",
        label="Multi-week reversal",
        status=SHADOW,
        horizon="SWING",
        producer="tb-research-agent tasks/extreme_signals.py (REVERSAL_LOW)",
        schedule="WATCH 20:40 IST; BUY 09:25-14:25 IST",
        rule="10-15% above the 13/26/52-week low after a fall (prior z <= -1), delivery backed. "
        + _WATCHLIST_TRIGGER,
        evidence=_WATCHLIST_EVIDENCE + " At or below zero after Jul 2024.",
    ),
    StrategyInfo(
        name="multi_week_breakout",
        label="Multi-week breakout",
        status=SHADOW,
        horizon="SWING",
        producer="tb-research-agent tasks/extreme_signals.py (BREAKOUT_COIL_HIGH)",
        schedule="WATCH 20:40 IST; BUY 09:25-14:25 IST",
        rule="1-5% below the 13/26/52-week high in a tight coil, delivery backed. "
        + _WATCHLIST_TRIGGER,
        evidence=_WATCHLIST_EVIDENCE + " At or below zero after Jul 2024.",
    ),
    StrategyInfo(
        name="dma_reclaim",
        label="100/200-DMA reclaim",
        status=SHADOW,
        horizon="SWING",
        producer="tb-research-agent tasks/extreme_signals.py (DMA_100_RECLAIM, DMA_200_RECLAIM)",
        schedule="WATCH 20:40 IST; BUY 09:25-14:25 IST",
        rule="Back above the 100/200-DMA after >= 15 sessions below. " + _WATCHLIST_TRIGGER,
        evidence=_WATCHLIST_EVIDENCE
        + " DMA_200 reclaim worst: -1.7% a trade after Jul 2024 (35 trades).",
    ),
    StrategyInfo(
        name="tight_continuation",
        label="Tight continuation",
        status=SHADOW,
        horizon="SWING",
        producer="tb-research-agent tasks/extreme_signals.py (TIGHT_CONTINUATION)",
        schedule="WATCH 20:40 IST; BUY 09:25-14:25 IST",
        rule="Tight range in an uptrend near its high (added 7 Dec 2026). " + _WATCHLIST_TRIGGER,
        evidence=_WATCHLIST_EVIDENCE + " Included in that total; no separate result yet.",
    ),
    StrategyInfo(
        name="trend_pullback",
        label="Trend pullback",
        status=SHADOW,
        horizon="SWING",
        producer="tb-research-agent tasks/extreme_signals.py (TREND_PULLBACK)",
        schedule="WATCH 20:40 IST; BUY 09:25-14:25 IST",
        rule="Pullback to the 50-100 DMA pocket in an uptrend (added 7 Dec 2026). "
        + _WATCHLIST_TRIGGER,
        evidence=_WATCHLIST_EVIDENCE + " Included in that total; no separate result yet.",
    ),
    StrategyInfo(
        name="index_options_regime",
        label="NIFTY index options",
        status=SHADOW,
        horizon="OPTIONS",
        producer="tb-research-agent alpha/index_options_scanner.py",
        schedule="Every 5 min 09:30-14:30 IST",
        rule="NIFTY 5-minute confluence (volume from the near future), VWAP z <= 2.2, "
        "GEX wall room, event and FII gates; stop 1.5 ATR, target 3 ATR. "
        "Traded as a debit vertical.",
        evidence="Replay of the live rule, Oct 2024 - Dec 2026 (747 signals, "
        "scripts/backtest_index_options.py; past signals stored as "
        "index_options_regime_backtest): +0.08R a trade before costs, -0.14R after 0.03% "
        "(t -2.2), 2026 alone -0.18R. Wider stops (2-2.5 ATR, last hour's swing) lift the "
        "win rate from 39% to 53% but stay negative out of sample. Moved to shadow "
        "9 Dec 2026 (owner unsubscribed account 2).",
    ),
    StrategyInfo(
        name="event_breakout",
        label="Event breakout (intraday)",
        status=LIVE,
        horizon="INTRADAY",
        producer="tb-research-agent alpha/event_trigger.py",
        schedule="Every 5 min 09:49-14:29 IST",
        rule="BUY when a stock first breaks max(30-min opening high, prior-day high) on >= 2x time-of-day volume, "
        "top 10 against its sector, NIFTY up. Stop 1 daily ATR, target 2R, square-off 15:00.",
        evidence="1,449 trades 2022-2026: +0.09% a trade before Jul 2024, +0.13% after (PF 1.21, t 1.75). "
        "LIVE from 10 Dec 2026 (owner): the main intraday stock strategy.",
    ),
    StrategyInfo(
        name="event_breakout_home",
        label="Event breakout, own index (shadow)",
        status=SHADOW,
        horizon="INTRADAY",
        producer="tb-research-agent alpha/event_trigger.py",
        schedule="Every 5 min 09:49-14:29 IST",
        rule="The live event breakout with the stock's own home basket (its sector's F&O stocks, else its broad "
        "index) up instead of NIFTY: a stock can rise on a NIFTY down day (owner, 16 Dec 2026).",
        evidence="Signals only from 16 Dec 2026; to be backtested before any account may trade it.",
    ),
    StrategyInfo(
        name="event_breakdown",
        label="Event breakdown (intraday short, shadow)",
        status=SHADOW,
        horizon="INTRADAY",
        producer="tb-research-agent alpha/event_trigger.py",
        schedule="Every 5 min 09:49-14:29 IST",
        rule="SELL when a stock first breaks min(30-min opening low, prior-day low) on >= 2x time-of-day volume, "
        "among the 10 weakest against its sector, with its home basket down. Stop 1 daily ATR, target 2R.",
        evidence="The NIFTY-filtered mirror lost out of sample (-0.25% a trade, t -2.7, 10 Dec 2026). Signals only "
        "from 16 Dec 2026 (owner: shorts should at least be measured).",
    ),
    StrategyInfo(
        name="valuation_reversal_short",
        label="Valuation reversal short (shadow)",
        status=SHADOW,
        horizon="SWING",
        producer="tb-research-agent alpha/valuation_reversal.py",
        schedule="20:45 IST",
        rule="SELL an expensive stock (value score bottom 30%, or P/E >= 1.25x its own 5-year) that made a high within "
        "5% of its 52-week high in the last 60 sessions and first closes below its 50-day average on a down day with "
        "normal volume. Stop 2 daily ATR, target 2R.",
        evidence="Signals only from 16 Dec 2026 (owner's idea: DIVISLAB, LAURUSLABS, RADICO); not yet backtested.",
    ),
    StrategyInfo(
        name="holding_exit",
        label="Holding exit at a profit target",
        status=LIVE,
        horizon="SWING",
        producer="tb-trade-engine tasks/holding_exits.py (no signals: the engine sells holdings itself)",
        schedule="Every minute 09:20-15:25 IST; targets to Telegram at 09:20",
        rule="Sells a Demat holding (the owner's own included) with a LIMIT order at the higher of average + 30% "
        "and average + 2x daily ATR (+7% on a profit_compounding account): never below the buying price. A symbol "
        "the bot holds as an open trade is left to that trade. One attempt a day.",
        evidence="An exit rule asked for by the owner (9 Dec 2026), not a measured edge.",
    ),
    StrategyInfo(
        name="profit_compounding",
        label="Profit compounding (delivery, sold only at +7%)",
        status=LIVE,
        horizon="SWING",
        producer="tb-trade-engine execution/profit_compounding.py (no signals: an account policy)",
        schedule="On every delivery BUY of a subscribed strategy; exits every minute 09:20-15:25 IST",
        rule="Delivery BUYs only in companies of at least Rs 20,000 cr not already held, each 20% of the broker's "
        "free cash (min Rs 25,000, max Rs 1,00,000; skipped below the minimum). No stop: every holding, the "
        "owner's own included, is sold only at +7% above its average price, never at a loss.",
        evidence="The owner's rule (20 Dec 2026), not a measured edge: capital can stay in a losing stock for years.",
    ),
    StrategyInfo(
        name="research_mover_shadow",
        label="NSE movers (shadow)",
        status=SHADOW,
        horizon="INTRADAY",
        producer="tb-research-agent alpha/extreme_intraday_trigger.py (movers)",
        schedule="Every 5 min 09:25-14:25 IST",
        rule="Advances/decliners/volume gainers moving <= 6% with 5-minute confluence, BUY or SELL.",
        evidence="Lost in every split: 11,144 trades, t -12.9 buys / -9.2 sells. Kept for measurement only; "
        "do not subscribe.",
        measure_only=True,
    ),
    StrategyInfo(
        name="oi_buildup_shadow",
        label="Heavy short build-up (shadow)",
        status=SHADOW,
        horizon="SWING",
        producer="tb-research-agent alpha/oi_buildup_shadow.py",
        schedule="19:05 IST, scored 19:20 IST",
        rule="SELL on a heavy futures short build-up, scored on a timed hold against NIFTY.",
        evidence="In shadow; scored by its own timed rule (scripts/backtest_oi_buildup.py).",
        measure_only=True,
    ),
    StrategyInfo(
        name="research_confluence",
        label="Movers (old name)",
        status=RETIRED,
        horizon="INTRADAY",
        producer="none since 9 Dec 2026",
        schedule="-",
        rule="The movers trigger's old name; it now writes research_mover_shadow.",
        evidence="Lost in the backtest (see research_mover_shadow).",
    ),
    StrategyInfo(
        name="research_watchlist",
        label="Research watchlist (old name)",
        status=RETIRED,
        horizon="SWING",
        producer="none",
        schedule="-",
        rule="An old name no current producer writes.",
        evidence="-",
    ),
    StrategyInfo(
        name="short_term_cluster",
        label="Short-term cluster (old)",
        status=RETIRED,
        horizon="INTRADAY",
        producer="none (the STC scanner was removed)",
        schedule="-",
        rule="Old STC signal name; the trade engine still lists it as spread-eligible.",
        evidence="-",
    ),
)

_BY_NAME = {s.name: s for s in CATALOG}


def get_strategy(name: Optional[str]) -> Optional[StrategyInfo]:
    """The catalog entry for ``name`` (case-insensitive), or None when no such strategy exists."""
    return _BY_NAME.get((name or "").strip().lower())


def is_subscribable(name: Optional[str]) -> bool:
    """True for LIVE and SHADOW strategies that are not measure-only: the only names a subscription may carry."""
    info = get_strategy(name)
    return info is not None and info.subscribable


def subscribable_names() -> list[str]:
    return [s.name for s in CATALOG if s.subscribable]
