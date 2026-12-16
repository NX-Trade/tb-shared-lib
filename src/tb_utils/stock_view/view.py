"""Build one stock's view: the question it faces, the signs for and against, what would confirm it
and where it is wrong. Every sentence comes from ``wording.json`` filled with computed numbers; no
model writes any of it.

The returned dict is what the jobs store (``stock_view`` table, Redis) and the API serves as is.
"""

import datetime as dt
import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

from tb_utils.stock_view import rules
from tb_utils.stock_view.inputs import INTRADAY, StockViewInputs
from tb_utils.utils.fno_buildup import OIBuildupEnum

VIEW_VERSION = 2  # 2 (16 Dec 2026): high delivery needs a clear move and normal volume; block deals. Bump when a rule, threshold or wording changes: views of two versions are not comparable

UP, DOWN = "UP", "DOWN"
_PRICE_KEYS = {
    "ceiling",
    "floor",
    "zone_low",
    "zone_high",
    "last_high",
    "last_low",
    "last_close",
    "strike",
    "level",
    "weak",
    "failed",
    "low",
    "high",
    "straddle",
    "price",
    "avg_price",
}
_QTY_KEYS = {"oi", "from_oi", "to_oi", "buy_qty", "sell_qty", "quantity"}
_SIGNED_QTY_KEYS = {"change", "ce_chg", "pe_chg"}
_PLAIN_PCT_KEYS = {"pct", "average_pct", "typical_move_pct"}
_RATIO_KEYS = {"range_ratio", "volume_ratio", "ratio", "target"}


@lru_cache(maxsize=1)
def wording() -> dict[str, str]:
    return json.loads((Path(__file__).parent / "wording.json").read_text(encoding="utf-8"))


# ── Formatting ──────────────────────────────────────────────────────────────


def fmt_price(value: float) -> str:
    return f"{value:,.0f}" if abs(value) >= 1000 else f"{value:,.2f}"


def fmt_qty(value: float, signed: bool = False) -> str:
    sign = (
        ("+" if value > 0 else "−" if value < 0 else "") if signed else ("−" if value < 0 else "")
    )
    v = abs(value)
    if v >= 1e7:
        body = f"{v / 1e7:.2f} Cr"
    elif v >= 1e5:
        body = f"{v / 1e5:.1f} L"
    elif v >= 1e3:
        body = f"{v / 1e3:.1f}k"
    else:
        body = f"{v:.0f}"
    return sign + body


def fmt_date(value: Any) -> str:
    if isinstance(value, (dt.date, dt.datetime)):
        return f"{value.day} {value.strftime('%b')}"
    return str(value)


def _fmt(key: str, value: Any) -> str:
    if value is None:
        return "n/a"
    if key == "points":
        return ", ".join(f"{fmt_price(p['price'])} ({fmt_date(p['day'])})" for p in value)
    if key in _PRICE_KEYS:
        return fmt_price(float(value))
    if key in _QTY_KEYS:
        return fmt_qty(float(value))
    if key in _SIGNED_QTY_KEYS:
        return fmt_qty(float(value), signed=True)
    if key == "stake_pct":
        return f"{float(value):.2f}%"
    if key == "value_cr":
        return f"₹{float(value):,.0f} cr"
    if key in _PLAIN_PCT_KEYS:
        return f"{float(value):.1f}%"
    if key.endswith("_pct"):
        return f"{float(value):+.1f}%".replace("-", "−")
    if key in _RATIO_KEYS:
        return f"{float(value):.2f}x"
    if key == "pcr":
        return f"{float(value):.2f}"
    if isinstance(value, (dt.date, dt.datetime)):
        return fmt_date(value)
    return str(value)


def render(key: str, params: dict[str, Any]) -> str:
    """The wording for ``key`` with every parameter formatted for display."""
    shown = {k: _fmt(k, v) for k, v in params.items()}
    return wording()[key].format(**shown)


def _plain(value: Any) -> Any:
    """JSON-safe params: dates as ISO strings, everything else as is."""
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    if isinstance(value, float):
        return round(value, 4)
    return value


def _item(stmt: rules.Statement) -> dict[str, Any]:
    return {
        "rule": stmt.rule,
        "bias": stmt.bias,
        "params": _plain(stmt.params),
        "text": render(stmt.rule, stmt.params),
    }


# ── The view ────────────────────────────────────────────────────────────────


def _setup(price: float, bars, rng: Optional[rules.Range]) -> tuple[str, str, float]:
    """(setup, direction, level the question is about)."""
    if rng:
        pos = rng.position(price)
        if price > rng.ceiling:
            return "ABOVE_RANGE", UP, rng.ceiling
        if price < rng.floor:
            return "BELOW_RANGE", DOWN, rng.floor
        if pos >= 1 - rules.EDGE_SHARE:
            return "TESTING_RANGE_TOP", UP, rng.ceiling
        if pos <= rules.EDGE_SHARE:
            return "TESTING_RANGE_BOTTOM", DOWN, rng.floor
        return ("MID_RANGE", UP, rng.ceiling) if pos >= 0.5 else ("MID_RANGE", DOWN, rng.floor)
    recent = bars[-20:]
    high, low = max(b.high for b in recent), min(b.low for b in recent)
    s20, s50 = rules.sma(bars, 20), rules.sma(bars, 50)
    if s20 and s50 and price > s20 > s50:
        return "TRENDING_UP", UP, high
    if s20 and s50 and price < s20 < s50:
        return "TRENDING_DOWN", DOWN, low
    if s20 and price >= s20:
        return "NO_CLEAR_SETUP", UP, high
    return "NO_CLEAR_SETUP", DOWN, low


def _question_key(setup: str, direction: str) -> str:
    if setup in ("MID_RANGE", "NO_CLEAR_SETUP"):
        return f"QUESTION_{setup}_{direction}"
    return f"QUESTION_{setup}"


def _invalidation(setup, direction, rng, bars) -> Optional[dict[str, Any]]:
    """Two levels: where the view weakens and where it has failed. Both lie on the far side of
    the price from the move the question asks about."""
    if rng:
        middle = (rng.floor + rng.ceiling) / 2
        if setup == "ABOVE_RANGE":
            weak, failed = rng.ceiling, rng.ceiling_zone_low
        elif setup == "BELOW_RANGE":
            weak, failed = rng.floor, rng.floor_zone_high
        elif setup == "TESTING_RANGE_TOP":
            weak, failed = rng.ceiling_zone_low, middle
        elif setup == "TESTING_RANGE_BOTTOM":
            weak, failed = rng.floor_zone_high, middle
        elif direction == UP:
            weak, failed = rng.floor_zone_high, rng.floor
        else:
            weak, failed = rng.ceiling_zone_low, rng.ceiling
    elif direction == UP:
        weak, failed = min(b.low for b in bars[-5:]), min(b.low for b in bars[-20:])
    else:
        weak, failed = max(b.high for b in bars[-5:]), max(b.high for b in bars[-20:])
    params = {"weak": weak, "failed": failed}
    return {**_plain(params), "text": render(f"INVALIDATION_{direction}", params)}


def _confirmations(
    inputs: StockViewInputs,
    direction: str,
    level: float,
    price: float,
    flow: Optional[rules.Statement],
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    live = inputs.kind == INTRADAY
    up = direction == UP

    met = price > level if up else price < level
    key = f"CONFIRM_PRICE_{direction}_{'INTRADAY' if live else 'DAILY'}"
    out.append(
        {
            "rule": f"PRICE_{direction}",
            "met": met,
            "params": _plain({"level": level}),
            "text": render(key, {"level": level}),
        }
    )

    ratio = rules.volume_ratio(inputs.bars, inputs.futures, inputs.live if live else None)
    params = {"target": rules.VOLUME_CONFIRM_RATIO, "ratio": ratio}
    out.append(
        {
            "rule": "VOLUME",
            "met": bool(ratio and ratio >= rules.VOLUME_CONFIRM_RATIO),
            "params": _plain(params),
            "text": render("CONFIRM_VOLUME", params),
        }
    )

    wall = rules.strike_near(inputs.options, level)
    if wall:
        params = {"strike": wall.strike, "ce_chg": wall.ce_chg or 0, "pe_chg": wall.pe_chg or 0}
        if up:
            ok = (wall.ce_chg or 0) < 0 and (wall.pe_chg or 0) > 0
        else:
            ok = (wall.pe_chg or 0) < 0 and (wall.ce_chg or 0) > 0
        out.append(
            {
                "rule": f"WRITERS_{direction}",
                "met": ok,
                "params": _plain(params),
                "text": render(f"CONFIRM_WRITERS_{direction}", params),
            }
        )

    if inputs.futures or (inputs.live and inputs.live.futures_oi_change is not None):
        state = rules.buildup_state(flow)
        wanted = OIBuildupEnum.LONG_BUILDUP if up else OIBuildupEnum.SHORT_BUILDUP
        params = {"state": state.label if state else "no clear move"}
        out.append(
            {
                "rule": f"FUTURES_{direction}",
                "met": state == wanted,
                "params": params,
                "text": render(f"CONFIRM_FUTURES_{direction}", params),
            }
        )
    return out


def build_stock_view(inputs: StockViewInputs) -> Optional[dict[str, Any]]:
    """The view for one stock, or None when there is too little history (under 60 sessions)."""
    bars = inputs.bars
    if len(bars) < 60:
        return None
    live = inputs.live if inputs.kind == INTRADAY else None
    price = live.price if live else bars[-1].close
    today = inputs.as_of.date()

    atr_value = rules.atr(bars)
    rng = rules.find_range(bars, atr_value)
    setup, direction, level = _setup(price, bars, rng)

    walls = rules.option_walls(inputs.options)
    flow = rules.futures_flow(bars, inputs.futures, live)
    statements: list[Optional[rules.Statement]] = [
        rules.ceiling_rejections(bars, rng) if rng else None,
        rules.floor_holds(bars, rng) if rng else None,
        rules.swing_trend(bars, atr_value, lows=True),
        rules.swing_trend(bars, atr_value, lows=False),
        rules.relative_strength(bars, inputs.index_closes, live),
        *rules.market(inputs.index_closes, live, inputs.regime),
        flow,
        rules.oi_built_in_range(inputs.futures, rng),
        rules.delivery(bars, inputs.delivery),
        rules.order_book(live),
        *rules.option_statements(inputs.options, walls),
        rules.news_reaction(bars, inputs.filings, price, today),
        *rules.block_deals(inputs.block_deals, inputs.shares_outstanding, today),
        rules.coil(bars),
    ]
    sign = 1 if direction == UP else -1
    present = [s for s in statements if s is not None]
    signs_for = [_item(s) for s in present if s.bias * sign > 0]
    signs_against = [_item(s) for s in present if s.bias * sign < 0]
    context = [_item(s) for s in present if s.bias == 0]

    confirm = _confirmations(inputs, direction, level, price, flow)
    n_met = sum(1 for c in confirm if c["met"])
    question = render(_question_key(setup, direction), {"level": level})
    counts = {
        "n_for": len(signs_for),
        "n_against": len(signs_against),
        "n_met": n_met,
        "n_confirm": len(confirm),
    }
    setup_text = wording()[f"SETUP_{setup}"]
    if rng:
        summary = render(
            "SUMMARY_RANGE",
            {
                "setup_text": setup_text,
                "sessions": rng.sessions,
                "floor": rng.floor,
                "ceiling": rng.ceiling,
                "since": rng.start,
                **counts,
            },
        )
    else:
        summary = render("SUMMARY_TREND", {"setup_text": setup_text, **counts})

    move = rules.implied_move(inputs.options)
    return {
        "symbol": inputs.symbol,
        "kind": inputs.kind,
        "as_of": inputs.as_of.isoformat(),
        "version": VIEW_VERSION,
        "price": round(price, 2),
        "setup": setup,
        "direction": direction,
        "level": round(level, 2),
        "question": question,
        "summary": summary,
        "range": _plain(
            {
                "start": rng.start,
                "sessions": rng.sessions,
                "floor": rng.floor,
                "ceiling": rng.ceiling,
                "floor_day": rng.floor_day,
                "ceiling_day": rng.ceiling_day,
                "zone": rng.zone,
            }
        )
        if rng
        else None,
        "atr": round(atr_value, 2) if atr_value else None,
        "for": signs_for,
        "against": signs_against,
        "context": context,
        "confirm": confirm,
        "confirm_met": n_met,
        "invalidation": _invalidation(setup, direction, rng, bars),
        "implied_move": {**_plain(move), "text": render("IMPLIED_MOVE", move)} if move else None,
        "options_as_of": inputs.options.as_of.isoformat() if inputs.options else None,
    }


def view_signature(view: dict[str, Any]) -> str:
    """What makes two views of a stock different: the setup and its level, which rules sit on
    which side, and which confirmations are met. Prices and counts moving inside the same picture
    do not change it, so an intraday row is stored only when the picture changes."""
    parts = [
        str(view["version"]),
        view["setup"],
        view["direction"],
        f"{view['level']:.2f}",
        ",".join(sorted(i["rule"] for i in view["for"])),
        ",".join(sorted(i["rule"] for i in view["against"])),
        ",".join(f"{c['rule']}={int(c['met'])}" for c in view["confirm"]),
    ]
    return hashlib.sha256("|".join(parts).encode()).hexdigest()
