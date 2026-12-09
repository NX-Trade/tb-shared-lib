"""Global markets stored daily in ``global_market_daily``: indices, commodities, currencies, yields.

One list shared by tb-collector (what to fetch from Yahoo Finance) and tb-backend (what can be compared with
Indian indices). ``code`` is our stable name; ``ticker`` is the vendor's, used only by the collector.

Trading calendars differ: a US session closes after India's (Nasdaq's day *t* is seen by Nifty on day *t+1*),
so ``closes_after_india`` tells a comparison which series to align one session later.
"""

from dataclasses import asdict, dataclass
from typing import Any, Optional

INDEX = "INDEX"
COMMODITY = "COMMODITY"
CURRENCY = "CURRENCY"
RATE = "RATE"


@dataclass(frozen=True)
class GlobalMarket:
    code: str
    ticker: str
    name: str
    kind: str
    region: str
    closes_after_india: bool  # its daily close comes after NSE's (Europe, Americas, 24h futures)

    def as_dict(self) -> dict[str, Any]:
        out = asdict(self)
        out.pop("ticker")
        return out


GLOBAL_MARKETS: tuple[GlobalMarket, ...] = (
    GlobalMarket("SENSEX", "^BSESN", "BSE Sensex", INDEX, "India", False),
    GlobalMarket("NASDAQ", "^IXIC", "Nasdaq Composite", INDEX, "US", True),
    GlobalMarket("NASDAQ100", "^NDX", "Nasdaq 100", INDEX, "US", True),
    GlobalMarket("DOWJONES", "^DJI", "Dow Jones Industrial Average", INDEX, "US", True),
    GlobalMarket("SP500", "^GSPC", "S&P 500", INDEX, "US", True),
    GlobalMarket("RUSSELL2000", "^RUT", "Russell 2000", INDEX, "US", True),
    GlobalMarket("US_VIX", "^VIX", "CBOE VIX", INDEX, "US", True),
    GlobalMarket("FTSE100", "^FTSE", "FTSE 100", INDEX, "Europe", True),
    GlobalMarket("DAX", "^GDAXI", "DAX", INDEX, "Europe", True),
    GlobalMarket("CAC40", "^FCHI", "CAC 40", INDEX, "Europe", True),
    GlobalMarket("EUROSTOXX50", "^STOXX50E", "Euro Stoxx 50", INDEX, "Europe", True),
    GlobalMarket("NIKKEI225", "^N225", "Nikkei 225", INDEX, "Asia", False),
    GlobalMarket("HANGSENG", "^HSI", "Hang Seng", INDEX, "Asia", False),
    GlobalMarket("SHANGHAI", "000001.SS", "Shanghai Composite", INDEX, "Asia", False),
    GlobalMarket("KOSPI", "^KS11", "KOSPI", INDEX, "Asia", False),
    GlobalMarket("TAIEX", "^TWII", "Taiwan Weighted", INDEX, "Asia", False),
    GlobalMarket("STI", "^STI", "Straits Times", INDEX, "Asia", False),
    GlobalMarket("MSCI_EM", "EEM", "MSCI Emerging Markets (EEM ETF)", INDEX, "Global", True),
    GlobalMarket("CRUDE_BRENT", "BZ=F", "Brent crude futures", COMMODITY, "Global", True),
    GlobalMarket("CRUDE_WTI", "CL=F", "WTI crude futures", COMMODITY, "Global", True),
    GlobalMarket("GOLD", "GC=F", "Gold futures", COMMODITY, "Global", True),
    GlobalMarket("SILVER", "SI=F", "Silver futures", COMMODITY, "Global", True),
    GlobalMarket("COPPER", "HG=F", "Copper futures", COMMODITY, "Global", True),
    GlobalMarket("NATGAS", "NG=F", "Natural gas futures", COMMODITY, "Global", True),
    GlobalMarket("USDINR", "USDINR=X", "USD / INR", CURRENCY, "Global", True),
    GlobalMarket("DXY", "DX-Y.NYB", "US dollar index", CURRENCY, "Global", True),
    GlobalMarket("US10Y", "^TNX", "US 10-year yield", RATE, "US", True),
)

_BY_CODE = {m.code: m for m in GLOBAL_MARKETS}


def get_global_market(code: str) -> Optional[GlobalMarket]:
    return _BY_CODE.get(code.upper())
