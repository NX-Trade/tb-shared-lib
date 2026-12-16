"""Chart patterns from synthetic daily bars: each rule fires on the shape it names and not on noise."""

import datetime as dt

from tb_utils.chart_patterns import detect_patterns
from tb_utils.chart_patterns.detect import fibonacci, pivots
from tb_utils.stock_view.inputs import Bar


def _bars(closes, spread=1.0):
    start = dt.date(2026, 1, 1)
    out, prev = [], closes[0]
    for i, c in enumerate(closes):
        out.append(
            Bar(
                start + dt.timedelta(days=i),
                prev,
                max(prev, c) + spread,
                min(prev, c) - spread,
                c,
                1e5,
            )
        )
        prev = c
    return out


def _path(*legs):
    """Straight legs between (bars, price) points, e.g. _path((0, 100), (10, 120))."""
    pts = []
    for (i0, p0), (i1, p1) in zip(legs, legs[1:], strict=False):
        for i in range(i0, i1):
            pts.append(p0 + (p1 - p0) * (i - i0) / (i1 - i0))
    pts.append(legs[-1][1])
    return pts


def test_double_top_is_found_with_its_neckline_and_target():
    closes = _path((0, 100), (30, 100), (45, 130), (55, 112), (65, 130), (72, 120))
    out = detect_patterns(_bars(closes))
    tops = [p for p in out["patterns"] if p["name"] == "DOUBLE_TOP"]
    assert tops, out["patterns"]
    top = tops[0]
    assert top["status"] == "FORMING" and top["bias"] == -1
    neck = top["points"][1]["p"]
    assert 110 < neck < 113
    assert top["target"] < neck


def test_a_double_top_whose_neckline_breaks_is_confirmed():
    closes = _path((0, 100), (30, 100), (45, 130), (55, 112), (65, 130), (80, 104))
    tops = [p for p in detect_patterns(_bars(closes))["patterns"] if p["name"] == "DOUBLE_TOP"]
    assert tops and tops[0]["status"] == "CONFIRMED"


def test_range_reports_its_edges_tests_and_position():
    swing = []
    for _ in range(4):
        swing += _path((0, 100), (5, 106), (10, 100))[
            :-1
        ]  # within 3.5 ATR: a range by the stock view's rule
    closes = _path((0, 80), (30, 100))[:-1] + swing + [102.5]
    rng = detect_patterns(_bars(closes, spread=0.5))["range"]
    assert rng is not None and rng["status"] == "INSIDE"
    assert rng["ceiling_tests"] >= 3 and rng["floor_tests"] >= 3
    assert 0.3 < rng["position"] < 0.6


def test_support_and_resistance_sit_on_either_side_of_the_price():
    swing = []
    for _ in range(6):
        swing += _path((0, 100), (6, 112), (12, 100))[:-1]
    out = detect_patterns(_bars(_path((0, 90), (20, 100))[:-1] + swing + [106.0]))
    kinds = {z["kind"]: z for z in out["levels"]}
    assert kinds["RESISTANCE"]["price"] > 106 > kinds["SUPPORT"]["price"]
    assert kinds["RESISTANCE"]["touches"] >= 2


def test_fibonacci_retraces_the_last_rise_from_its_high():
    bars = _bars(_path((0, 100), (40, 200), (50, 162)))
    fib = fibonacci(bars)
    assert fib["direction"] == "UP"
    assert {lv["ratio"]: lv["price"] for lv in fib["levels"]}[0.5] == fib["swing_high"][
        "p"
    ] - 0.5 * (fib["swing_high"]["p"] - fib["swing_low"]["p"])
    assert 0.3 < fib["retraced"] < 0.45


def test_rising_trendline_through_higher_lows():
    closes = []
    for k in range(6):
        base = 100 + 4 * k
        closes += _path((0, base), (5, base + 10), (10, base + 4))[:-1]
    out = detect_patterns(_bars(closes + [closes[-1] + 1], spread=0.3))
    support = [t for t in out["trendlines"] if t["kind"] == "SUPPORT"]
    assert support and support[0]["slope_pct_per_day"] > 0 and not support[0]["broken"]


def test_too_little_history_gives_nothing_and_pivots_need_both_sides():
    assert detect_patterns(_bars([100.0] * 20)) is None
    bars = _bars(_path((0, 100), (5, 110), (10, 100)))
    assert [p.i for p in pivots(bars) if p.high] == [5]
