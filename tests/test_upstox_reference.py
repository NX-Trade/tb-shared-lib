# pylint: disable=line-too-long  # a table of master items reads best one per line
import datetime as dt

from tb_utils.broker.upstox_reference import (
    equity_universe,
    fno_index_symbols,
    fno_stock_symbols,
    futures_expiries,
    index_keys,
    index_option_expiries,
)


def _ms(d: str) -> int:
    return int(dt.datetime.fromisoformat(f"{d}T15:30:00+05:30").timestamp() * 1000)


ITEMS = [
    {"segment": "NSE_EQ", "instrument_type": "EQ", "trading_symbol": "RELIANCE", "isin": "INE002A01018",
     "name": "RELIANCE INDUSTRIES LTD", "instrument_key": "NSE_EQ|INE002A01018"},
    {"segment": "NSE_EQ", "instrument_type": "SM", "trading_symbol": "TINYSME", "isin": "INE999X01011"},
    {"segment": "NSE_EQ", "instrument_type": "EQ", "trading_symbol": "NIFTYBEES", "isin": "INF204KB14I2"},
    {"segment": "NSE_EQ", "instrument_type": "SG", "trading_symbol": "749RJ35", "isin": "IN2920250163"},
    {"segment": "NSE_FO", "instrument_type": "FUT", "underlying_type": "EQUITY", "underlying_symbol": "RELIANCE",
     "expiry": _ms("2026-12-29")},
    {"segment": "NSE_FO", "instrument_type": "FUT", "underlying_type": "INDEX", "underlying_symbol": "NIFTY",
     "expiry": _ms("2027-01-25")},
    {"segment": "NSE_FO", "instrument_type": "FUT", "underlying_type": "INDEX", "underlying_symbol": "NIFTY",
     "expiry": _ms("2026-11-24")},
    {"segment": "NSE_FO", "instrument_type": "CE", "underlying_type": "INDEX", "underlying_symbol": "NIFTY",
     "expiry": _ms("2026-12-15")},
    {"segment": "NSE_FO", "instrument_type": "PE", "underlying_type": "INDEX", "underlying_symbol": "NIFTY",
     "expiry": _ms("2026-12-08")},
    {"segment": "NSE_FO", "instrument_type": "CE", "underlying_type": "EQUITY", "underlying_symbol": "RELIANCE",
     "expiry": _ms("2026-12-29")},
    {"segment": "NSE_INDEX", "instrument_type": "INDEX", "trading_symbol": "NIFTY IT",
     "instrument_key": "NSE_INDEX|Nifty IT"},
]  # fmt: skip


def test_equity_universe_keeps_mainboard_company_shares_only():
    out = equity_universe(ITEMS)
    assert [r["symbol"] for r in out] == ["RELIANCE"]
    assert out[0]["isin"] == "INE002A01018" and out[0]["series"] == "EQ"


def test_fno_lists_and_expiries_come_from_the_contracts():
    today = dt.date(2026, 12, 8)
    assert fno_stock_symbols(ITEMS) == {"RELIANCE"}
    assert fno_index_symbols(ITEMS) == {"NIFTY"}
    assert futures_expiries(ITEMS, today) == [dt.date(2026, 12, 29), dt.date(2027, 1, 25)]
    assert index_option_expiries(ITEMS, today) == {
        "NIFTY": [dt.date(2026, 12, 8), dt.date(2026, 12, 15)]
    }


def test_index_keys_cover_sectoral_indices():
    assert index_keys(ITEMS) == {"NIFTY IT": "NSE_INDEX|Nifty IT"}
