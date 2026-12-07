"""What a structure *is*, as data: its legs, how their strikes relate, which rules judge it.

The engine is generic over these. A new strategy is a new :class:`StructureSpec` (and, if it picks
itself from the market, a chooser function), not a new engine: the stages that fetch the expiry,
measure volatility, screen the legs for liquidity, price the payoff and rank the survivors are
shared.

Today's structures are the four vertical spreads (spec §4). A butterfly is three ``LegSpec`` rows
and
a strike predicate; the test-suite defines one to prove it.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Optional

from tb_utils.options.spread_policy import HIGH_VOL, SpreadPolicy
from tb_utils.options.spread_rules import (
    Rejection,
    check_credit,
    check_hedge_cost,
    check_pop,
    check_reward_risk,
)
from tb_utils.options.spread_types import BUY, CREDIT, DEBIT, SELL, Spread

Band = tuple[float, float]


@dataclass(frozen=True)
class LegSpec:
    """One leg of a structure: what to do, on which side, at roughly which delta."""

    action: str  # BUY | SELL
    option_type: str  # CE | PE
    delta_band: Band  # absolute delta the strike must fall in
    lots: int = 1


@dataclass(frozen=True)
class CandidateFacts:
    """What a candidate's rules may look at, computed once by the engine."""

    regime: str
    net_per_share: float  # positive is a credit
    hedge_ratio: float  # premium paid for the bought legs over premium taken for the sold legs
    width: float
    reward_risk: float
    pop: float
    min_reward_risk: Optional[float] = None


CandidateRule = Callable[[CandidateFacts, SpreadPolicy], Optional[Rejection]]
StrikeOrder = Callable[[Sequence[float]], bool]  # strikes in leg order -> is this a valid shape
Ranker = Callable[[Spread], tuple]  # smaller sorts first


@dataclass(frozen=True)
class StructureSpec:
    """A complete, engine-ready description of one strategy shape."""

    key: str
    family: str  # DEBIT | CREDIT
    legs: tuple[LegSpec, ...]  # bought legs first: that is the order they are sent
    strike_order: StrikeOrder
    rules: tuple[CandidateRule, ...]
    rank: Ranker

    def __post_init__(self) -> None:
        actions = [leg.action for leg in self.legs]
        first_sold = next((i for i, action in enumerate(actions) if action == SELL), len(actions))
        if BUY in actions[first_sold:]:
            raise ValueError(f"{self.key}: bought legs must come before sold legs")


# ── Rules and rankers shared by the verticals ────────────────────────────────


def _reward_risk_rule(facts: CandidateFacts, policy: SpreadPolicy) -> Optional[Rejection]:
    return check_reward_risk(
        facts.reward_risk, facts.regime, policy, min_override=facts.min_reward_risk
    )


def _credit_rule(facts: CandidateFacts, policy: SpreadPolicy) -> Optional[Rejection]:
    return check_credit(facts.net_per_share, facts.width, policy)


def _hedge_rule(facts: CandidateFacts, policy: SpreadPolicy) -> Optional[Rejection]:
    return check_hedge_cost(facts.hedge_ratio, policy)


def _pop_rule(family: str) -> CandidateRule:
    return lambda facts, policy: check_pop(facts.pop, family, policy)


def strike_step_tier(spread: Spread, steps: tuple[int, ...] = (100, 50, 10, 5)) -> int:
    """Rank spreads by the largest clean round-number multiple shared by all legs."""
    strikes = [leg.strike for leg in spread.legs]
    for idx, step in enumerate(steps):
        if all(abs(k - round(k / step) * step) < 1e-6 for k in strikes):
            return idx
    return len(steps)


def _least_risk_first(spread: Spread) -> tuple:
    """In-band candidates first, then cleanest strike multiple, then least rupee risk."""
    return (
        spread.delta_miss > 0,
        strike_step_tier(spread),
        spread.max_loss,
        -spread.pop,
        spread.delta_miss,
    )


def _richest_credit_first(spread: Spread) -> tuple:
    """In-band candidates first, then richest credit, then cleanest strike multiple."""
    credit_yield = spread.net_premium / (spread.width * spread.lot_size)
    return (
        spread.delta_miss > 0,
        -credit_yield,
        strike_step_tier(spread),
        spread.max_loss,
        spread.delta_miss,
    )


# ── The four verticals ───────────────────────────────────────────────────────


def _vertical(
    key: str,
    family: str,
    option_type: str,
    bought: Band,
    sold: Band,
    sold_above_bought: bool,
) -> StructureSpec:
    return StructureSpec(
        key=key,
        family=family,
        legs=(LegSpec(BUY, option_type, bought), LegSpec(SELL, option_type, sold)),
        strike_order=(lambda k: k[1] > k[0]) if sold_above_bought else (lambda k: k[1] < k[0]),
        rules=(
            *((_reward_risk_rule,) if family == DEBIT else (_credit_rule, _hedge_rule)),
            _pop_rule(family),
        ),
        rank=_least_risk_first if family == DEBIT else _richest_credit_first,
    )


# The only structures the system may open on its own: 2-leg debit verticals (VIX >= 16)
# and 3-leg 1:2:1 ratio butterflies (VIX < 16).
AUTOMATIC_STRUCTURES = (
    "bull_call_spread",
    "bear_put_spread",
    "bull_call_ratio_121",
    "bear_put_ratio_121",
)


def _ratio_121(
    key: str,
    option_type: str,
    near_wing: Band,
    far_wing: Band,
    short_body: Band,
    bullish: bool,
) -> StructureSpec:
    """Defined-risk 3-leg 1:2:1 ratio spread (BUY 1x near wing, BUY 1x far wing, SELL 2x middle)."""
    return StructureSpec(
        key=key,
        family=DEBIT,
        legs=(
            LegSpec(BUY, option_type, near_wing, lots=1),
            LegSpec(BUY, option_type, far_wing, lots=1),
            LegSpec(SELL, option_type, short_body, lots=2),
        ),
        # legs order is [near_wing K1, far_wing K3, short_body K2]
        strike_order=(lambda k: k[0] < k[2] < k[1]) if bullish else (lambda k: k[0] > k[2] > k[1]),
        rules=(_reward_risk_rule,),
        rank=_least_risk_first,
    )


def choose_vix_spread(
    action: str,
    regime: str,
    policy: SpreadPolicy,
    india_vix: Optional[float] = None,
    *,
    is_index: bool = True,
    straddle_pct: Optional[float] = None,
) -> StructureSpec:
    """Select 2-leg debit vertical or 3-leg 1:2:1 ratio spread.

    - Index (e.g. NIFTY): India VIX >= 16 -> 2-leg vertical; VIX < 16 -> 1:2:1 ratio spread.
    - Stock: (ATM Straddle / Stock price) > 7% -> 2-leg vertical; <= 7% -> 1:2:1 ratio spread.
    """
    del regime
    bullish = action == BUY
    use_ratio = (
        (india_vix is not None and india_vix < policy.vix_high_threshold)
        if is_index
        else (straddle_pct is not None and straddle_pct <= policy.stock_high_straddle_pct)
    )
    if use_ratio:
        return _ratio_121(
            "bull_call_ratio_121" if bullish else "bear_put_ratio_121",
            "CE" if bullish else "PE",
            policy.debit_long_delta,
            policy.ratio_long_wing_delta,
            policy.ratio_short_body_delta,
            bullish=bullish,
        )
    return choose_debit_vertical(action, "", policy)


def choose_debit_vertical(action: str, regime: str, policy: SpreadPolicy) -> StructureSpec:
    """A bull call spread for a BUY signal, a bear put spread for a SELL, whatever the volatility.

    ``regime`` is accepted so this fits ``StructureChooser`` but is deliberately ignored:
    a rich-premium market does not turn an automatic trade into a credit spread.
    """
    del regime
    bullish = action == BUY
    return _vertical(
        "bull_call_spread" if bullish else "bear_put_spread",
        DEBIT,
        "CE" if bullish else "PE",
        policy.debit_long_delta,
        policy.debit_short_delta,
        sold_above_bought=bullish,
    )


def choose_vertical(action: str, regime: str, policy: SpreadPolicy) -> StructureSpec:
    """The vertical for a BUY/SELL signal: debit in low volatility, credit when premium is rich."""
    bullish = action == BUY
    if regime == HIGH_VOL:
        return _vertical(
            "bull_put_spread" if bullish else "bear_call_spread",
            CREDIT,
            "PE" if bullish else "CE",
            policy.credit_long_delta,
            policy.credit_short_delta,
            sold_above_bought=bullish,
        )
    return choose_debit_vertical(action, regime, policy)


StructureChooser = Callable[[str, str, SpreadPolicy], StructureSpec]
