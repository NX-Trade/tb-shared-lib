import pandas as pd
import pytest

from tb_utils.risk import average_true_range, default_levels


def _pandas_atr(high, low, close, window=14):
    """The trade engine's original formula, kept here to prove the pure one matches it."""
    h, lo, c = pd.Series(high), pd.Series(low), pd.Series(close)
    prev = c.shift(1)
    tr = pd.concat([h - lo, (h - prev).abs(), (lo - prev).abs()], axis=1).max(axis=1)
    last = tr.rolling(window, min_periods=window).mean().dropna()
    return float(last.iloc[-1]) if not last.empty else 0.0


@pytest.mark.parametrize("n", [14, 15, 40])
def test_atr_matches_the_engines_pandas_formula(n):
    closes = [100 + (i % 7) * 1.5 - (i % 3) for i in range(n)]
    highs = [c + 1 + (i % 4) * 0.3 for i, c in enumerate(closes)]
    lows = [c - 1 - (i % 5) * 0.2 for i, c in enumerate(closes)]
    assert average_true_range(highs, lows, closes) == pytest.approx(
        _pandas_atr(highs, lows, closes)
    )


def test_atr_needs_a_full_window():
    assert average_true_range([2.0] * 13, [1.0] * 13, [1.5] * 13) == 0.0


def test_default_levels_put_the_stop_two_atr_away_and_the_target_at_two_r():
    assert default_levels(100.0, True, 2.5) == (95.0, 110.0)
    assert default_levels(100.0, False, 2.5) == (105.0, 90.0)
    assert default_levels(100.0, True, 0.0) is None
