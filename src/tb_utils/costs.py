"""Trading charges per broker and segment, from the owner's contract notes (18 Dec 2026). Pure.

One place for what a trade costs, so the trade engine's fee estimate, option tools and backtests
agree. Rates are what the contract notes show, not a broker's price list; anything not yet seen on
a note is marked ``confirmed=False``.

Statutory (same at every broker, NSE):

| Segment | STT | Stamp duty (buy) | Exchange charges (each side) |
|---|---|---|---|
| Equity intraday | 0.025% of the sell | 0.003% | 0.00297% of value |
| Equity delivery | 0.1% of buy and sell | 0.015% | 0.00297% of value |
| Options | 0.15% of the sell premium | 0.003% of premium | 0.0355% of premium |

SEBI fees ₹10 a crore of turnover; GST 18% on brokerage + exchange charges + SEBI fees.

Brokerage seen on the notes:

- **Angel One:** ₹20 an order, equity delivery and options (28 Oct 2026: 16 option orders ₹320,
  a delivery buy ₹20). Intraday equity is assumed the same (no note yet).
- **Upstox Plus** (the owner's plan since Dec 2026; rate table the owner shared, 18 Dec 2026): per
  order the lower of ₹30 and 0.1% of value intraday, ₹30 and 2.5% delivery, ₹30 flat options. Not
  on a note yet. The notes before the move charged less (intraday ₹15.17 for 4 orders on ₹45,554,
  0.0333%; delivery ₹10 an order): ``UPSTOX_BASIC_NOTES`` keeps them for checking old trades.
- Options brokerage is per order whatever the number of lots in it (owner, 18 Dec 2026).
- Anything else (paper, ICICI, unknown): ₹20 an order, assumed.

Not modelled until a note shows it: DP charges on a delivery sell (``DP_PER_SELL`` is empty), auto
square-off charges. Statutory rounding (brokers round STT and stamp duty to the rupee) is ignored:
within about ₹1 a note.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

EQUITY_INTRADAY = "EQUITY_INTRADAY"
EQUITY_DELIVERY = "EQUITY_DELIVERY"
OPTIONS = "OPTIONS"
SEGMENTS = (EQUITY_INTRADAY, EQUITY_DELIVERY, OPTIONS)

GST_PCT = 0.18
SEBI_FEE_PCT = 0.000001  # ₹10 a crore


@dataclass(frozen=True)
class Statutory:
    stt_buy_pct: float
    stt_sell_pct: float
    stamp_buy_pct: float
    exchange_pct: float  # each side, of traded value (premium for options)


STATUTORY: dict[str, Statutory] = {
    EQUITY_INTRADAY: Statutory(
        stt_buy_pct=0.0, stt_sell_pct=0.00025, stamp_buy_pct=0.00003, exchange_pct=0.0000297
    ),
    EQUITY_DELIVERY: Statutory(
        stt_buy_pct=0.001, stt_sell_pct=0.001, stamp_buy_pct=0.00015, exchange_pct=0.0000297
    ),
    # Options STT and exchange charges as charged on Angel One's 28 Oct 2026 note
    # (166 on ₹1,10,364 of sells; 80.97 on ₹2,27,883 of premium).
    OPTIONS: Statutory(
        stt_buy_pct=0.0, stt_sell_pct=0.0015, stamp_buy_pct=0.00003, exchange_pct=0.000355
    ),
}


@dataclass(frozen=True)
class Brokerage:
    """One order's brokerage: ``per_order`` rupees plus ``pct`` of its value, at most ``cap``."""

    per_order: float = 0.0
    pct: float = 0.0
    cap: Optional[float] = None
    confirmed: bool = False
    source: str = ""

    def for_order(self, value: float) -> float:
        fee = self.per_order + self.pct * max(value, 0.0)
        return min(fee, self.cap) if self.cap is not None else fee


ASSUMED_FLAT_20 = Brokerage(per_order=20.0, source="assumed ₹20 an order")

BROKERAGE: dict[str, dict[str, Brokerage]] = {
    "ANGELONE": {
        EQUITY_DELIVERY: Brokerage(
            per_order=20.0, confirmed=True, source="contract note 28 Oct 2026"
        ),
        OPTIONS: Brokerage(
            per_order=20.0, confirmed=True, source="contract note 28 Oct 2026, 16 orders ₹320"
        ),
        EQUITY_INTRADAY: Brokerage(
            per_order=20.0, source="assumed as delivery; no intraday note yet"
        ),
    },
    "UPSTOX": {
        EQUITY_INTRADAY: Brokerage(pct=0.001, cap=30.0, source="Upstox Plus table, 18 Dec 2026"),
        EQUITY_DELIVERY: Brokerage(pct=0.025, cap=30.0, source="Upstox Plus table, 18 Dec 2026"),
        OPTIONS: Brokerage(per_order=30.0, source="Upstox Plus table, 18 Dec 2026"),
    },
}

# What Upstox charged before Upstox Plus, as the contract notes show it.
UPSTOX_BASIC_NOTES: dict[str, Brokerage] = {
    EQUITY_INTRADAY: Brokerage(
        pct=15.17 / 45554.5, confirmed=True, source="contract note 11 Dec 2026 (4 orders)"
    ),
    EQUITY_DELIVERY: Brokerage(per_order=10.0, confirmed=True, source="contract note 14 Dec 2026"),
}

# Brokers whose option charges the builder and the suggestions show.
OPTION_BROKERS = ("ANGELONE", "UPSTOX")

# ₹ per delivery sell (per stock per day); none seen on a note yet.
DP_PER_SELL: dict[str, float] = {}


@dataclass(frozen=True)
class Charges:
    brokerage: float
    stt: float
    stamp_duty: float
    exchange: float
    sebi: float
    gst: float
    dp: float
    brokerage_confirmed: bool

    @property
    def total(self) -> float:
        return round(
            self.brokerage
            + self.stt
            + self.stamp_duty
            + self.exchange
            + self.sebi
            + self.gst
            + self.dp,
            2,
        )

    def pct_of(self, value: float) -> float:
        return round(self.total / value * 100.0, 4) if value > 0 else 0.0

    def as_dict(self) -> dict:
        return {
            "total": self.total,
            "brokerage": self.brokerage,
            "stt": self.stt,
            "stamp_duty": self.stamp_duty,
            "exchange": self.exchange,
            "sebi": self.sebi,
            "gst": self.gst,
            "dp": self.dp,
            "brokerage_confirmed": self.brokerage_confirmed,
        }


def brokerage_for(broker: Optional[str], segment: str) -> Brokerage:
    if segment not in SEGMENTS:
        raise ValueError(f"unknown segment {segment!r}")
    return BROKERAGE.get((broker or "").upper(), {}).get(segment, ASSUMED_FLAT_20)


def charges(
    broker: Optional[str],
    segment: str,
    buy_orders: list[float],
    sell_orders: list[float],
    brokerage: Optional[Brokerage] = None,
) -> Charges:
    """Charges for a set of orders on one day; each list holds every order's traded value.

    For options the value is the premium. A round trip in one stock is
    ``charges(broker, segment, [buy_value], [sell_value])``; a 4-leg option structure opened is
    ``charges(broker, OPTIONS, [two bought legs' premium], [two sold legs' premium])``.
    ``brokerage`` replaces the broker's rate (e.g. ``UPSTOX_BASIC_NOTES``).
    """
    rates = STATUTORY[segment]
    fee = brokerage or brokerage_for(broker, segment)
    buy, sell = sum(buy_orders), sum(sell_orders)
    paid = sum(fee.for_order(v) for v in [*buy_orders, *sell_orders])
    stt = buy * rates.stt_buy_pct + sell * rates.stt_sell_pct
    stamp = buy * rates.stamp_buy_pct
    exchange = (buy + sell) * rates.exchange_pct
    sebi = (buy + sell) * SEBI_FEE_PCT
    gst = (paid + exchange + sebi) * GST_PCT
    dp = (
        DP_PER_SELL.get((broker or "").upper(), 0.0) * len(sell_orders)
        if segment == EQUITY_DELIVERY
        else 0.0
    )
    return Charges(
        brokerage=round(paid, 2),
        stt=round(stt, 2),
        stamp_duty=round(stamp, 2),
        exchange=round(exchange, 2),
        sebi=round(sebi, 2),
        gst=round(gst, 2),
        dp=round(dp, 2),
        brokerage_confirmed=fee.confirmed,
    )


def equity_round_trip(
    broker: Optional[str], quantity: int, price: float, *, intraday: bool
) -> Charges:
    """One buy and one sell of ``quantity`` at ``price`` (the exit priced at the entry)."""
    value = max(quantity, 0) * price
    return charges(broker, EQUITY_INTRADAY if intraday else EQUITY_DELIVERY, [value], [value])


def option_round_trip(broker: Optional[str], legs: list[tuple[str, float]]) -> Charges:
    """Charges to open and later close an option structure on one broker.

    ``legs`` holds each leg's ``(action, premium value)``: premium per share x lots x lot size.
    Every
    leg is one order to open and one to close (brokerage is per order, whatever the lots), the close
    priced at the entry premium. A leg left to expire costs one order less; exercise STT on an
    in-the-money leg is not counted. Futures legs are not modelled: leave them out.
    """
    values = [max(value, 0.0) for _action, value in legs]
    return charges(broker, OPTIONS, values, values)


def option_round_trip_by_broker(legs: list[tuple[str, float]]) -> dict[str, dict]:
    """``option_round_trip`` for every broker in ``OPTION_BROKERS``, as dicts."""
    return {broker: option_round_trip(broker, legs).as_dict() for broker in OPTION_BROKERS}
