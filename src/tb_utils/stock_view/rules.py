"""The stock view's rules: each one turns stored data into a statement with a bias and its numbers.

Pure functions. A statement's ``bias`` is +1 (bullish), -1 (bearish) or 0 (context); the view then
sorts statements into "for" and "against" the question it asks (a breakout above the range, a
breakdown below it). Thresholds are named constants here so the backtest and the jobs use the same
ones; changing any of them means bumping ``VIEW_VERSION`` in :mod:`tb_utils.stock_view.view`.
"""

import datetime as dt
from dataclasses import dataclass, field
from statistics import mean, median
from typing import Any, Optional

from tb_utils.stock_view.inputs import (
    Bar,
    BlockDeal,
    Filing,
    FuturesDay,
    LiveState,
    OptionSnapshot,
)
from tb_utils.utils.fno_buildup import OIBuildupEnum, classify_oi_buildup

ATR_DAYS = 14
RANGE_MIN_SESSIONS = 10
RANGE_MAX_SESSIONS = 60
RANGE_MAX_ATR = 3.5  # a range is at most this many ATRs from its lowest low to its highest high
ZONE_ATR = 1.0  # the ceiling / floor zone is this many ATRs deep, at most a quarter of the range
EDGE_SHARE = 0.25  # the top or bottom quarter of the range counts as "testing" that edge
MIN_REJECTIONS = 2
SWING_LEFT, SWING_RIGHT = 2, 1  # a swing low is lower than 2 sessions before it and 1 after
SWING_MARGIN_ATR = 0.25  # successive swings must differ by this much to count as rising / falling
RS_LONG_DAYS, RS_SHORT_DAYS = 20, 5
RS_LONG_PCT, RS_SHORT_PCT = 2.0, 1.5
DELIVERY_AVG_DAYS = 20
DELIVERY_HIGH_RATIO, DELIVERY_LOW_RATIO = 1.2, 0.7
# High delivery reads as real buyers/sellers only on a clear move (at least this share of the stock's typical absolute
# daily move over the same 20 sessions) on volume that is not light (at least this share of its 20-session median).
DELIVERY_MOVE_SHARE, DELIVERY_LIGHT_VOLUME = 0.5, 0.7
BLOCK_DEAL_DAYS, BLOCK_DEALS_SHOWN = (
    30,
    2,
)  # block deals of the last 30 days, the two largest (context only)
OI_BUILT_PCT = 10.0
COIL_RATIO = 0.75
VOLUME_AVG_DAYS = 20
VOLUME_CONFIRM_RATIO = 2.0
WALL_SEARCH_PCT = 5.0
PCR_LOW, PCR_HIGH = 0.7, 1.3
NEWS_DAYS = 30
NEWS_MIN_COUNT = 2
NEWS_FLAT_PCT, NEWS_MOVED_PCT = 1.5, 5.0
MARKET_DAYS, MARKET_PCT = 5, 1.5
BOOK_RATIO = 1.5


@dataclass
class Statement:
    rule: str
    bias: int  # +1 bullish, -1 bearish, 0 context
    params: dict[str, Any] = field(default_factory=dict)


@dataclass
class Range:
    start: dt.date
    sessions: int
    floor: float
    ceiling: float
    floor_day: dt.date
    ceiling_day: dt.date
    zone: float  # depth of the ceiling and floor zones (ATR x ZONE_ATR)

    @property
    def ceiling_zone_low(self) -> float:
        return self.ceiling - self.zone

    @property
    def floor_zone_high(self) -> float:
        return self.floor + self.zone

    def position(self, price: float) -> float:
        """0 at the floor, 1 at the ceiling (outside the range: below 0 / above 1)."""
        width = self.ceiling - self.floor
        return (price - self.floor) / width if width > 0 else 0.5


# ── Price structure ─────────────────────────────────────────────────────────


def atr(bars: list[Bar], days: int = ATR_DAYS) -> Optional[float]:
    """Simple average true range of the last ``days`` sessions."""
    if len(bars) < days + 1:
        return None
    trs = []
    for prev, bar in zip(bars[-days - 1 : -1], bars[-days:], strict=True):
        trs.append(max(bar.high - bar.low, abs(bar.high - prev.close), abs(bar.low - prev.close)))
    return mean(trs)


def find_range(bars: list[Bar], atr_value: Optional[float]) -> Optional[Range]:
    """The longest run of recent sessions (10-60) whose highest high and lowest low stay within
    ``RANGE_MAX_ATR`` ATRs. None when even the last 10 sessions are wider: the stock is trending."""
    if not atr_value or len(bars) < RANGE_MIN_SESSIONS:
        return None
    limit = RANGE_MAX_ATR * atr_value
    best: Optional[int] = None
    hi = lo = None
    for k in range(1, min(RANGE_MAX_SESSIONS, len(bars)) + 1):
        bar = bars[-k]
        hi = bar.high if hi is None else max(hi, bar.high)
        lo = bar.low if lo is None else min(lo, bar.low)
        if hi - lo > limit:
            break
        if k >= RANGE_MIN_SESSIONS:
            best = k
    if best is None:
        return None
    window = bars[-best:]
    top = max(window, key=lambda b: b.high)
    bottom = min(window, key=lambda b: b.low)
    return Range(
        start=window[0].day,
        sessions=best,
        floor=bottom.low,
        ceiling=top.high,
        floor_day=bottom.day,
        ceiling_day=top.day,
        zone=min(ZONE_ATR * atr_value, EDGE_SHARE * (top.high - bottom.low)),
    )


def _touches(window: list[Bar], reached) -> list[list[Bar]]:
    """Runs of consecutive sessions that reached a zone: one run is one test of it."""
    runs: list[list[Bar]] = []
    previous = False
    for bar in window:
        hit = reached(bar)
        if hit and previous:
            runs[-1].append(bar)
        elif hit:
            runs.append([bar])
        previous = hit
    return runs


def ceiling_rejections(bars: list[Bar], rng: Range) -> Optional[Statement]:
    """Tests of the ceiling zone (runs of sessions reaching it) that the price left again.

    A run can only end downward (the ceiling is the range's highest high), so every finished run
    is a rejection; a run still going on the last session is undecided and not counted."""
    window = [b for b in bars if b.day >= rng.start]
    tests = _touches(window, lambda b: b.high >= rng.ceiling_zone_low)
    rejected = [max(run, key=lambda b: b.high) for run in tests if run[-1] is not window[-1]]
    if len(rejected) < MIN_REJECTIONS:
        return None
    last = rejected[-1]
    return Statement(
        "RANGE_CEILING_REJECTIONS",
        -1,
        {
            "count": len(rejected),
            "tests": len(tests),
            "zone_low": rng.ceiling_zone_low,
            "ceiling": rng.ceiling,
            "since": rng.start,
            "last_day": last.day,
            "last_high": last.high,
            "last_close": last.close,
        },
    )


def floor_holds(bars: list[Bar], rng: Range) -> Optional[Statement]:
    """Tests of the floor zone that the price left again (upward: the floor is the lowest low)."""
    window = [b for b in bars if b.day >= rng.start]
    tests = _touches(window, lambda b: b.low <= rng.floor_zone_high)
    held = [min(run, key=lambda b: b.low) for run in tests if run[-1] is not window[-1]]
    if len(held) < MIN_REJECTIONS:
        return None
    last = held[-1]
    return Statement(
        "RANGE_FLOOR_HOLDS",
        +1,
        {
            "count": len(held),
            "tests": len(tests),
            "zone_high": rng.floor_zone_high,
            "floor": rng.floor,
            "since": rng.start,
            "last_day": last.day,
            "last_low": last.low,
            "last_close": last.close,
        },
    )


def swing_points(bars: list[Bar], lows: bool) -> list[tuple[dt.date, float]]:
    """Swing lows (or highs): lower (higher) than the 2 sessions before and the 1 after."""
    out = []
    for i in range(SWING_LEFT, len(bars) - SWING_RIGHT):
        v = bars[i].low if lows else bars[i].high
        before = [bars[j].low if lows else bars[j].high for j in range(i - SWING_LEFT, i)]
        after = [bars[j].low if lows else bars[j].high for j in range(i + 1, i + 1 + SWING_RIGHT)]
        if lows and v < min(before) and v <= min(after):
            out.append((bars[i].day, v))
        if not lows and v > max(before) and v >= max(after):
            out.append((bars[i].day, v))
    return out


def swing_trend(bars: list[Bar], atr_value: Optional[float], lows: bool) -> Optional[Statement]:
    """The last three swing lows (or highs) all rising or all falling by a quarter ATR or more."""
    if not atr_value:
        return None
    points = swing_points(bars[-RANGE_MAX_SESSIONS:], lows)[-3:]
    if len(points) < 3:
        return None
    margin = SWING_MARGIN_ATR * atr_value
    steps = [b[1] - a[1] for a, b in zip(points, points[1:], strict=False)]
    params = {"points": [{"day": d, "price": p} for d, p in points]}
    if all(s >= margin for s in steps):
        return Statement("HIGHER_LOWS" if lows else "HIGHER_HIGHS", +1, params)
    if all(s <= -margin for s in steps):
        return Statement("LOWER_LOWS" if lows else "LOWER_HIGHS", -1, params)
    return None


def coil(bars: list[Bar]) -> Optional[Statement]:
    """Recent sessions narrower and quieter than usual: a coil (context, no direction)."""
    if len(bars) < 50:
        return None
    short_atr, long_atr = atr(bars, 5), atr(bars, 20)
    vol_short = mean(b.volume for b in bars[-10:])
    vol_long = mean(b.volume for b in bars[-50:])
    if not short_atr or not long_atr or not vol_long:
        return None
    range_ratio, volume_ratio = short_atr / long_atr, vol_short / vol_long
    if range_ratio > COIL_RATIO and volume_ratio > COIL_RATIO:
        return None
    return Statement("COIL", 0, {"range_ratio": range_ratio, "volume_ratio": volume_ratio})


# ── Relative strength and the market ───────────────────────────────────────


def _return_pct(closes: list[float]) -> Optional[float]:
    return (closes[-1] / closes[0] - 1) * 100 if len(closes) >= 2 and closes[0] else None


def relative_strength(
    bars: list[Bar], index_closes: dict[dt.date, float], live: Optional[LiveState]
) -> Optional[Statement]:
    """Return against NIFTY over 20 and 5 sessions (including today's move when live)."""
    paired = [(b.close, index_closes[b.day]) for b in bars if b.day in index_closes]
    if len(paired) < RS_LONG_DAYS + 1:
        return None
    stock = [p[0] for p in paired]
    index = [p[1] for p in paired]
    if live and live.index_change_pct is not None:
        stock.append(live.price)
        index.append(index[-1] * (1 + live.index_change_pct / 100))
    long_excess = _return_pct(stock[-RS_LONG_DAYS - 1 :]) - _return_pct(index[-RS_LONG_DAYS - 1 :])
    short_excess = _return_pct(stock[-RS_SHORT_DAYS - 1 :]) - _return_pct(
        index[-RS_SHORT_DAYS - 1 :]
    )
    params = {"excess_20_pct": long_excess, "excess_5_pct": short_excess}
    if long_excess >= RS_LONG_PCT or short_excess >= RS_SHORT_PCT:
        return Statement("STRONGER_THAN_NIFTY", +1, params)
    if long_excess <= -RS_LONG_PCT or short_excess <= -RS_SHORT_PCT:
        return Statement("WEAKER_THAN_NIFTY", -1, params)
    return None


def market(
    index_closes: dict[dt.date, float], live: Optional[LiveState], regime: Optional[str]
) -> list[Statement]:
    """NIFTY over the last 5 sessions (and today), plus the HMM regime as context."""
    out: list[Statement] = []
    closes = [index_closes[d] for d in sorted(index_closes)]
    if len(closes) > MARKET_DAYS:
        series = closes[-MARKET_DAYS - 1 :]
        if live and live.index_change_pct is not None:
            series = series[1:] + [series[-1] * (1 + live.index_change_pct / 100)]
        change = _return_pct(series)
        if change is not None and change >= MARKET_PCT:
            out.append(Statement("MARKET_TAILWIND", +1, {"change_pct": change}))
        elif change is not None and change <= -MARKET_PCT:
            out.append(Statement("MARKET_HEADWIND", -1, {"change_pct": change}))
    if regime:
        out.append(Statement("REGIME", 0, {"regime": regime.title()}))
    return out


# ── Futures, delivery, order book ───────────────────────────────────────────


def futures_flow(
    bars: list[Bar], futures: list[FuturesDay], live: Optional[LiveState]
) -> Optional[Statement]:
    """Today's (live) or the last session's price and futures-OI move, as a build-up state."""
    if live and live.futures_oi_change is not None and bars:
        price_change = live.price - bars[-1].close
        base = futures[-1].oi if futures else None
        state = classify_oi_buildup(price_change, live.futures_oi_change)
        day: Any = "today"
        oi_pct = live.futures_oi_change / base * 100 if base else None
        price_pct = price_change / bars[-1].close * 100
    else:
        if len(futures) < 2 or len(bars) < 2:
            return None
        closes = {b.day: b.close for b in bars}
        last, prev = futures[-1], futures[-2]
        if last.day not in closes or prev.day not in closes:
            return None
        price_change = closes[last.day] - closes[prev.day]
        state = classify_oi_buildup(price_change, last.oi - prev.oi)
        day = last.day
        oi_pct = (last.oi - prev.oi) / prev.oi * 100 if prev.oi else None
        price_pct = price_change / closes[prev.day] * 100
    if state is None:
        return None
    return Statement(
        state.value,
        +1 if state.is_bullish else -1,
        {"day": day, "oi_pct": oi_pct, "price_pct": price_pct},
    )


def oi_built_in_range(futures: list[FuturesDay], rng: Optional[Range]) -> Optional[Statement]:
    """Futures OI that grew a lot while the price went sideways: many positions already open."""
    if not rng:
        return None
    inside = [f for f in futures if f.day >= rng.start]
    if len(inside) < 2 or not inside[0].oi:
        return None
    change = (inside[-1].oi - inside[0].oi) / inside[0].oi * 100
    if abs(change) < OI_BUILT_PCT:
        return None
    return Statement(
        "OI_BUILT_IN_RANGE" if change > 0 else "OI_SHED_IN_RANGE",
        0,
        {"change_pct": change, "from_oi": inside[0].oi, "to_oi": inside[-1].oi, "since": rng.start},
    )


def delivery(bars: list[Bar], delivery_pct: dict[dt.date, float]) -> Optional[Statement]:
    """The last session's delivery % against its 20-session average."""
    days = [b.day for b in bars if b.day in delivery_pct]
    if len(days) < DELIVERY_AVG_DAYS + 1 or len(bars) < 2:
        return None
    last_day = days[-1]
    average = mean(delivery_pct[d] for d in days[-DELIVERY_AVG_DAYS - 1 : -1])
    if not average:
        return None
    last = delivery_pct[last_day]
    ratio = last / average
    idx = [b.day for b in bars].index(last_day)
    if idx == 0:
        return None
    change_pct = (bars[idx].close / bars[idx - 1].close - 1) * 100
    params = {"day": last_day, "pct": last, "average_pct": average, "change_pct": change_pct}
    if ratio >= DELIVERY_HIGH_RATIO:
        window = bars[max(0, idx - DELIVERY_AVG_DAYS) : idx + 1]
        moves = [
            abs(b.close / a.close - 1) * 100
            for a, b in zip(window[:-1], window[1:], strict=True)
            if a.close
        ]
        typical = mean(moves[:-1]) if len(moves) > 1 else 0.0
        volumes = [b.volume for b in window[:-1] if b.volume]
        usual_volume = median(volumes) if volumes else 0.0
        if usual_volume and bars[idx].volume < DELIVERY_LIGHT_VOLUME * usual_volume:
            params["volume_ratio"] = bars[idx].volume / usual_volume
            return Statement("DELIVERY_HIGH_LIGHT_VOLUME", 0, params)
        if typical and abs(change_pct) < DELIVERY_MOVE_SHARE * typical:
            params["typical_move_pct"] = typical
            return Statement("DELIVERY_HIGH_NO_MOVE", 0, params)
        up = change_pct > 0
        return Statement(
            "DELIVERY_HIGH_UP" if up else "DELIVERY_HIGH_DOWN", +1 if up else -1, params
        )
    if ratio <= DELIVERY_LOW_RATIO:
        return Statement("DELIVERY_LOW", 0, params)
    return None


def block_deals(
    deals: list[BlockDeal], shares_outstanding: Optional[float], today: dt.date
) -> list[Statement]:
    """The largest block deals of the last 30 days, one line per client, side and day. Context: no bias."""
    since = today - dt.timedelta(days=BLOCK_DEAL_DAYS)
    grouped: dict[tuple[str, str, dt.date], list[BlockDeal]] = {}
    for d in deals:
        if since <= d.day <= today and d.quantity > 0 and d.price > 0 and d.side in ("BUY", "SELL"):
            grouped.setdefault((d.client, d.side, d.day), []).append(d)
    lines = []
    for (client, side, day), group in grouped.items():
        quantity = sum(d.quantity for d in group)
        value = sum(d.quantity * d.price for d in group)
        params: dict[str, Any] = {
            "client": client.strip().title(),
            "quantity": quantity,
            "avg_price": value / quantity,
            "value_cr": value / 1e7,
            "day": day,
        }
        key = "BLOCK_SOLD" if side == "SELL" else "BLOCK_BOUGHT"
        if shares_outstanding:
            params["stake_pct"] = quantity / shares_outstanding * 100
        else:
            key += "_NO_STAKE"
        lines.append((value, day, Statement(key, 0, params)))
    lines.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [stmt for _, _, stmt in lines[:BLOCK_DEALS_SHOWN]]


def order_book(live: Optional[LiveState]) -> Optional[Statement]:
    """Pending sellers against buyers in the near-month futures book (intraday only)."""
    if not live or not live.buy_qty or not live.sell_qty:
        return None
    params = {"buy_qty": live.buy_qty, "sell_qty": live.sell_qty}
    if live.sell_qty / live.buy_qty >= BOOK_RATIO:
        return Statement("BOOK_SELLERS_HEAVY", -1, params)
    if live.buy_qty / live.sell_qty >= BOOK_RATIO:
        return Statement("BOOK_BUYERS_HEAVY", +1, params)
    return None


def volume_ratio(
    bars: list[Bar], futures: list[FuturesDay], live: Optional[LiveState]
) -> Optional[float]:
    """Last session's volume over its 20-session median; live: the futures volume pace so far.

    A median, not a mean: the rollover week multiplies futures volume several times over.
    The live pace assumes volume spreads evenly over the session (it is heavier at the open)."""
    if live:
        history = [f.volume for f in futures[-VOLUME_AVG_DAYS:] if f.volume]
        if not history or not live.futures_volume or not live.session_fraction:
            return None
        return live.futures_volume / (median(history) * max(live.session_fraction, 0.05))
    if len(bars) < VOLUME_AVG_DAYS + 1:
        return None
    usual = median(b.volume for b in bars[-VOLUME_AVG_DAYS - 1 : -1])
    return bars[-1].volume / usual if usual else None


# ── Options ─────────────────────────────────────────────────────────────────


@dataclass
class Walls:
    call_wall: Optional[Any] = None  # StrikeRow
    put_wall: Optional[Any] = None
    new_calls: Optional[Any] = None
    new_puts: Optional[Any] = None


def option_walls(options: Optional[OptionSnapshot]) -> Walls:
    """Biggest call OI at/above spot, biggest put OI at/below, and where OI is being added most."""
    if not options or not options.rows:
        return Walls()
    spot, band = options.spot, options.spot * WALL_SEARCH_PCT / 100
    above = [r for r in options.rows if spot * 0.995 <= r.strike <= spot + band and r.ce_oi]
    below = [r for r in options.rows if spot - band <= r.strike <= spot * 1.005 and r.pe_oi]
    calls_added = [r for r in above if (r.ce_chg or 0) > 0]
    puts_added = [r for r in below if (r.pe_chg or 0) > 0]
    return Walls(
        call_wall=max(above, key=lambda r: r.ce_oi, default=None),
        put_wall=max(below, key=lambda r: r.pe_oi, default=None),
        new_calls=max(calls_added, key=lambda r: r.ce_chg, default=None),
        new_puts=max(puts_added, key=lambda r: r.pe_chg, default=None),
    )


def option_statements(options: Optional[OptionSnapshot], walls: Walls) -> list[Statement]:
    out: list[Statement] = []
    if not options:
        return out
    cw, pw = walls.call_wall, walls.put_wall
    if cw:
        adding = (cw.ce_chg or 0) >= 0
        out.append(
            Statement(
                "CALL_WALL" if adding else "CALL_WALL_SHEDDING",
                -1 if adding else +1,
                {"strike": cw.strike, "oi": cw.ce_oi, "change": cw.ce_chg or 0},
            )
        )
    nc = walls.new_calls
    if nc and (not cw or nc.strike != cw.strike):
        out.append(Statement("NEW_CALLS", -1, {"strike": nc.strike, "change": nc.ce_chg}))
    if pw:
        adding = (pw.pe_chg or 0) >= 0
        out.append(
            Statement(
                "PUT_WALL" if adding else "PUT_WALL_SHEDDING",
                +1 if adding else -1,
                {"strike": pw.strike, "oi": pw.pe_oi, "change": pw.pe_chg or 0},
            )
        )
    np_ = walls.new_puts
    if np_ and (not pw or np_.strike != pw.strike):
        out.append(Statement("NEW_PUTS", +1, {"strike": np_.strike, "change": np_.pe_chg}))
    if options.pcr is not None:
        if options.pcr < PCR_LOW:
            out.append(Statement("PCR_LOW", -1, {"pcr": options.pcr}))
        elif options.pcr > PCR_HIGH:
            out.append(Statement("PCR_HIGH", +1, {"pcr": options.pcr}))
    return out


def strike_near(options: Optional[OptionSnapshot], level: float):
    """The listed strike closest to a price level (the one a breakout has to get through)."""
    if not options or not options.rows:
        return None
    return min(options.rows, key=lambda r: abs(r.strike - level))


def implied_move(options: Optional[OptionSnapshot]) -> Optional[dict[str, Any]]:
    """The ATM straddle: what the option market prices as the move by expiry."""
    if not options:
        return None
    priced = [r for r in options.rows if r.ce_ltp and r.pe_ltp]
    if not priced:
        return None
    atm = min(priced, key=lambda r: abs(r.strike - options.spot))
    straddle = atm.ce_ltp + atm.pe_ltp
    return {
        "expiry": options.expiry,
        "strike": atm.strike,
        "straddle": straddle,
        "pct": straddle / options.spot * 100,
        "low": options.spot - straddle,
        "high": options.spot + straddle,
    }


# ── News against the price ─────────────────────────────────────────────────


def news_reaction(
    bars: list[Bar], filings: list[Filing], price: float, today: dt.date
) -> Optional[Statement]:
    """Several positive (negative) filings and how the price answered them."""
    since = today - dt.timedelta(days=NEWS_DAYS)
    for direction, bias_if_flat, bias_if_moved in (("POSITIVE", -1, +1), ("NEGATIVE", +1, -1)):
        relevant = sorted(
            (
                f
                for f in filings
                if f.day >= since
                and f.direction == direction
                and f.materiality in ("HIGH", "MEDIUM")
            ),
            key=lambda f: f.day,
        )
        if len(relevant) < NEWS_MIN_COUNT:
            continue
        before = [b for b in bars if b.day < relevant[0].day]
        if not before:
            continue
        change = (price / before[-1].close - 1) * 100
        signed = change if direction == "POSITIVE" else -change
        biggest = next((f for f in reversed(relevant) if f.materiality == "HIGH"), relevant[-1])
        params = {
            "count": len(relevant),
            "since": relevant[0].day,
            "change_pct": change,
            "example": biggest.headline,
        }
        if signed <= NEWS_FLAT_PCT:
            return Statement(f"{direction}_NEWS_IGNORED", bias_if_flat, params)
        if signed >= NEWS_MOVED_PCT:
            return Statement(f"{direction}_NEWS_FOLLOWED", bias_if_moved, params)
    return None


def sma(bars: list[Bar], days: int) -> Optional[float]:
    return mean(b.close for b in bars[-days:]) if len(bars) >= days else None


def buildup_state(stmt: Optional[Statement]) -> Optional[OIBuildupEnum]:
    try:
        return OIBuildupEnum(stmt.rule) if stmt else None
    except ValueError:
        return None
