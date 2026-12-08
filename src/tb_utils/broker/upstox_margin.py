"""Upstox margin calculator: the exchange's own margin for a basket, hedge benefit included.

``POST /v2/charges/margin`` takes the legs (instrument key, quantity, BUY/SELL, product) and returns
SPAN, exposure and premium per leg plus ``required_margin`` (legs margined one by one) and
``final_margin`` (the basket as one position: what a broker actually blocks). Checked on 8 Dec 2026:
NIFTY 26000/26200 CE bull call spread, one lot: final 41,015 (24,960 of it the premium paid) against
159,629 for the short call alone.

Pure functions (request body and parsing) plus the contract-symbol lookup; the HTTP call belongs
to the caller, which owns the token, the timeout and any cache. Works on every Upstox plan.
"""

import datetime as dt
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Optional

from tb_utils.options.contracts import exchange_underlying, option_contract_symbol

UPSTOX_MARGIN_URL = "https://api.upstox.com/v2/charges/margin"
CARRY_FORWARD_PRODUCT = "D"  # option strategies are carried, never intraday


@dataclass(frozen=True)
class MarginLeg:
    """One leg as the calculator needs it."""

    instrument_key: str
    quantity: int  # shares: lots x lot size
    action: str  # BUY | SELL


@dataclass(frozen=True)
class BrokerMargin:
    """What the broker blocks for the basket, and how it splits."""

    total: float  # final_margin: the basket margined together (hedge benefit applied)
    required: float  # required_margin: each leg margined alone
    span: float
    exposure: float
    premium: float  # net buy premium paid
    spread_benefit: float  # required - total

    def as_dict(self) -> dict[str, float]:
        return {k: round(v, 2) for k, v in self.__dict__.items()}


def contract_field(underlying: str, expiry: dt.date, strike: float, option_type: str) -> str:
    """Instrument-cache field of one option (``NIFTY26DEC2926000CE``) for a stored underlying."""
    return option_contract_symbol(exchange_underlying(underlying), expiry, strike, option_type)


def margin_request(
    legs: Iterable[MarginLeg], product: str = CARRY_FORWARD_PRODUCT
) -> dict[str, Any]:
    return {
        "instruments": [
            {
                "instrument_key": leg.instrument_key,
                "quantity": int(leg.quantity),
                "transaction_type": leg.action,
                "product": product,
            }
            for leg in legs
        ]
    }


def parse_margin(payload: dict[str, Any]) -> Optional[BrokerMargin]:
    """``BrokerMargin`` from the calculator's reply, or None when it carries no figures."""
    data = (payload or {}).get("data") or {}
    if data.get("final_margin") is None:
        return None
    legs = data.get("margins") or []

    def total(field: str) -> float:
        return float(sum(float(m.get(field) or 0.0) for m in legs))

    final = float(data["final_margin"])
    required = float(data.get("required_margin") or final)
    return BrokerMargin(
        total=final,
        required=required,
        span=total("span_margin"),
        exposure=total("exposure_margin"),
        premium=total("net_buy_premium"),
        spread_benefit=max(0.0, required - final),
    )
