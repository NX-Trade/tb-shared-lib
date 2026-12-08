"""Unit tests for Upstox instrument resolver and master cache."""

import datetime as dt
import fnmatch
from unittest.mock import MagicMock

import pytest

from tb_utils.broker.upstox_instruments import (
    build_upstox_lookup,
    reset_upstox_circuit_breaker,
    resolve_near_month_future,
    resolve_upstox_instrument_key,
    select_futures_contracts,
)


@pytest.fixture(name="sample_master_items")
def sample_master_items_fixture():
    """Sample Upstox master feed items representing equity, index, options, and futures."""
    # 2026-09-29 15:30:00 IST -> epoch ms
    expiry_dt = dt.datetime(
        2026, 9, 29, 15, 30, tzinfo=dt.timezone(dt.timedelta(hours=5, minutes=30))
    )
    expiry_ms = int(expiry_dt.timestamp() * 1000)

    return [
        {
            "segment": "NSE_EQ",
            "name": "RELIANCE INDUSTRIES LIMITED",
            "trading_symbol": "RELIANCE",
            "isin": "INE002A01018",
            "instrument_key": "NSE_EQ|INE002A01018",
        },
        {
            "segment": "NSE_INDEX",
            "name": "Nifty 50",
            "trading_symbol": "NIFTY 50",
            "instrument_key": "NSE_INDEX|Nifty 50",
        },
        {
            "segment": "NSE_FO",
            "underlying_symbol": "ADANIPORTS",
            "instrument_type": "CE",
            "strike_price": 1800.0,
            "expiry": expiry_ms,
            "trading_symbol": "ADANIPORTS 1800 CE 29 SEP 26",
            "instrument_key": "NSE_FO|81397",
        },
        {
            "segment": "NSE_FO",
            "underlying_symbol": "BAJAJ-AUTO",
            "instrument_type": "PE",
            "strike_price": 11300.0,
            "expiry": expiry_ms,
            "trading_symbol": "BAJAJ-AUTO 11300 PE 29 SEP 26",
            "instrument_key": "NSE_FO|56480",
        },
        {
            "segment": "NSE_FO",
            "underlying_symbol": "ADANIPORTS",
            "instrument_type": "FUT",
            "strike_price": None,
            "expiry": expiry_ms,
            "trading_symbol": "ADANIPORTS FUT 29 SEP 26",
            "instrument_key": "NSE_FO|68419",
        },
    ]


def test_build_upstox_lookup(sample_master_items):
    lookup = build_upstox_lookup(sample_master_items)

    # Equity & Index
    assert lookup["RELIANCE"] == "NSE_EQ|INE002A01018"
    assert lookup["INE002A01018"] == "NSE_EQ|INE002A01018"
    assert lookup["NIFTY 50"] == "NSE_INDEX|Nifty 50"
    assert lookup["NIFTY50"] == "NSE_INDEX|Nifty 50"

    # Options (compact NSE symbols)
    assert lookup["ADANIPORTS26SEP1800CE"] == "NSE_FO|81397"
    assert lookup["ADANIPORTS26SEP291800CE"] == "NSE_FO|81397"
    assert lookup["ADANIPORTS 1800 CE 29 SEP 26"] == "NSE_FO|81397"

    # Hyphenated stock option
    assert lookup["BAJAJ-AUTO26SEP11300PE"] == "NSE_FO|56480"
    assert lookup["BAJAJAUTO26SEP11300PE"] == "NSE_FO|56480"
    assert lookup["BAJAJ-AUTO 11300 PE 29 SEP 26"] == "NSE_FO|56480"

    # Futures
    assert lookup["ADANIPORTS26SEPFUT"] == "NSE_FO|68419"


def test_resolve_already_formatted_key():
    assert resolve_upstox_instrument_key("NSE_EQ|INE002A01018") == "NSE_EQ|INE002A01018"
    assert resolve_upstox_instrument_key("NSE_FO|81397") == "NSE_FO|81397"
    assert resolve_upstox_instrument_key("NSE_INDEX|Nifty 50") == "NSE_INDEX|Nifty 50"


def test_resolve_from_redis():
    mock_redis = MagicMock()
    mock_redis.hget.return_value = b"NSE_FO|81397"

    key = resolve_upstox_instrument_key("ADANIPORTS26SEP1800CE", redis_client=mock_redis)
    assert key == "NSE_FO|81397"
    mock_redis.hget.assert_called_with("market:upstox:instruments", "ADANIPORTS26SEP1800CE")


def test_resolve_from_db():
    mock_row = MagicMock()
    mock_row.isin = "INE742F01042"
    mock_row.is_index = 0

    mock_db = MagicMock()
    mock_db.query.return_value.filter.return_value.first.return_value = mock_row

    key = resolve_upstox_instrument_key("ADANIPORTS", db=mock_db)
    assert key == "NSE_EQ|INE742F01042"


def test_resolve_derivative_safety_guard_never_returns_nse_eq():
    """Crucial safety test: an unresolvable option contract MUST NOT return NSE_EQ|..."""
    mock_db = MagicMock()
    mock_db.query.return_value.filter.return_value.first.return_value = None

    mock_redis = MagicMock()
    mock_redis.hget.return_value = None
    mock_redis.hlen.return_value = 50000  # not empty, so no cold fetch

    key = resolve_upstox_instrument_key(
        "NONEXISTENT26SEP99999CE",
        redis_client=mock_redis,
        db=mock_db,
    )
    # Must return None, NEVER "NSE_EQ|NONEXISTENT26SEP99999CE"
    assert key is None


def test_reset_upstox_circuit_breaker():
    mock_redis = MagicMock()
    res = reset_upstox_circuit_breaker(mock_redis, endpoint_class="order")
    assert res is True
    mock_redis.hset.assert_called_once_with(
        "http:breaker:UPSTOX:order",
        mapping={"state": 1, "failures": 0},
    )


def test_build_upstox_lookup_does_not_let_fo_name_shadow_equity():
    """NSE_FO `name == underlying_symbol` (e.g. 'BHEL') must never clobber NSE_EQ."""
    expiry_dt = dt.datetime(
        2026, 12, 29, 15, 30, tzinfo=dt.timezone(dt.timedelta(hours=5, minutes=30))
    )
    expiry_ms = int(expiry_dt.timestamp() * 1000)

    items = [
        # FO row BEFORE EQ row
        {
            "segment": "NSE_FO",
            "name": "BHEL",
            "underlying_symbol": "BHEL",
            "instrument_type": "FUT",
            "expiry": expiry_ms,
            "trading_symbol": "BHEL FUT 29 DEC 26",
            "instrument_key": "NSE_FO|58924",
        },
        {
            "segment": "NSE_EQ",
            "name": "BHARAT HEAVY ELECTRICALS LIMITED",
            "trading_symbol": "BHEL",
            "isin": "INE257A01026",
            "instrument_key": "NSE_EQ|INE257A01026",
        },
        # FO row AFTER EQ row
        {
            "segment": "NSE_FO",
            "name": "BHEL",
            "underlying_symbol": "BHEL",
            "instrument_type": "CE",
            "strike_price": 260.0,
            "expiry": expiry_ms,
            "trading_symbol": "BHEL 260 CE 29 DEC 26",
            "instrument_key": "NSE_FO|58925",
        },
    ]

    lookup = build_upstox_lookup(items)

    assert lookup["BHEL"] == "NSE_EQ|INE257A01026"
    assert lookup["BHEL26DECFUT"] == "NSE_FO|58924"
    assert lookup["BHEL26DEC260CE"] == "NSE_FO|58925"
    assert lookup["BHEL 260 CE 29 DEC 26"] == "NSE_FO|58925"


def test_resolve_ignores_poisoned_nse_fo_redis_entry_for_spot_symbol(monkeypatch):
    """A stale NSE_FO key under a plain ticker in Redis must fall back to DB NSE_EQ|<isin>."""
    monkeypatch.setattr("tb_utils.broker.upstox_instruments._IN_MEMORY_KEY_CACHE", {})
    mock_redis = MagicMock()
    mock_redis.hget.return_value = b"NSE_FO|58924"

    mock_row = MagicMock()
    mock_row.isin = "INE257A01026"
    mock_row.is_index = 0
    mock_db = MagicMock()
    mock_db.query.return_value.filter.return_value.first.return_value = mock_row

    assert resolve_upstox_instrument_key("BHEL", redis_client=mock_redis, db=mock_db) == (
        "NSE_EQ|INE257A01026"
    )
    # Valid spaced Upstox derivative contract still resolves via Redis
    mock_redis.hget.return_value = b"NSE_FO|81397"
    assert resolve_upstox_instrument_key(
        "ADANIPORTS 1800 CE 29 SEP 26", redis_client=mock_redis
    ) == ("NSE_FO|81397")


class _FakeHash:
    def __init__(self, fields):
        self.fields = fields

    def hscan_iter(self, _name, match, count=None):  # pylint: disable=unused-argument
        return [
            (f.encode(), k.encode()) for f, k in self.fields.items() if fnmatch.fnmatch(f, match)
        ]


def test_near_month_future_rolls_after_expiry():
    cache = _FakeHash({
        "NIFTY26DEC29FUT": "NSE_FO|58875", "NIFTY26DECFUT": "NSE_FO|58875",
        "NIFTY27JAN25FUT": "NSE_FO|60000", "NIFTYNXT5026DEC29FUT": "NSE_FO|1",
    })  # fmt: skip
    assert resolve_near_month_future(cache, "NIFTY", dt.date(2026, 12, 8)) == (
        "NSE_FO|58875",
        dt.date(2026, 12, 29),
    )
    assert resolve_near_month_future(cache, "NIFTY", dt.date(2026, 12, 30)) == (
        "NSE_FO|60000",
        dt.date(2027, 1, 25),
    )
    assert resolve_near_month_future(cache, "BANKNIFTY", dt.date(2026, 12, 8)) is None
    assert resolve_near_month_future(None, "NIFTY", dt.date(2026, 12, 8)) is None


def _fut(sym, key, y, m, d, seg="NSE_FO", kind="FUT"):
    ist_midnight = dt.datetime(y, m, d, 14, 30, tzinfo=dt.UTC)  # 20:00 IST on expiry day
    return {
        "segment": seg, "instrument_type": kind, "underlying_symbol": sym, "instrument_key": key,
        "expiry": int(ist_midnight.timestamp() * 1000), "lot_size": 75,
        "trading_symbol": f"{sym} FUT", "underlying_key": f"NSE_INDEX|{sym}",
    }  # fmt: skip


def test_select_futures_keeps_the_two_nearest_unexpired_per_underlying():
    items = [
        _fut("NIFTY", "K_NOV", 2026, 11, 25),
        _fut("NIFTY", "K_FEB", 2027, 2, 23),
        _fut("NIFTY", "K_DEC", 2026, 12, 29),
        _fut("NIFTY", "K_JAN", 2027, 1, 25),
        _fut("TCS", "T_DEC", 2026, 12, 29),
        _fut("TCS", "T_OPT", 2026, 12, 29, kind="CE"),
        _fut("TCS", "T_BSE", 2026, 12, 29, seg="BSE_FO"),
    ]
    picked = select_futures_contracts(items, dt.date(2026, 12, 8))
    assert [(c["symbol"], c["instrument_key"], c["expiry"]) for c in picked] == [
        ("NIFTY", "K_DEC", "2026-12-29"),
        ("NIFTY", "K_JAN", "2027-01-25"),
        ("TCS", "T_DEC", "2026-12-29"),
    ]
    assert picked[0]["lot_size"] == 75 and picked[0]["underlying_key"] == "NSE_INDEX|NIFTY"
