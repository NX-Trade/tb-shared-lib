"""Exchange reference data from the Upstox instrument master (replaces nselib's list calls).

The master (``download_upstox_instruments``) is a public file rebuilt every morning from the
exchange's contract files: listed equities with ISIN and series, every F&O contract with its
expiry and lot size, and every NSE index with its instrument key. Pure functions over its items.
"""

import datetime as dt
from collections.abc import Iterable
from typing import Any

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))

# Main-board equity series, as NSE's EQUITY_L list (nselib ``equity_list``): rolling
# settlement (EQ), trade-for-trade (BE, BZ). SME (SM, ST), bonds and government securities
# are left out.
MAINBOARD_SERIES = frozenset({"EQ", "BE", "BZ"})
# Company shares only: ETFs and fund units trade in series EQ too, but their ISINs start INF.
COMPANY_ISIN_PREFIX = "INE"


def _expiry_date(item: dict[str, Any]) -> dt.date:
    return dt.datetime.fromtimestamp(int(item["expiry"]) / 1000, tz=IST).date()


def _is_fo(item: dict[str, Any], *types: str) -> bool:
    return item.get("segment") == "NSE_FO" and item.get("instrument_type") in types


def equity_universe(
    items: Iterable[dict[str, Any]], series: frozenset[str] = MAINBOARD_SERIES
) -> list[dict[str, str]]:
    """Listed equities ``{symbol, company_name, series, isin, instrument_key}``, by symbol."""
    out: dict[str, dict[str, str]] = {}
    for item in items:
        if item.get("segment") != "NSE_EQ" or item.get("instrument_type") not in series:
            continue
        symbol = str(item.get("trading_symbol") or "").strip().upper()
        isin = str(item.get("isin") or "").strip()
        if symbol and isin.startswith(COMPANY_ISIN_PREFIX) and symbol not in out:
            out[symbol] = {
                "symbol": symbol,
                "company_name": str(item.get("name") or "").strip(),
                "series": str(item["instrument_type"]),
                "isin": isin,
                "instrument_key": str(item.get("instrument_key") or f"NSE_EQ|{isin}"),
            }
    return [out[s] for s in sorted(out)]


def fno_stock_symbols(items: Iterable[dict[str, Any]]) -> set[str]:
    """Stocks with listed futures (the F&O stock list)."""
    return {
        str(i["underlying_symbol"]).upper()
        for i in items
        if _is_fo(i, "FUT") and i.get("underlying_type") == "EQUITY" and i.get("underlying_symbol")
    }


def fno_index_symbols(items: Iterable[dict[str, Any]]) -> set[str]:
    """Indices with listed futures or options (NIFTY, BANKNIFTY, FINNIFTY, ...)."""
    return {
        str(i["underlying_symbol"]).upper()
        for i in items
        if _is_fo(i, "FUT", "CE", "PE")
        and i.get("underlying_type") == "INDEX"
        and i.get("underlying_symbol")
    }


def futures_expiries(items: Iterable[dict[str, Any]], today: dt.date) -> list[dt.date]:
    """Distinct unexpired futures expiries (the monthly series), oldest first."""
    return sorted({e for i in items if _is_fo(i, "FUT") and (e := _expiry_date(i)) >= today})


def index_option_expiries(
    items: Iterable[dict[str, Any]], today: dt.date
) -> dict[str, list[dt.date]]:
    """Unexpired option expiries per index (weeklies included), oldest first."""
    out: dict[str, set[dt.date]] = {}
    for i in items:
        if (
            _is_fo(i, "CE", "PE")
            and i.get("underlying_type") == "INDEX"
            and i.get("underlying_symbol")
        ):
            exp = _expiry_date(i)
            if exp >= today:
                out.setdefault(str(i["underlying_symbol"]).upper(), set()).add(exp)
    return {u: sorted(d) for u, d in sorted(out.items())}


def index_keys(items: Iterable[dict[str, Any]]) -> dict[str, str]:
    """``{index trading symbol: instrument key}`` for every NSE index (sectoral, broad, VIX)."""
    return {
        str(i["trading_symbol"]).upper(): str(i["instrument_key"])
        for i in items
        if i.get("segment") == "NSE_INDEX" and i.get("trading_symbol") and i.get("instrument_key")
    }
