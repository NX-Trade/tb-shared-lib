"""Chart structure from daily bars (pure): support/resistance zones, trendlines, Fibonacci levels, the trading
range, and the classic patterns (double top/bottom, head and shoulders, triangles).

Every rule is a fixed threshold in units of the bar's own ATR, so it works on a ₹100 stock, NIFTY and a future
alike. Output is plain JSON (dates as ISO strings) with the points needed to draw each object. Nothing here is a
trade signal: these patterns have weak or no edge on their own until a backtest says otherwise.
Bump ``PATTERNS_VERSION`` when a rule or threshold changes.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import combinations
from typing import Any, Optional

from tb_utils.stock_view.inputs import Bar
from tb_utils.stock_view.rules import atr, find_range

PATTERNS_VERSION = 1

PIVOT_K = (
    3  # a pivot high is the highest of the k bars before and after it (confirmed k bars later)
)
MAJOR_K = 5  # wider pivots for the Fibonacci swing
LOOKBACK = 250  # bars searched for support / resistance
TREND_LOOKBACK = 120  # bars searched for trendlines and patterns
ZONE_JOIN_ATR = 0.5  # pivots within this many ATRs form one support / resistance zone
MIN_ZONE_TOUCHES = 2
LEVELS_EACH_SIDE = 3
LINE_TOL_ATR = 0.3  # a pivot within this of a trendline touches it
LINE_BREAK_ATR = (
    0.25  # a close this far through a line before today disqualifies it (today's close = a break)
)
LINE_NEAR_ATR = 3.0  # a line further than this from today's close is no longer relevant
MIN_LINE_TOUCHES = 3
MIN_LINE_SPAN = 10  # bars between a line's first and last touch
FIB_LOOKBACK = 120
FIB_RATIOS = (0.0, 0.236, 0.382, 0.5, 0.618, 0.786, 1.0)
DOUBLE_EQUAL_ATR = 0.6  # the two tops (bottoms) differ by at most this
DOUBLE_DEPTH_ATR = 1.5  # the trough between them is at least this deep
DOUBLE_MIN_GAP = 5  # bars between the two tops
PATTERN_RECENT = 40  # the pattern's last point is within this many bars of today
HS_HEAD_ATR = 0.5  # the head stands this much above both shoulders
HS_SHOULDER_ATR = 1.0  # the shoulders differ by at most this
TRI_WINDOW = 60
TRI_FIT_ATR = 0.5
TRI_FLAT_ATR = 0.02  # a slope under this many ATRs per bar is flat
TRI_CONVERGE = 0.7  # width at the end at most this share of the width at the start


@dataclass(frozen=True)
class Pivot:
    i: int
    price: float
    high: bool


def _pt(bars: Sequence[Bar], i: int, price: float, role: Optional[str] = None) -> dict[str, Any]:
    out: dict[str, Any] = {"t": bars[i].day.isoformat(), "p": round(price, 2)}
    if role:
        out["role"] = role
    return out


def pivots(bars: Sequence[Bar], k: int = PIVOT_K) -> list[Pivot]:
    """Confirmed swing highs and lows, in time order (a bar can be both)."""
    out: list[Pivot] = []
    for i in range(k, len(bars) - k):
        left, right = bars[i - k : i], bars[i + 1 : i + 1 + k]
        if bars[i].high > max(b.high for b in left) and bars[i].high >= max(b.high for b in right):
            out.append(Pivot(i, bars[i].high, True))
        if bars[i].low < min(b.low for b in left) and bars[i].low <= min(b.low for b in right):
            out.append(Pivot(i, bars[i].low, False))
    return out


# ── Support / resistance ────────────────────────────────────────────────────


def levels(bars: Sequence[Bar], piv: list[Pivot], atr_v: float) -> list[dict[str, Any]]:
    """Zones where at least two swing points cluster, nearest few above (resistance) and below (support)."""
    start = max(0, len(bars) - LOOKBACK)
    pts = sorted((p for p in piv if p.i >= start), key=lambda p: p.price)
    clusters: list[list[Pivot]] = []
    for p in pts:
        if (
            clusters
            and p.price - sum(c.price for c in clusters[-1]) / len(clusters[-1])
            <= ZONE_JOIN_ATR * atr_v
        ):
            clusters[-1].append(p)
        else:
            clusters.append([p])
    price = bars[-1].close
    zones = []
    for c in clusters:
        if len(c) < MIN_ZONE_TOUCHES:
            continue
        mid = sum(p.price for p in c) / len(c)
        half = max((max(p.price for p in c) - min(p.price for p in c)) / 2, 0.15 * atr_v)
        last = max(c, key=lambda p: p.i)
        zones.append(
            {
                "kind": "RESISTANCE" if mid > price else "SUPPORT",
                "price": round(mid, 2),
                "low": round(mid - half, 2),
                "high": round(mid + half, 2),
                "touches": len(c),
                "first": bars[min(p.i for p in c)].day.isoformat(),
                "last": bars[last.i].day.isoformat(),
                "distance_pct": round((mid / price - 1) * 100, 2),
            }
        )
    above = sorted((z for z in zones if z["kind"] == "RESISTANCE"), key=lambda z: z["price"])[
        :LEVELS_EACH_SIDE
    ]
    below = sorted((z for z in zones if z["kind"] == "SUPPORT"), key=lambda z: -z["price"])[
        :LEVELS_EACH_SIDE
    ]
    return [*reversed(above), *below]


# ── Trendlines ──────────────────────────────────────────────────────────────


def _line(i0: int, p0: float, i1: int, p1: float):
    slope = (p1 - p0) / (i1 - i0)
    return slope, (lambda i: p0 + slope * (i - i0))


def trendline(
    bars: Sequence[Bar], piv: list[Pivot], atr_v: float, resistance: bool
) -> Optional[dict[str, Any]]:
    """The best line through swing highs (resistance) or lows (support): at least three touches, no close through
    it from its first touch until yesterday, and within LINE_NEAR_ATR of today's close. Ranked by touches, then by
    how recent its last touch is. ``broken`` = today's close went through it."""
    last = len(bars) - 1
    cand = [p for p in piv if p.high == resistance and p.i >= last - TREND_LOOKBACK]
    best = None
    for a, b in combinations(cand, 2):
        if b.i - a.i < 3:
            continue
        slope, at = _line(a.i, a.price, b.i, b.price)
        touches = [p for p in cand if p.i >= a.i and abs(p.price - at(p.i)) <= LINE_TOL_ATR * atr_v]
        if len(touches) < MIN_LINE_TOUCHES or touches[-1].i - touches[0].i < MIN_LINE_SPAN:
            continue
        sign = 1 if resistance else -1
        if any(sign * (bars[i].close - at(i)) > LINE_BREAK_ATR * atr_v for i in range(a.i, last)):
            continue
        if abs(bars[-1].close - at(last)) > LINE_NEAR_ATR * atr_v:
            continue
        score = (len(touches), touches[-1].i)
        if best is None or score > best[0]:
            best = (score, a, slope, at, touches)
    if best is None:
        return None
    _, a, slope, at, touches = best
    now = at(last)
    close = bars[-1].close
    broken = (
        (close > now + LINE_BREAK_ATR * atr_v)
        if resistance
        else (close < now - LINE_BREAK_ATR * atr_v)
    )
    return {
        "kind": "RESISTANCE" if resistance else "SUPPORT",
        "points": [_pt(bars, a.i, a.price), _pt(bars, last, now)],
        "touches": [_pt(bars, p.i, p.price) for p in touches],
        "slope_pct_per_day": round(slope / close * 100, 3),
        "value_today": round(now, 2),
        "broken": broken,
    }


# ── Fibonacci ───────────────────────────────────────────────────────────────


def fibonacci(bars: Sequence[Bar]) -> Optional[dict[str, Any]]:
    """Retracement levels of the last major swing: the highest high and lowest low of the last FIB_LOOKBACK bars,
    measured from whichever came last (a rise is retraced downward from its high, a fall upward from its low)."""
    window = range(max(0, len(bars) - FIB_LOOKBACK), len(bars))
    hi = max(window, key=lambda i: bars[i].high)
    lo = min(window, key=lambda i: bars[i].low)
    high, low = bars[hi].high, bars[lo].low
    if high <= low:
        return None
    up = lo < hi
    price = bars[-1].close
    out = []
    for r in FIB_RATIOS:
        level = high - r * (high - low) if up else low + r * (high - low)
        out.append({"ratio": r, "price": round(level, 2)})
    nearest = min(out, key=lambda x: abs(x["price"] - price))
    retraced = (high - price) / (high - low) if up else (price - low) / (high - low)
    return {
        "direction": "UP" if up else "DOWN",
        "swing_low": _pt(bars, lo, low),
        "swing_high": _pt(bars, hi, high),
        "levels": out,
        "nearest_ratio": nearest["ratio"],
        "retraced": round(retraced, 3),
    }


# ── Range ───────────────────────────────────────────────────────────────────


def _tests(window: Sequence[Bar], reached) -> int:
    runs, prev = 0, False
    for b in window:
        hit = reached(b)
        runs += hit and not prev
        prev = hit
    return runs


def trading_range(bars: Sequence[Bar], atr_v: float) -> Optional[dict[str, Any]]:
    """The range up to yesterday (stock view's rule), its tests, and where today's close stands."""
    prior = list(bars[:-1])
    rng = find_range(prior, atr(prior))
    if rng is None:
        return None
    window = [b for b in prior if b.day >= rng.start]
    close = bars[-1].close
    status = (
        "BREAKOUT_UP" if close > rng.ceiling else "BREAKDOWN" if close < rng.floor else "INSIDE"
    )
    return {
        "start": rng.start.isoformat(),
        "end": bars[-1].day.isoformat(),
        "sessions": rng.sessions,
        "floor": round(rng.floor, 2),
        "ceiling": round(rng.ceiling, 2),
        "floor_zone_high": round(rng.floor_zone_high, 2),
        "ceiling_zone_low": round(rng.ceiling_zone_low, 2),
        "ceiling_tests": _tests(window, lambda b: b.high >= rng.ceiling_zone_low),
        "floor_tests": _tests(window, lambda b: b.low <= rng.floor_zone_high),
        "position": round(rng.position(close), 2),
        "width_pct": round((rng.ceiling / rng.floor - 1) * 100, 2),
        "status": status,
    }


# ── Patterns ────────────────────────────────────────────────────────────────


def _status(
    bars: Sequence[Bar], after: int, neck_at, bearish: bool, invalid_at: float
) -> Optional[str]:
    """CONFIRMED once a close crosses the neckline after the pattern, FAILED if price runs past its extreme first,
    else FORMING."""
    for i in range(after + 1, len(bars)):
        c = bars[i].close
        if (c > invalid_at) if bearish else (c < invalid_at):
            return "FAILED"
        if (c < neck_at(i)) if bearish else (c > neck_at(i)):
            return "CONFIRMED"
    return "FORMING"


def doubles(bars: Sequence[Bar], piv: list[Pivot], atr_v: float) -> list[dict[str, Any]]:
    """The latest double top and double bottom, if the last two swing highs (lows) qualify."""
    out = []
    last = len(bars) - 1
    for top in (True, False):
        ext = [p for p in piv if p.high == top]
        if len(ext) < 2:
            continue
        a, b = ext[-2], ext[-1]
        if (
            b.i - a.i < DOUBLE_MIN_GAP
            or last - b.i > PATTERN_RECENT
            or abs(a.price - b.price) > DOUBLE_EQUAL_ATR * atr_v
        ):
            continue
        between = [p for p in piv if p.high != top and a.i < p.i < b.i]
        if not between:
            continue
        trough = min(between, key=lambda p: p.price) if top else max(between, key=lambda p: p.price)
        edge = min(a.price, b.price) if top else max(a.price, b.price)
        depth = (edge - trough.price) if top else (trough.price - edge)
        if depth < DOUBLE_DEPTH_ATR * atr_v:
            continue
        extreme = max(a.price, b.price) if top else min(a.price, b.price)
        neck = trough.price
        status = _status(
            bars, b.i, lambda _i, n=neck: n, top, extreme + (0.25 if top else -0.25) * atr_v
        )
        if status == "FAILED":
            continue
        height = abs(extreme - neck)
        out.append(
            {
                "name": "DOUBLE_TOP" if top else "DOUBLE_BOTTOM",
                "bias": -1 if top else 1,
                "status": status,
                "points": [
                    _pt(bars, a.i, a.price, "top 1" if top else "bottom 1"),
                    _pt(bars, trough.i, trough.price, "neck"),
                    _pt(bars, b.i, b.price, "top 2" if top else "bottom 2"),
                ],
                "neckline": [_pt(bars, trough.i, neck), _pt(bars, last, neck)],
                "target": round(neck - height if top else neck + height, 2),
                "invalidation": round(extreme, 2),
            }
        )
    return out


def head_shoulders(bars: Sequence[Bar], piv: list[Pivot], atr_v: float) -> list[dict[str, Any]]:
    """Head and shoulders on the last three swing highs (inverse: lows), neckline through the two troughs."""
    out = []
    last = len(bars) - 1
    for top in (True, False):
        ext = [p for p in piv if p.high == top]
        if len(ext) < 3:
            continue
        ls, hd, rs = ext[-3:]
        if last - rs.i > PATTERN_RECENT:
            continue
        head_above = (
            (hd.price - max(ls.price, rs.price)) if top else (min(ls.price, rs.price) - hd.price)
        )
        if head_above < HS_HEAD_ATR * atr_v:
            continue
        if abs(ls.price - rs.price) > HS_SHOULDER_ATR * atr_v:
            continue
        t1s = [p for p in piv if p.high != top and ls.i < p.i < hd.i]
        t2s = [p for p in piv if p.high != top and hd.i < p.i < rs.i]
        if not t1s or not t2s:
            continue
        pick = min if top else max
        t1 = pick(t1s, key=lambda p: p.price)
        t2 = pick(t2s, key=lambda p: p.price)
        _, neck_at = _line(t1.i, t1.price, t2.i, t2.price)
        status = _status(bars, rs.i, neck_at, top, hd.price)
        if status == "FAILED":
            continue
        height = abs(hd.price - neck_at(hd.i))
        out.append(
            {
                "name": "HEAD_AND_SHOULDERS" if top else "INVERSE_HEAD_AND_SHOULDERS",
                "bias": -1 if top else 1,
                "status": status,
                "points": [
                    _pt(bars, ls.i, ls.price, "left shoulder"),
                    _pt(bars, t1.i, t1.price, "neck"),
                    _pt(bars, hd.i, hd.price, "head"),
                    _pt(bars, t2.i, t2.price, "neck"),
                    _pt(bars, rs.i, rs.price, "right shoulder"),
                ],
                "neckline": [_pt(bars, t1.i, t1.price), _pt(bars, last, neck_at(last))],
                "target": round(neck_at(last) - height if top else neck_at(last) + height, 2),
                "invalidation": round(hd.price, 2),
            }
        )
    return out


def _fit(points: list[Pivot]):
    """Line through the first and last point; None if any point between is off it by more than TRI_FIT_ATR (in
    price units, checked by the caller)."""
    a, b = points[0], points[-1]
    return _line(a.i, a.price, b.i, b.price)


def triangle(bars: Sequence[Bar], piv: list[Pivot], atr_v: float) -> Optional[dict[str, Any]]:
    """Ascending (flat top, rising lows), descending (falling highs, flat bottom) or symmetric (both converging)
    from the last swing highs and lows of the last TRI_WINDOW bars."""
    last = len(bars) - 1
    hs = [p for p in piv if p.high and p.i >= last - TRI_WINDOW][-3:]
    ls = [p for p in piv if not p.high and p.i >= last - TRI_WINDOW][-3:]
    if (
        len(hs) < 2
        or len(ls) < 2
        or hs[-1].i - hs[0].i < MIN_LINE_SPAN
        or ls[-1].i - ls[0].i < MIN_LINE_SPAN
    ):
        return None
    if last - max(hs[-1].i, ls[-1].i) > PATTERN_RECENT:
        return None
    sh, top_at = _fit(hs)
    sl, bot_at = _fit(ls)
    if any(abs(p.price - top_at(p.i)) > TRI_FIT_ATR * atr_v for p in hs):
        return None
    if any(abs(p.price - bot_at(p.i)) > TRI_FIT_ATR * atr_v for p in ls):
        return None
    start = min(hs[0].i, ls[0].i)
    w0, w1 = top_at(start) - bot_at(start), top_at(last) - bot_at(last)
    if w0 <= 0 or w1 <= 0 or w1 > TRI_CONVERGE * w0:
        return None
    flat = TRI_FLAT_ATR * atr_v
    if abs(sh) <= flat and sl > flat:
        name, bias = "ASCENDING_TRIANGLE", 1
    elif sh < -flat and abs(sl) <= flat:
        name, bias = "DESCENDING_TRIANGLE", -1
    elif sh < -flat and sl > flat:
        name, bias = "SYMMETRIC_TRIANGLE", 0
    else:
        return None
    close = bars[-1].close
    status = (
        "BREAKOUT_UP"
        if close > top_at(last)
        else "BREAKDOWN"
        if close < bot_at(last)
        else "FORMING"
    )
    return {
        "name": name,
        "bias": bias,
        "status": status,
        "points": [_pt(bars, p.i, p.price, "high") for p in hs]
        + [_pt(bars, p.i, p.price, "low") for p in ls],
        "upper": [_pt(bars, hs[0].i, hs[0].price), _pt(bars, last, top_at(last))],
        "lower": [_pt(bars, ls[0].i, ls[0].price), _pt(bars, last, bot_at(last))],
        "target": (
            round(top_at(last) + w0, 2)
            if status == "BREAKOUT_UP"
            else round(bot_at(last) - w0, 2)
            if status == "BREAKDOWN"
            else None
        ),
        "invalidation": None,
    }


# ── Entry point ─────────────────────────────────────────────────────────────


def detect_patterns(bars: Sequence[Bar]) -> Optional[dict[str, Any]]:
    """Everything above for daily ``bars`` (oldest first, completed sessions). None with too little history."""
    bars = list(bars)
    if len(bars) < 40:
        return None
    atr_v = atr(bars)
    if not atr_v:
        return None
    piv = pivots(bars)
    patterns = [*doubles(bars, piv, atr_v), *head_shoulders(bars, piv, atr_v)]
    tri = triangle(bars, piv, atr_v)
    if tri:
        patterns.append(tri)
    return {
        "version": PATTERNS_VERSION,
        "as_of": bars[-1].day.isoformat(),
        "close": round(bars[-1].close, 2),
        "atr": round(atr_v, 2),
        "levels": levels(bars, piv, atr_v),
        "trendlines": [
            t for t in (trendline(bars, piv, atr_v, True), trendline(bars, piv, atr_v, False)) if t
        ],
        "fibonacci": fibonacci(bars),
        "range": trading_range(bars, atr_v),
        "patterns": patterns,
    }
