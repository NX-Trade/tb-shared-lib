"""Tests for OTM-only, clean-strike (100>50>10>5), and India VIX 1:2 / 1:2:1 spread rules."""

import datetime as dt

from tb_utils.options import FreshChain, SpreadPolicy, build_vix_spread
from tb_utils.options.ideas import ChainData, Quote
from tb_utils.time import IST

NOW = dt.datetime(2026, 12, 1, 10, 30, tzinfo=IST)
EXPIRY = dt.date(2026, 12, 31)


def _quote(opt_type: str, strike: float, bid: float, ask: float, iv: float = 18.0) -> Quote:
    return Quote(
        option_type=opt_type,
        strike=strike,
        expiry=EXPIRY,
        ltp=round((bid + ask) / 2.0, 2),
        bid=bid,
        ask=ask,
        iv=iv,
        open_interest=50_000,
        volume=10_000,
    )


def _make_vix_chain(
    spot: float = 1000.0,
    is_index: bool = True,
    atm_mid: float = 34.5,
) -> FreshChain:
    # Includes ITM/ATM strikes (950, 1000), decimal strikes (1022.5), and clean OTM strikes
    quotes = (
        # Calls (OTM > 1000)
        _quote("CE", 950.0, 68.0, 69.0),
        _quote("CE", 1000.0, atm_mid - 0.5, atm_mid + 0.5),
        _quote("CE", 1022.5, 9.0, 9.2),
        _quote("CE", 1025.0, 7.8, 8.0),  # ~0.38 delta, clean multiple of 5/25
        _quote("CE", 1050.0, 3.5, 3.6),  # ~0.22 delta, clean multiple of 50
        _quote("CE", 1075.0, 1.5, 1.55),  # ~0.12 delta, clean multiple of 25
        # Puts (OTM < 1000)
        _quote("PE", 1050.0, 68.0, 69.0),
        _quote("PE", 1000.0, atm_mid - 0.5, atm_mid + 0.5),
        _quote("PE", 977.5, 9.0, 9.2),
        _quote("PE", 975.0, 7.8, 8.0),  # ~0.38 delta
        _quote("PE", 950.0, 3.5, 3.6),  # ~0.22 delta, clean multiple of 50
        _quote("PE", 925.0, 1.5, 1.55),  # ~0.12 delta, clean multiple of 25
    )
    chain = ChainData(
        symbol="NIFTY50" if is_index else "TEST",
        is_index=is_index,
        spot=spot,
        lot_size=50,
        ts=NOW,
        quotes=quotes,
    )
    return FreshChain(chain=chain, requested_at=NOW)


def test_vix_high_builds_2_leg_otm_debit_spread_min_rr_2():
    policy = SpreadPolicy(delta_tolerance=0.10)
    res = build_vix_spread(_make_vix_chain(), "BUY", NOW, india_vix=18.5, policy=policy)
    assert res.spread is not None
    assert res.spread.structure == "bull_call_spread"
    assert len(res.spread.legs) == 2
    assert res.spread.reward_risk >= 2.0
    assert all(leg.strike > 1000.0 and leg.strike == int(leg.strike) for leg in res.spread.legs)


def test_vix_low_builds_3_leg_121_ratio_spread_otm_min_rr_3():
    policy = SpreadPolicy(delta_tolerance=0.10)
    res = build_vix_spread(_make_vix_chain(), "BUY", NOW, india_vix=13.2, policy=policy)
    assert res.spread is not None
    assert res.spread.structure == "bull_call_ratio_121"
    assert len(res.spread.legs) == 3
    lots = sorted((leg.action, leg.lots) for leg in res.spread.legs)
    assert lots == [("BUY", 1), ("BUY", 1), ("SELL", 2)]
    assert res.spread.reward_risk >= 3.0
    assert all(leg.strike > 1000.0 and leg.strike == int(leg.strike) for leg in res.spread.legs)


def test_vix_low_bearish_builds_3_leg_bear_put_ratio_121_otm():
    policy = SpreadPolicy(delta_tolerance=0.10)
    res = build_vix_spread(_make_vix_chain(), "SELL", NOW, india_vix=13.5, policy=policy)
    assert res.spread is not None
    assert res.spread.structure == "bear_put_ratio_121"
    assert len(res.spread.legs) == 3
    assert res.spread.reward_risk >= 3.0
    assert all(leg.strike < 1000.0 and leg.strike == int(leg.strike) for leg in res.spread.legs)


def test_decimal_and_itm_strikes_are_rejected():
    res = build_vix_spread(
        _make_vix_chain(), "BUY", NOW, india_vix=18.0, policy=SpreadPolicy(delta_tolerance=0.10)
    )
    codes = {r.code for r in res.rejections}
    assert "DECIMAL_STRIKE" in codes
    assert "NOT_OTM" in codes


def test_stock_straddle_above_7pct_uses_2_leg_spread_regardless_of_low_vix():
    # atm_mid=37.5 => ATM straddle = 75 on spot 1000 = 7.5% (> 7%)
    policy = SpreadPolicy(delta_tolerance=0.10)
    res = build_vix_spread(
        _make_vix_chain(is_index=False, atm_mid=37.5), "BUY", NOW, india_vix=12.5, policy=policy
    )
    assert res.spread is not None
    assert res.spread.structure == "bull_call_spread"
    assert len(res.spread.legs) == 2
    assert res.spread.reward_risk >= 2.0


def test_stock_straddle_at_or_below_7pct_uses_ratio_121_regardless_of_high_vix():
    # atm_mid=34.5 => ATM straddle = 69 on spot 1000 = 6.9% (<= 7%)
    policy = SpreadPolicy(delta_tolerance=0.10)
    res = build_vix_spread(
        _make_vix_chain(is_index=False, atm_mid=34.5), "BUY", NOW, india_vix=19.5, policy=policy
    )
    assert res.spread is not None
    assert res.spread.structure == "bull_call_ratio_121"
    assert len(res.spread.legs) == 3
    assert res.spread.reward_risk >= 3.0


def test_owner_vix_split_is_14():
    """Owner, 18 Dec 2026: 1:2:1 below India VIX 14, a 2-leg vertical from 14 (was 16)."""
    assert SpreadPolicy().vix_high_threshold == 14.0
