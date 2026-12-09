"""One small function per spread rule. Each returns a :class:`Rejection` or ``None``.

A rule never raises and never logs; it says *why* in a short code that a calibration report can
count (``LOW_OI``, ``WIDE_SPREAD``, ...). Adding a rule is adding a function here and one line where
the engine applies it, which is what lets the same pipeline serve other structures later.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Optional

from tb_utils.options.ideas import Quote
from tb_utils.options.payoff import Leg, max_profit_loss, net_premium
from tb_utils.options.spread_policy import LOW_VOL, TRANSITIONAL, SpreadPolicy


@dataclass(frozen=True)
class Rejection:
    """Why one contract or one candidate was dropped."""

    code: str
    detail: str
    subject: str = ""  # e.g. "CE 1040", or "BUY CE 1020 / SELL CE 1050"


def _subject(quote: Quote) -> str:
    return f"{quote.option_type} {quote.strike:g}"


def bid_ask_limit(mid: float, tick: float, policy: SpreadPolicy) -> float:
    """The widest acceptable bid-ask spread: a share of the mid, but never less than a tick.

    A pure percentage cannot be met on a cheap option, where one tick is already a large share of
    the price, so the contract's own tick sets a floor.
    """
    return max(policy.max_bid_ask_pct * mid, policy.bid_ask_floor_ticks * tick)


def check_strike_eligibility(
    quote: Quote, spot: float, policy: SpreadPolicy
) -> Optional[Rejection]:
    """Enforce clean integer strikes and strictly OTM legs (no ATM or ITM strikes)."""
    subject = _subject(quote)
    if policy.require_integer_strikes and abs(quote.strike - round(quote.strike)) > 1e-6:
        return Rejection(
            "DECIMAL_STRIKE", f"strike {quote.strike:g} is not a whole integer", subject
        )
    if policy.otm_only:
        if quote.option_type == "CE" and quote.strike <= spot:
            return Rejection(
                "NOT_OTM", f"CE {quote.strike:g} is not strictly above spot {spot:g}", subject
            )
        if quote.option_type == "PE" and quote.strike >= spot:
            return Rejection(
                "NOT_OTM", f"PE {quote.strike:g} is not strictly below spot {spot:g}", subject
            )
    return None


def check_leg_liquidity(quote: Quote, policy: SpreadPolicy) -> Optional[Rejection]:
    """A leg must be two-sided, have an IV, and clear the OI, volume and bid-ask spread floors."""
    subject = _subject(quote)
    if not (quote.bid and quote.ask and quote.bid > 0 and quote.ask > 0):
        return Rejection("NO_QUOTE", "no two-sided quote", subject)
    if not quote.iv or quote.iv <= 0:
        return Rejection("NO_QUOTE", "no implied volatility", subject)
    if quote.open_interest < policy.min_open_interest:
        return Rejection(
            "LOW_OI", f"open interest {quote.open_interest} < {policy.min_open_interest}", subject
        )
    if quote.volume < policy.min_volume:
        return Rejection("LOW_VOLUME", f"volume {quote.volume} < {policy.min_volume}", subject)
    spread = quote.ask - quote.bid
    limit = bid_ask_limit((quote.ask + quote.bid) / 2.0, quote.tick, policy)
    if spread > limit + 1e-9:
        return Rejection("WIDE_SPREAD", f"bid-ask {spread:.2f} > limit {limit:.2f}", subject)
    return None


def check_reward_risk(
    reward_risk: float,
    regime: str,
    policy: SpreadPolicy,
    min_override: Optional[float] = None,
) -> Optional[Rejection]:
    """Debit/ratio spreads: the payoff must be at least the minimum multiple of the risk."""
    if min_override is not None:
        floor = min_override
    else:
        floor = (
            policy.transitional_min_reward_risk
            if regime == TRANSITIONAL
            else policy.min_reward_risk
        )
    if reward_risk < floor - 1e-9:
        return Rejection("LOW_REWARD_RISK", f"reward:risk {reward_risk:.2f} < {floor:g}")
    return None


def check_pop(pop: float, family: str, policy: SpreadPolicy) -> Optional[Rejection]:
    """Probability of profit, with a higher bar for credit spreads, which win often by design."""
    floor = policy.min_pop_credit if family == "CREDIT" else policy.min_pop_debit
    if pop < floor - 1e-9:
        return Rejection("LOW_POP", f"POP {pop:.0%} < {floor:.0%}")
    return None


def check_credit(credit: float, width: float, policy: SpreadPolicy) -> Optional[Rejection]:
    """Credit spreads: the credit collected must be a minimum share of the strike width."""
    if width <= 0 or credit < policy.min_credit_pct_of_width * width - 1e-9:
        return Rejection(
            "LOW_CREDIT",
            f"credit {credit:.2f} < {policy.min_credit_pct_of_width:.0%} of width {width:g}",
        )
    return None


def vertical_rule_breach(
    legs: Sequence[Leg], policy: SpreadPolicy = SpreadPolicy()
) -> Optional[Rejection]:  # noqa: B008
    """The spec rule a hand-built two-leg vertical breaks, or None.

    Also None when the basket is not a vertical (anything but one bought and one sold leg of the
    same type, size and expiry at different strikes), so it is safe to call on any basket. A debit
    spread needs reward:risk of at least the policy's floor; a credit spread needs a minimum credit
    as a share of its width. The volatility regime is not known for a basket built by hand, so a
    debit spread is held to the normal floor rather than the stricter transitional one.
    """
    if len(legs) != 2:
        return None
    a, b = legs
    same_shape = (
        a.option_type == b.option_type
        and a.option_type in ("CE", "PE")
        and {a.action, b.action} == {"BUY", "SELL"}
        and a.lots == b.lots
        and a.expiry == b.expiry
        and a.strike != b.strike
    )
    if not same_shape:
        return None
    width = abs(a.strike - b.strike)
    per_share = net_premium(legs) / (a.lots * a.lot_size)  # positive is a credit
    if per_share >= 0:
        return check_credit(per_share, width, policy)
    extremes = max_profit_loss(legs)
    max_loss = -extremes.max_loss.value
    if max_loss <= 0 or extremes.max_profit.value <= 0:
        return None
    return check_reward_risk(extremes.max_profit.value / max_loss, LOW_VOL, policy)


def check_hedge_cost(ratio: float, policy: SpreadPolicy) -> Optional[Rejection]:
    """A credit vertical's hedge may cost at most ``max_credit_hedge_ratio`` of the sold premium."""
    cap = policy.max_credit_hedge_ratio
    if cap is not None and ratio > cap:
        return Rejection("COSTLY_HEDGE", f"hedge costs {ratio:.0%} of the sold premium > {cap:.0%}")
    return None
