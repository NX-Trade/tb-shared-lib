"""What the stock view is built from: plain data, no DB or network.

Each collector job (nightly for every stock, every 15 minutes for F&O stocks) fills a
:class:`StockViewInputs` from its own batch queries and hands it to :func:`build_stock_view`.

Units: OI and quantities in shares (the bhavcopy, Upstox chains and Upstox futures quotes all
count shares; NSE's live option-chain API counts contracts and must not be mixed in). Prices in
rupees. Dates are IST trading days.
"""

import datetime as dt
from dataclasses import dataclass, field
from typing import Optional

DAILY = "DAILY"
INTRADAY = "INTRADAY"


@dataclass(frozen=True)
class Bar:
    """One completed daily session."""

    day: dt.date
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass(frozen=True)
class FuturesDay:
    """End-of-day futures open interest, all live expiries summed (shares)."""

    day: dt.date
    oi: float
    volume: Optional[float] = (
        None  # shares: futures_oi.volume counts contracts, multiply by the lot
    )


@dataclass(frozen=True)
class StrikeRow:
    """One strike of one expiry. ``*_chg`` is the change in OI since the previous session's close."""

    strike: float
    ce_oi: Optional[float] = None
    ce_chg: Optional[float] = None
    ce_ltp: Optional[float] = None
    pe_oi: Optional[float] = None
    pe_chg: Optional[float] = None
    pe_ltp: Optional[float] = None


@dataclass(frozen=True)
class OptionSnapshot:
    """The nearest monthly expiry's chain at one snapshot."""

    expiry: dt.date
    as_of: dt.datetime
    spot: float
    rows: tuple[StrikeRow, ...]
    pcr: Optional[float] = None


@dataclass(frozen=True)
class Filing:
    """A filing as Gemini read it (``announcement_insight``, status OK)."""

    day: dt.date
    direction: str  # POSITIVE / NEGATIVE / NEUTRAL
    materiality: str  # HIGH / MEDIUM / LOW
    headline: str


@dataclass(frozen=True)
class BlockDeal:
    """One block deal (NSE ``block_deals``): a negotiated trade of at least ₹25 cr in the block window."""

    day: dt.date
    client: str
    side: str  # BUY / SELL
    quantity: float  # shares
    price: float


@dataclass(frozen=True)
class LiveState:
    """The session so far (intraday views only)."""

    price: float
    day_high: Optional[float] = None
    day_low: Optional[float] = None
    futures_oi_change: Optional[float] = None  # today's change in near-month futures OI (shares)
    futures_volume: Optional[float] = None  # near-month futures volume so far
    buy_qty: Optional[float] = None  # total pending buy quantity in the futures book
    sell_qty: Optional[float] = None
    session_fraction: Optional[float] = None  # share of the 09:15-15:30 session elapsed, 0..1
    index_change_pct: Optional[float] = None  # NIFTY today, in %


@dataclass
class StockViewInputs:
    symbol: str
    kind: str  # DAILY or INTRADAY
    as_of: dt.datetime
    bars: list[Bar]  # completed sessions, oldest first (a year is plenty; 60 is the minimum used)
    index_closes: dict[dt.date, float] = field(default_factory=dict)  # NIFTY 50 closes by day
    futures: list[FuturesDay] = field(default_factory=list)  # oldest first
    delivery: dict[dt.date, float] = field(default_factory=dict)  # delivery % by day
    options: Optional[OptionSnapshot] = None
    filings: list[Filing] = field(default_factory=list)
    live: Optional[LiveState] = None
    regime: Optional[str] = None  # HMM label: CALM / TRANSITION / TURBULENT
    block_deals: list[BlockDeal] = field(default_factory=list)  # any order
    shares_outstanding: Optional[float] = None  # for "x% of the company"; None leaves the share out
