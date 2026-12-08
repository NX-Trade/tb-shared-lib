"""Lot sizes per contract month.

NSE revises lot sizes from a given expiry, so the near and next months can differ: on 8 Dec 2026,
35 stocks had one lot for December and another from January (VOLTAS 375 then 475). A single number
per stock is then wrong for one of the two months, and an order sized with it is refused (Angel One
checks the contract's lot; Upstox's margin calculator answers ``UDAPI1104``). The official monthly
figures come from NSE's ``fo_mktlots.csv`` (one column per month, ``DEC-26``) and are kept in Redis
per symbol, keyed ``YYYY-MM``.

Pure helpers plus small Redis readers/writers. ``Instrument.lot_size`` stays the near month's.
"""

import datetime as dt
import json
import re
from collections.abc import Mapping
from typing import Any, Optional

MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
_COLUMN = re.compile(r"^(?P<mon>[A-Z]{3})-(?P<yy>\d{2})$")
KEY_PREFIX = "market_data:lot_sizes:"


def month_key(day: dt.date) -> str:
    """``2026-12`` for any date in December 2026: the month an expiry's lot is listed under."""
    return f"{day.year:04d}-{day.month:02d}"


def column_month(column: str) -> Optional[str]:
    """``DEC-26`` -> ``2026-12``; None for any other column."""
    match = _COLUMN.match(str(column).strip().upper())
    if not match or match["mon"] not in MONTHS:
        return None
    return f"20{match['yy']}-{MONTHS.index(match['mon']) + 1:02d}"


def month_lots_from_row(row: Mapping[str, Any]) -> dict[str, int]:
    """``{"2026-12": 375, "2027-01": 475}`` from a row of NSE's lot file (blank months left out)."""
    lots: dict[str, int] = {}
    for column, value in row.items():
        month = column_month(column)
        if month is None:
            continue
        try:
            lot = int(str(value).strip())
        except ValueError:
            continue
        if lot > 0:
            lots[month] = lot
    return lots


def lot_for_expiry(
    lots: Mapping[str, int], expiry: dt.date, default: Optional[int] = None
) -> Optional[int]:
    """The lot of the contract expiring on ``expiry``, else ``default``."""
    return lots.get(month_key(expiry), default)


def month_lots_key(symbol: str) -> str:
    return f"{KEY_PREFIX}{symbol.strip().upper()}"


def store_month_lots(
    redis_client: Any, symbol: str, lots: Mapping[str, int], ttl_seconds: int = 7 * 86400
) -> None:
    if lots:
        redis_client.set(month_lots_key(symbol), json.dumps(dict(lots)), ex=ttl_seconds)


def parse_month_lots(raw: Any) -> dict[str, int]:
    """The stored JSON as a dict; empty on anything unreadable."""
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        return {str(k): int(v) for k, v in data.items() if int(v) > 0}
    except (TypeError, ValueError, AttributeError):
        return {}


def read_month_lots(redis_client: Any, symbol: str) -> dict[str, int]:
    """Sync read; callers with an async client use ``parse_month_lots`` on their own GET."""
    try:
        return parse_month_lots(redis_client.get(month_lots_key(symbol)))
    except Exception:  # pylint: disable=broad-exception-caught  # a lot lookup must never break pricing
        return {}
