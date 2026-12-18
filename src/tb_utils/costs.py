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
- **Upstox:** intraday ₹15.17 for 4 orders on ₹45,554 (11 Dec 2026), i.e. 0.0333% of order value;
  delivery ₹10 an order (14 Dec 2026). Both before the owner's move to Upstox Plus ("₹20 to ₹30"),
  so to be re-checked with the next notes. Options: no note; assumed ₹20 an order.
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
        EQUITY_INTRADAY: Brokerage(
            pct=15.17 / 45554.5,
            confirmed=True,
            source="contract note 11 Dec 2026 (4 orders, ₹45,554), before Upstox Plus",
        ),
        EQUITY_DELIVERY: Brokerage(
            per_order=10.0, confirmed=True, source="contract note 14 Dec 2026, before Upstox Plus"
        ),
        OPTIONS: ASSUMED_FLAT_20,
    },
}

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


def brokerage_for(broker: Optional[str], segment: str) -> Brokerage:
    if segment not in SEGMENTS:
        raise ValueError(f"unknown segment {segment!r}")
    return BROKERAGE.get((broker or "").upper(), {}).get(segment, ASSUMED_FLAT_20)


def charges(
    broker: Optional[str],
    segment: str,
    buy_orders: list[float],
    sell_orders: list[float],
) -> Charges:
    """Charges for a set of orders on one day; each list holds every order's traded value.

    For options the value is the premium. A round trip in one stock is
    ``charges(broker, segment, [buy_value], [sell_value])``; a 4-leg option structure opened is
    ``charges(broker, OPTIONS, [two bought legs' premium], [two sold legs' premium])``.
    """
    rates = STATUTORY[segment]
    fee = brokerage_for(broker, segment)
    buy, sell = sum(buy_orders), sum(sell_orders)
    brokerage = sum(fee.for_order(v) for v in [*buy_orders, *sell_orders])
    stt = buy * rates.stt_buy_pct + sell * rates.stt_sell_pct
    stamp = buy * rates.stamp_buy_pct
    exchange = (buy + sell) * rates.exchange_pct
    sebi = (buy + sell) * SEBI_FEE_PCT
    gst = (brokerage + exchange + sebi) * GST_PCT
    dp = (
        DP_PER_SELL.get((broker or "").upper(), 0.0) * len(sell_orders)
        if segment == EQUITY_DELIVERY
        else 0.0
    )
    return Charges(
        brokerage=round(brokerage, 2),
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
