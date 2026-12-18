"""Every number of the option-spread strategy spec, in one frozen place, plus the volatility gate.

Pure data and one pure function. The thresholds are *starting values from the spec*, meant to be
calibrated against recorded skips and outcomes, so nothing else in the engine hard-codes them: a
rule reads its limit from the :class:`SpreadPolicy` it is handed.

Spec: ``tb-ai-brain/strategies/options_spread_and_basket_strategies.md`` §2 (liquidity), §3
(regimes), §4 (vertical spreads).
"""

from dataclasses import dataclass
from typing import Optional

Band = tuple[float, float]

# Volatility regimes, from the ATM straddle as a share of the underlying (spec §3).
LOW_VOL = "LOW_NORMAL"  # options are cheap: buy a debit spread
TRANSITIONAL = "TRANSITIONAL"  # fairly priced: debit, but only with a better payoff
HIGH_VOL = "HIGH"  # premium is rich: sell a credit spread


@dataclass(frozen=True)
class SpreadPolicy:  # pylint: disable=too-many-instance-attributes
    """Limits a vertical spread must satisfy. Defaults are the spec's numbers."""

    # §2 liquidity: every leg, individually. The spec's 5,000 / 10,000 / 1.5% passed only 20% of the
    # F&O stock options near the trading deltas on the 5 Nov 2026 snapshots (the bid-ask limit was
    # the one that bit), so no spread could be built on most chains. These pass about 65%.
    min_open_interest: int = 2_000
    min_volume: int = 1_000
    max_bid_ask_pct: float = 0.05  # of the mid price ...
    bid_ask_floor_ticks: int = 2  # ... but never tighter than this many ticks (see spread_rules)

    # §2 expiry: under this many calendar days to expiry, use the next month's contracts.
    min_dte: int = 4

    # §3 regimes: ATM straddle value as a percentage of spot.
    low_vol_max_straddle_pct: float = 5.5
    high_vol_min_straddle_pct: float = 6.0
    # The straddle shrinks with the square root of the time left, so the same market reads "high"
    # early in the month and "low" near expiry. The bands above are applied to the straddle scaled
    # to this many days; None compares the raw straddle (the original wording of the spec).
    regime_reference_days: Optional[float] = 30.0

    # How far outside a delta band a strike may sit and still be considered. Added after a survey of
    # 211 real chains: about half had no strike inside the hard bands. Candidates inside the ideal
    # band always rank first; this only widens the pool. 0 restores the hard bands.
    delta_tolerance: float = 0.07

    # §4.1 debit vertical: absolute delta bands of the bought and the sold leg.
    debit_long_delta: tuple[float, float] = (0.35, 0.45)
    debit_short_delta: tuple[float, float] = (0.15, 0.20)
    min_reward_risk: float = 2.5
    transitional_min_reward_risk: float = 3.0
    min_pop_debit: float = 0.30

    # §4.2 credit vertical.
    credit_short_delta: tuple[float, float] = (0.30, 0.40)
    credit_long_delta: tuple[float, float] = (0.15, 0.20)
    min_credit_pct_of_width: float = 0.25
    min_pop_credit: float = 0.65
    # Most a credit vertical's bought (hedge) leg may cost, as a share of the sold leg's premium.
    # None switches the rule off: the STC auto-trader keeps its delta bands only. The builder's
    # suggestions set 0.30 so the hedge sits far out, not one strike from the short.
    max_credit_hedge_ratio: Optional[float] = None

    # Strike cleanliness & OTM-only rules:
    # - require_integer_strikes drops decimal strikes (e.g. 202.5)
    # - otm_only requires CE strike > spot and PE strike < spot (no ATM or ITM legs)
    # - strike_step_preference ranks clean multiples highest (100 > 50 > 10 > 5)
    require_integer_strikes: bool = True
    otm_only: bool = True
    strike_step_preference: tuple[int, ...] = (100, 50, 10, 5)

    # Volatility routing for automated spreads:
    # - Index (NIFTY): India VIX >= 14 -> 2-leg (R:R >= 1:2); < 14 -> 1:2:1 ratio (R:R >= 1:3)
    #   (owner, 18 Dec 2026; was 16. Selector backtest: below 14 the 1:2:1 loses about half
    #   its risk when the view is wrong, a vertical nearly all; from 14 the vertical needs the
    #   view right less often. STRATEGIES.md §5A)
    # - Stock: ATM straddle / spot > 7% -> 2-leg (R:R >= 1:2); <= 7% -> 1:2:1 ratio (R:R >= 1:3)
    vix_high_threshold: float = 14.0
    stock_high_straddle_pct: float = 7.0
    vix_high_min_reward_risk: float = 2.0
    vix_low_ratio_min_reward_risk: float = 3.0
    ratio_long_wing_delta: Band = (0.05, 0.20)
    ratio_short_body_delta: Band = (0.15, 0.35)


def classify_regime(straddle_pct: float, policy: SpreadPolicy) -> str:
    """The volatility regime for an ATM straddle of ``straddle_pct`` % of spot.

    Boundaries follow the spec's wording: ``<= 5.5`` is low, ``> 6.0`` is high, and the band
    between them (6.0 included) is transitional.
    """
    if straddle_pct <= policy.low_vol_max_straddle_pct:
        return LOW_VOL
    if straddle_pct > policy.high_vol_min_straddle_pct:
        return HIGH_VOL
    return TRANSITIONAL
