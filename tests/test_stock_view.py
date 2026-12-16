"""Stock view: each rule on hand-made bars, the wording catalog, and LT's real data of 15 Dec 2026."""

import datetime as dt
import json
import re
import string
from pathlib import Path

import pytest

from tb_utils.stock_view import (
    DAILY,
    INTRADAY,
    VIEW_VERSION,
    Bar,
    BlockDeal,
    Filing,
    FuturesDay,
    LiveState,
    OptionSnapshot,
    StockViewInputs,
    StrikeRow,
    build_stock_view,
    rules,
    wording,
)
from tb_utils.stock_view.view import fmt_qty, render

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
FIXTURE = Path(__file__).parent / "fixtures" / "stock_view" / "lt_2026_12_15.json"


def days(n: int, end: dt.date = dt.date(2026, 12, 14)) -> list[dt.date]:
    """n weekdays ending on ``end``."""
    out, d = [], end
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= dt.timedelta(days=1)
    return out[::-1]


def bars_from(closes: list[float], spread: float = 10.0, volume: float = 1000.0) -> list[Bar]:
    return [
        Bar(d, c, c + spread, c - spread, c, volume)
        for d, c in zip(days(len(closes)), closes, strict=True)
    ]


def trend(n: int, start: float, step: float) -> list[float]:
    return [start + i * step for i in range(n)]


def ranging(n: int, low: float = 980.0, high: float = 1020.0) -> list[float]:
    """Closes bouncing between low and high every 4 sessions."""
    cycle = [low, (low + high) / 2, high, (low + high) / 2]
    return [cycle[i % 4] for i in range(n)]


# ── Rules ───────────────────────────────────────────────────────────────────


def test_atr_needs_enough_history():
    assert rules.atr(bars_from([100.0] * 10)) is None
    assert rules.atr(bars_from([100.0] * 20)) == pytest.approx(20.0)


def test_a_range_is_found_after_a_trend_and_a_trend_has_none():
    bars = bars_from(trend(60, 300, 5) + ranging(30, 1080, 1120))
    rng = rules.find_range(bars, rules.atr(bars))
    assert rng is not None
    assert rng.sessions == 30
    assert rng.floor == pytest.approx(1070)
    assert rng.ceiling == pytest.approx(1130)

    up = bars_from(trend(90, 500, 15))
    assert rules.find_range(up, rules.atr(up)) is None


def test_ceiling_rejections_count_runs_not_sessions():
    closes = trend(60, 300, 5) + ranging(28, 1080, 1120)
    bars = bars_from(closes)
    rng = rules.find_range(bars, rules.atr(bars))
    stmt = rules.ceiling_rejections(bars, rng)
    assert stmt is not None and stmt.bias == -1
    runs = rules._touches(
        [b for b in bars if b.day >= rng.start], lambda b: b.high >= rng.ceiling_zone_low
    )
    assert stmt.params["tests"] == len(runs)
    assert stmt.params["count"] <= stmt.params["tests"]


def test_floor_holds_are_bullish():
    bars = bars_from(trend(60, 300, 5) + ranging(28, 1080, 1120))
    rng = rules.find_range(bars, rules.atr(bars))
    stmt = rules.floor_holds(bars, rng)
    assert stmt is not None and stmt.bias == +1 and stmt.params["count"] >= 2


def test_higher_lows_and_lower_highs():
    lows = [100, 98, 95, 99, 103, 101, 99, 104, 108, 105, 103, 107, 112, 110]
    bars = [Bar(d, c, c + 3, c, c, 1) for d, c in zip(days(len(lows)), lows, strict=True)]
    stmt = rules.swing_trend(bars, 2.0, lows=True)
    assert stmt is not None and stmt.rule == "HIGHER_LOWS"
    assert [p["price"] for p in stmt.params["points"]] == [95, 99, 103]

    highs = [100, 102, 105, 101, 97, 99, 101, 96, 92, 95, 97, 93, 88, 90]
    bars = [Bar(d, c, c, c - 3, c, 1) for d, c in zip(days(len(highs)), highs, strict=True)]
    stmt = rules.swing_trend(bars, 2.0, lows=False)
    assert stmt is not None and stmt.rule == "LOWER_HIGHS" and stmt.bias == -1


def test_coil_wants_narrow_or_quiet_sessions():
    wide = [Bar(d, 100, 110, 90, 100, 1000) for d in days(60)]
    assert rules.coil(wide) is None
    narrow = wide[:-10] + [Bar(d, 100, 102, 98, 100, 400) for d in days(10)]
    narrow = [
        Bar(d, b.open, b.high, b.low, b.close, b.volume)
        for d, b in zip(days(60), narrow, strict=True)
    ]
    stmt = rules.coil(narrow)
    assert stmt is not None and stmt.bias == 0 and stmt.params["range_ratio"] < 0.75


def test_relative_strength_against_nifty_including_today():
    bars = bars_from(trend(30, 100, 1))  # +29% over 30 sessions
    flat_index = {b.day: 20000.0 for b in bars}
    stmt = rules.relative_strength(bars, flat_index, None)
    assert stmt.rule == "STRONGER_THAN_NIFTY"

    bars = bars_from([100.0] * 30)
    stmt = rules.relative_strength(bars, flat_index, LiveState(price=97.0, index_change_pct=0.0))
    assert stmt.rule == "WEAKER_THAN_NIFTY" and stmt.params["excess_5_pct"] == pytest.approx(-3.0)


def test_futures_flow_daily_and_live():
    bars = bars_from([100.0, 102.0])
    fut = [FuturesDay(bars[0].day, 1000), FuturesDay(bars[1].day, 900)]
    assert rules.futures_flow(bars, fut, None).rule == "SHORT_COVERING"
    live = LiveState(price=104.0, futures_oi_change=50)
    stmt = rules.futures_flow(bars, fut, live)
    assert stmt.rule == "LONG_BUILDUP" and stmt.params["day"] == "today"


def test_delivery_high_on_an_up_day():
    bars = bars_from(trend(25, 100, 1))
    pct = {b.day: 40.0 for b in bars}
    pct[bars[-1].day] = 60.0
    stmt = rules.delivery(bars, pct)
    assert stmt.rule == "DELIVERY_HIGH_UP" and stmt.bias == +1


def test_high_delivery_without_a_clear_move_names_no_winner():
    closes = [100 + (2 if i % 2 else 0) for i in range(24)] + [
        102.2
    ]  # typical move ~2%, last +0.2%
    bars = bars_from(closes)
    pct = {b.day: 40.0 for b in bars}
    pct[bars[-1].day] = 60.0
    stmt = rules.delivery(bars, pct)
    assert stmt.rule == "DELIVERY_HIGH_NO_MOVE" and stmt.bias == 0


def test_high_delivery_on_light_volume_is_not_read():
    bars = bars_from(trend(25, 100, 1))
    last = bars[-1]
    bars[-1] = Bar(
        last.day, last.open, last.high, last.low, last.close, 500.0
    )  # half the usual volume
    pct = {b.day: 40.0 for b in bars}
    pct[last.day] = 60.0
    stmt = rules.delivery(bars, pct)
    assert stmt.rule == "DELIVERY_HIGH_LIGHT_VOLUME" and stmt.bias == 0


def test_block_deals_are_context_with_the_stake():
    today = dt.date(2026, 12, 14)
    deals = [
        BlockDeal(dt.date(2026, 12, 10), "BCP TOPCO IX PTE. LTD.", "SELL", 2e7, 2772.3),
        BlockDeal(dt.date(2026, 12, 10), "ICICI PRUDENTIAL MUTUAL FUND", "BUY", 2.36e6, 2772.3),
        BlockDeal(dt.date(2026, 12, 10), "SMALL BUYER", "BUY", 1e5, 2772.3),
        BlockDeal(dt.date(2026, 10, 1), "OLD SELLER", "SELL", 9e7, 2000.0),  # older than 30 days
    ]
    out = rules.block_deals(deals, 1.9e8, today)
    assert [s.rule for s in out] == ["BLOCK_SOLD", "BLOCK_BOUGHT"] and all(s.bias == 0 for s in out)
    text = render(out[0].rule, out[0].params)
    assert (
        text
        == "Block deal: Bcp Topco Ix Pte. Ltd. sold 2.00 Cr shares, 10.53% of the company (₹5,545 cr), at about 2,772 on 10 Dec."
    )
    assert rules.block_deals(deals, None, today)[0].rule == "BLOCK_SOLD_NO_STAKE"


def test_volume_baseline_ignores_a_rollover_spike():
    vols = [1000.0] * 15 + [9000.0] * 5 + [2000.0]
    bars = [Bar(d, 100, 101, 99, 100, v) for d, v in zip(days(21), vols, strict=True)]
    assert rules.volume_ratio(bars, [], None) == pytest.approx(2.0)


def test_order_book_imbalance():
    assert (
        rules.order_book(LiveState(price=1, buy_qty=100, sell_qty=200)).rule == "BOOK_SELLERS_HEAVY"
    )
    assert (
        rules.order_book(LiveState(price=1, buy_qty=200, sell_qty=100)).rule == "BOOK_BUYERS_HEAVY"
    )
    assert rules.order_book(LiveState(price=1, buy_qty=100, sell_qty=120)) is None


def _chain(spot: float = 1000.0) -> OptionSnapshot:
    return OptionSnapshot(
        expiry=dt.date(2026, 12, 29),
        as_of=dt.datetime(2026, 12, 15, 13, 15, tzinfo=IST),
        spot=spot,
        pcr=0.6,
        rows=(
            StrikeRow(950, ce_oi=100, ce_chg=0, ce_ltp=60, pe_oi=900, pe_chg=50, pe_ltp=8),
            StrikeRow(1000, ce_oi=500, ce_chg=200, ce_ltp=25, pe_oi=300, pe_chg=20, pe_ltp=24),
            StrikeRow(1050, ce_oi=1200, ce_chg=-40, ce_ltp=8, pe_oi=50, pe_chg=0, pe_ltp=60),
        ),
    )


def test_option_walls_and_statements():
    chain = _chain()
    walls = rules.option_walls(chain)
    assert walls.call_wall.strike == 1050 and walls.put_wall.strike == 950
    by_rule = {s.rule: s for s in rules.option_statements(chain, walls)}
    assert by_rule["CALL_WALL_SHEDDING"].bias == +1
    assert by_rule["NEW_CALLS"].params["strike"] == 1000
    assert by_rule["PUT_WALL"].bias == +1
    assert by_rule["PCR_LOW"].bias == -1


def test_implied_move_is_the_atm_straddle():
    move = rules.implied_move(_chain())
    assert move["strike"] == 1000 and move["straddle"] == 49 and move["low"] == 951


def test_positive_news_that_did_not_move_the_price():
    bars = bars_from([100.0] * 30)
    filings = [
        Filing(bars[-10].day, "POSITIVE", "HIGH", "Big order"),
        Filing(bars[-5].day, "POSITIVE", "MEDIUM", "Another order"),
        Filing(bars[-4].day, "POSITIVE", "LOW", "Ignored: low materiality"),
    ]
    stmt = rules.news_reaction(bars, filings, 100.5, bars[-1].day)
    assert stmt.rule == "POSITIVE_NEWS_IGNORED" and stmt.bias == -1
    assert stmt.params["count"] == 2 and stmt.params["example"] == "Big order"
    assert rules.news_reaction(bars, filings, 110.0, bars[-1].day).rule == "POSITIVE_NEWS_FOLLOWED"


# ── Wording ─────────────────────────────────────────────────────────────────


def test_every_rule_has_wording_and_every_placeholder_is_filled_by_its_rule():
    catalog = wording()
    source = (
        Path(rules.__file__).read_text() + Path(rules.__file__).with_name("view.py").read_text()
    )
    for name in set(re.findall(r'Statement\(\s*"([A-Z_]+)"', source)):
        assert name in catalog, name
    for state in ("LONG_BUILDUP", "SHORT_BUILDUP", "SHORT_COVERING", "LONG_UNWINDING"):
        assert state in catalog
    for key, text in catalog.items():
        fields = [f for _, f, _, _ in string.Formatter().parse(text) if f]
        assert all(re.fullmatch(r"[a-z_0-9]+", f) for f in fields), key


def test_number_formats():
    assert fmt_qty(1_180_000) == "11.8 L"
    assert fmt_qty(-30_800, signed=True) == "−30.8k"
    assert fmt_qty(15_300_000) == "1.53 Cr"
    assert (
        render("PCR_LOW", {"pcr": 0.6132}) == "PCR is low at 0.61: the chain is heavy with calls."
    )


# ── The whole view on LT's real data ───────────────────────────────────────


def _lt_inputs(kind: str) -> StockViewInputs:
    raw = json.loads(FIXTURE.read_text())
    d = dt.date.fromisoformat
    o = raw["options"]
    return StockViewInputs(
        symbol="LT",
        kind=kind,
        as_of=dt.datetime(2026, 12, 15, 13, 30, tzinfo=IST)
        if kind == INTRADAY
        else dt.datetime(2026, 12, 14, 22, 30, tzinfo=IST),
        bars=[Bar(d(b[0]), *b[1:]) for b in raw["bars"]],
        index_closes={d(k): v for k, v in raw["nifty"].items()},
        futures=[FuturesDay(d(f[0]), f[1], f[2]) for f in raw["futures"]],
        delivery={d(k): v for k, v in raw["delivery"].items()},
        options=OptionSnapshot(
            d(o["expiry"]),
            dt.datetime.fromisoformat(o["as_of"]),
            o["spot"],
            tuple(StrikeRow(*r) for r in o["rows"]),
            o["pcr"],
        )
        if kind == INTRADAY
        else None,
        filings=[Filing(d(f[0]), f[1], f[2], f[3]) for f in raw["filings"]],
        live=LiveState(**raw["live"]) if kind == INTRADAY else None,
        regime=raw["regime"],
    )


def test_lt_intraday_view_matches_the_reading_by_hand():
    view = build_stock_view(_lt_inputs(INTRADAY))
    assert view["version"] == VIEW_VERSION
    assert view["setup"] == "TESTING_RANGE_TOP" and view["direction"] == "UP"
    assert view["level"] == 4259 and view["question"] == "Breakout above 4,259?"
    assert view["range"]["floor"] == 4080 and view["range"]["start"] == "2026-11-09"

    against = {i["rule"] for i in view["against"]}
    assert {"RANGE_CEILING_REJECTIONS", "NEW_CALLS", "PCR_LOW", "POSITIVE_NEWS_IGNORED"} <= against
    supporting = {i["rule"] for i in view["for"]}
    assert {"LONG_BUILDUP", "NEW_PUTS", "RANGE_FLOOR_HOLDS"} <= supporting

    confirm = {c["rule"]: c for c in view["confirm"]}
    assert not confirm["PRICE_UP"]["met"]  # 4,247.6 is under 4,259
    assert not confirm["WRITERS_UP"]["met"]  # 4,250 calls still being written (+1.0 L)
    assert confirm["WRITERS_UP"]["params"]["strike"] == 4250
    assert confirm["FUTURES_UP"]["met"]  # long build-up today
    assert view["confirm_met"] == 1
    assert view["invalidation"]["weak"] < view["price"]
    assert view["implied_move"]["strike"] == 4250
    json.dumps(view)  # stored as JSON


def test_lt_nightly_view_on_14_dec_close():
    view = build_stock_view(_lt_inputs(DAILY))
    assert view["kind"] == DAILY and view["price"] == 4175.5
    assert view["setup"] == "MID_RANGE"
    assert view["implied_move"] is None and view["options_as_of"] is None
    assert "SHORT_COVERING" in {i["rule"] for i in view["for"]}
    assert view["invalidation"]["weak"] < view["price"] and view["invalidation"]["failed"] == 4080


def test_too_little_history_gives_no_view():
    inputs = StockViewInputs(
        "NEW", DAILY, dt.datetime(2026, 12, 14, tzinfo=IST), bars_from([100.0] * 30)
    )
    assert build_stock_view(inputs) is None


def test_a_trending_stock_has_no_range():
    bars = bars_from(trend(80, 500, 12))
    view = build_stock_view(
        StockViewInputs("UP", DAILY, dt.datetime(2026, 12, 14, tzinfo=IST), bars)
    )
    assert view["setup"] == "TRENDING_UP" and view["range"] is None
    assert view["invalidation"]["weak"] < view["price"]


def test_the_signature_ignores_price_noise_but_not_a_new_picture():
    from tb_utils.stock_view import view_signature

    first = build_stock_view(_lt_inputs(INTRADAY))
    moved = _lt_inputs(INTRADAY)
    moved.live = LiveState(**{**moved.live.__dict__, "price": 4249.0})
    second = build_stock_view(moved)
    assert second["price"] != first["price"]
    assert view_signature(first) == view_signature(second)

    broke = _lt_inputs(INTRADAY)
    broke.live = LiveState(**{**broke.live.__dict__, "price": 4275.0})
    assert view_signature(build_stock_view(broke)) != view_signature(first)
