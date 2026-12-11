"""Common Utils."""

import logging
from typing import Optional

logger = logging.getLogger(__name__)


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
