"""Common Utils."""

import logging
from datetime import datetime, timedelta
from typing import Optional

from .enums import MarketTimingEnum

logger = logging.getLogger(__name__)


def indexed_data(index: str, data: list[dict]) -> dict:
    """Return a dict keyed by the formatted index string."""
    return {index.format(**datum): datum for datum in data}


def separate_by_index(index: str, cache: list[dict], live: list[dict]) -> tuple:
    """Separate live data into records to POST (new) and PUT (existing).

    Compares live data against cached data using the given index template
    to determine which records need to be created vs updated.

    Args:
        index: A format string template used to derive the key (e.g. "{symbol}")
        cache: List of existing/cached records as dicts
        live: List of incoming live records as dicts

    Returns:
        Tuple of (post_data, put_data) where post_data are new records
        and put_data are records that already exist.
    """
    cache_indexed = indexed_data(index, cache)
    live_indexed = indexed_data(index, live)

    live_keys = set(live_indexed.keys())
    cache_keys = set(cache_indexed.keys())

    post_keys = live_keys.difference(cache_keys)
    put_keys = live_keys.intersection(cache_keys)

    post_data = [live_indexed[key] for key in post_keys]
    put_data = [live_indexed[key] for key in put_keys]
    return post_data, put_data


def filter_fno_securities(data: list[dict]) -> tuple:
    """Filter securities into FNO and non-FNO buckets.

    Args:
        data: List of security dicts with 'security' and 'is_fno' keys

    Returns:
        Tuple of (fno_list, non_fno_list) — lists of security identifiers
    """
    fno = list({item["security"] for item in data if item["is_fno"]})
    non_fno = list({item["security"] for item in data if not item["is_fno"]})
    return fno, non_fno


def get_next_thursday(dt=None) -> str:
    """Return the date of the next Thursday from the given date.

    Args:
        dt (datetime, optional): The reference date (defaults to today)

    Returns:
        Date string in '%d-%b-%Y' format (e.g. '27-Feb-2026')
    """
    day_dict = {
        "monday": 3,
        "tuesday": 2,
        "wednesday": 1,
        "thursday": 0,
        "friday": 6,
        "saturday": 5,
        "sunday": 4,
    }
    dt = dt or datetime.today()
    expected_days = day_dict.get(dt.strftime("%A").lower())
    return (dt + timedelta(days=expected_days)).strftime("%d-%b-%Y")


def validate_quantity(number, valid_value=0) -> int:
    """Validate that a quantity is above the minimum valid value.

    Args:
        number (int/float): The quantity to validate
        valid_value (int/float, optional): The minimum acceptable value (exclusive)

    Returns:
        The original number if valid, else 0
    """
    if not number or number <= valid_value:
        logger.warning("Value: %s must be greater than %s.", number, valid_value)
        return 0
    return number


def is_trading_hours_open() -> bool:
    """Return True if current time is within trading hours."""
    return bool(
        MarketTimingEnum.PRE_OPEN.value < datetime.now().time() < MarketTimingEnum.CLOSE.value
    )


def get_instrument_map(session) -> dict[str, int]:
    """Build a robust map of symbol/broker symbols to instrument_id.

    Handles uppercase/lowercase, trailing spaces, ticker suffixes (.NS, -EQ),
    and common index ticker aliases (NIFTY 50, BANK NIFTY, FINNIFTY).
    """
    from tb_utils.models import Instrument  # pylint: disable=import-outside-toplevel

    inst_map: dict[str, int] = {}
    instruments = session.query(
        Instrument.instrument_id,
        Instrument.symbol,
        Instrument.upstox_symbol,
        Instrument.angelone_symbol,
    ).all()

    for inst in instruments:
        for val in (inst.symbol, inst.upstox_symbol, inst.angelone_symbol):
            if not val:
                continue
            v_raw = str(val).strip()
            v_upper = v_raw.upper()
            v_lower = v_raw.lower()

            for k in (v_raw, v_upper, v_lower):
                inst_map[k] = inst.instrument_id
                if "." in k:
                    inst_map[k.split(".", maxsplit=1)[0]] = inst.instrument_id
                if "-" in k:
                    inst_map[k.split("-", maxsplit=1)[0]] = inst.instrument_id

    # Canonical index alias mappings
    nifty_id = inst_map.get("NIFTY50") or inst_map.get("NIFTY")
    if nifty_id:
        for alias in (
            "NIFTY",
            "NIFTY 50",
            "NIFTY50",
            "NSE:NIFTY50",
            "NSE_INDEX|Nifty 50",
            "NSE_INDEX|NIFTY 50",
        ):
            inst_map[alias] = nifty_id
            inst_map[alias.lower()] = nifty_id
            inst_map[alias.upper()] = nifty_id

    banknifty_id = (
        inst_map.get("BANKNIFTY") or inst_map.get("NIFTYBANK") or inst_map.get("NIFTY BANK")
    )
    if banknifty_id:
        for alias in (
            "BANKNIFTY",
            "NIFTYBANK",
            "NIFTY BANK",
            "BANK NIFTY",
            "NSE_INDEX|Nifty Bank",
            "NSE_INDEX|NIFTY BANK",
        ):
            inst_map[alias] = banknifty_id
            inst_map[alias.lower()] = banknifty_id
            inst_map[alias.upper()] = banknifty_id

    finnifty_id = inst_map.get("FINNIFTY") or inst_map.get("NIFTY FIN SERVICE")
    if finnifty_id:
        for alias in (
            "FINNIFTY",
            "NIFTY FIN SERVICE",
            "NIFTY FINANCIAL SERVICES",
            "FIN NIFTY",
        ):
            inst_map[alias] = finnifty_id
            inst_map[alias.lower()] = finnifty_id
            inst_map[alias.upper()] = finnifty_id

    return inst_map


def resolve_instrument_id(symbol: Optional[str], inst_map: dict[str, int]) -> Optional[int]:
    """Resolve instrument_id for a given symbol string using the inst_map."""
    if not symbol:
        return None

    sym_str = str(symbol)
    if sym_str in inst_map:
        return inst_map[sym_str]

    sym_clean = sym_str.strip().upper()
    if sym_clean in inst_map:
        return inst_map[sym_clean]

    base_sym = sym_clean.split(".", maxsplit=1)[0].split("-", maxsplit=1)[0]
    return inst_map.get(base_sym)
