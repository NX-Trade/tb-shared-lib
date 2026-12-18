import math
from datetime import date

import numpy as np

from tb_utils.options.vol_view import (
    CHEAP,
    FAIR,
    RICH,
    Bar,
    build_vol_view,
    classify,
    forecast_vol,
    har_forecast,
    percentile,
    session_variances,
)


def _session(day, start, moves):
    bars, price = [], start
    for m in moves:
        nxt = price * math.exp(m)
        bars.append(Bar(day, price, nxt))
        price = nxt
    return bars


def test_session_variance_counts_intraday_moves_and_the_overnight_gap():
    d1, d2 = date(2026, 12, 14), date(2026, 12, 15)
    bars = _session(d1, 100.0, [0.001] * 75)
    gap_open = bars[-1].close * math.exp(0.01)
    bars += _session(d2, gap_open, [0.0] * 75)
    out = dict(session_variances(bars))
    assert math.isclose(out[d1], 75 * 0.001**2, rel_tol=1e-9)
    assert math.isclose(out[d2], 0.01**2, rel_tol=1e-9)  # flat day, only the gap


def test_a_steady_one_way_day_is_not_quiet():
    # every bar up the same amount: a standard deviation would call this zero volatility
    day = date(2026, 11, 5)
    v = dict(session_variances(_session(day, 100.0, [0.0003] * 75)))[day]
    assert v > 0 and math.isclose(v, 75 * 0.0003**2, rel_tol=1e-9)


def test_short_sessions_are_left_out():
    day = date(2026, 12, 14)
    assert not session_variances(_session(day, 100.0, [0.001] * 30))


def test_har_needs_history_and_tracks_a_level():
    assert har_forecast([1e-4] * 100) is None
    rng = np.random.default_rng(1)
    v = list(1e-4 * np.exp(rng.normal(0, 0.3, 600)))
    f = har_forecast(v)
    assert f is not None and 0.5e-4 < f < 2e-4
    calm_end = har_forecast(v[:-10] + [0.2e-4] * 10)
    wild_end = har_forecast(v[:-10] + [5e-4] * 10)
    assert calm_end < f < wild_end


def test_forecast_is_put_on_iv_calendar_clock():
    # 2 sessions over 4 calendar days (Thu close to Mon expiry): the weekend dilutes it
    assert math.isclose(forecast_vol(7.33e-5, 2, 4), math.sqrt(7.33e-5 * 2 * 365 / 4))
    assert forecast_vol(1e-4, 0, 4) is None


def test_cut_offs():
    assert classify(0.9) == CHEAP and classify(1.0) == FAIR and classify(1.2) == RICH


def test_view_is_tested_only_for_nifty_four_to_eight_days_out():
    nifty = build_vol_view(
        symbol="NIFTY50", atm_iv_pct=10.2, per_session_variance=7.33e-5, sessions=2, calendar_days=4
    )
    assert (
        nifty.label == CHEAP
        and nifty.tested
        and math.isclose(nifty.forecast_vol, 11.57, abs_tol=0.01)
    )
    stock = build_vol_view(
        symbol="TCS", atm_iv_pct=30, per_session_variance=1e-4, sessions=10, calendar_days=14
    )
    assert not stock.tested and len(stock.untested_reasons) == 2


def test_percentile_needs_a_year_of_sorts():
    assert percentile(10, [1] * 5) is None
    assert percentile(15, list(range(10, 30))) == 30.0
