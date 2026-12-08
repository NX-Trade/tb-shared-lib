"""Upstox instrument master cache and key resolution.

Maintains a comprehensive mapping of NSE equities, indices, and F&O derivative
contracts from Upstox's daily instrument master feed
(``https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz``).

Upstox API v2 requires exact instrument keys:
- Equities: ``NSE_EQ|{isin}`` (e.g. ``NSE_EQ|INE742F01042``)
- Indices: ``NSE_INDEX|{name}`` (e.g. ``NSE_INDEX|Nifty 50``)
- F&O Contracts (Options & Futures): ``NSE_FO|{exchange_token}``
  (e.g. ``NSE_FO|81397`` for ``ADANIPORTS26SEP1800CE``,
  ``NSE_FO|56480`` for ``BAJAJ-AUTO26SEP11300PE``)

Sending an invalid key such as ``NSE_EQ|ADANIPORTS26SEP1800CE`` causes an HTTP 400
bad request which trips the provider circuit breaker and halts order placement
for all symbols. This module ensures derivative symbols are accurately resolved to
``NSE_FO|{token}`` and never erroneously formatted as ``NSE_EQ``.
"""

import datetime as dt
import gzip
import json
import logging
import urllib.parse
import urllib.request
from typing import Any, Optional

import requests
from sqlalchemy import func
from sqlalchemy.orm import Session

from tb_utils.config.apiconfig import UpstoxApiConfig
from tb_utils.models.instrument import Instrument
from tb_utils.utils.enums import InstrumentTypeEnum
from tb_utils.utils.symbol_parser import parse_trading_symbol

logger = logging.getLogger(__name__)

UPSTOX_NSE_INSTRUMENTS_URL: str = (
    "https://assets.upstox.com/market-quote/instruments/exchange/NSE.json.gz"
)
REDIS_KEY_UPSTOX_INSTRUMENTS: str = "market:upstox:instruments"

MONTH_NAMES: list[str] = [
    "JAN",
    "FEB",
    "MAR",
    "APR",
    "MAY",
    "JUN",
    "JUL",
    "AUG",
    "SEP",
    "OCT",
    "NOV",
    "DEC",
]

_IN_MEMORY_KEY_CACHE: dict[str, str] = {}

_PRIMARY_KEY_PREFIXES = ("NSE_EQ|", "NSE_INDEX|")
_DERIVATIVE_TYPES = frozenset({"CE", "PE", "FUT"})


def _set_lookup(
    lookup: dict[str, str], map_key: str, instrument_key: str, *, primary: bool
) -> None:
    """Write ``lookup[map_key] = instrument_key`` without letting FO clobber EQ/INDEX."""
    existing = lookup.get(map_key)
    if not primary and existing and existing.startswith(_PRIMARY_KEY_PREFIXES):
        return
    lookup[map_key] = instrument_key


def _index_fo_contract(lookup: dict[str, str], item: dict[str, Any], key: str) -> None:
    """Index compact monthly/weekly NSE option and future symbols for an ``NSE_FO`` row."""
    underlying = (item.get("underlying_symbol") or item.get("asset_symbol") or "").upper().strip()
    inst_type = (item.get("instrument_type") or "").upper().strip()
    strike = item.get("strike_price")
    expiry_ms = item.get("expiry")
    if not (underlying and expiry_ms):
        return

    # Upstox expiry is millisecond epoch in UTC. IST is UTC+5:30.
    exp_ist = dt.datetime.fromtimestamp(expiry_ms / 1000, tz=dt.UTC) + dt.timedelta(
        hours=5, minutes=30
    )
    yy = exp_ist.strftime("%y")
    mon = MONTH_NAMES[exp_ist.month - 1]
    dd = exp_ist.strftime("%d")
    underlying_clean = underlying.replace("-", "")

    if inst_type in ("CE", "PE") and strike is not None:
        strike_str = f"{strike:.2f}".rstrip("0").rstrip(".")
        m_char = (
            str(exp_ist.month)
            if exp_ist.month < 10
            else ("O" if exp_ist.month == 10 else ("N" if exp_ist.month == 11 else "D"))
        )
        for prefix in (underlying, underlying_clean):
            lookup[f"{prefix}{yy}{mon}{strike_str}{inst_type}"] = key
            lookup[f"{prefix}{yy}{mon}{dd}{strike_str}{inst_type}"] = key
            lookup[f"{prefix}{yy}{m_char}{dd}{strike_str}{inst_type}"] = key
    elif inst_type == "FUT":
        for prefix in (underlying, underlying_clean):
            lookup[f"{prefix}{yy}{mon}FUT"] = key
            lookup[f"{prefix}{yy}{mon}{dd}FUT"] = key


def _looks_like_derivative(clean_symbol: str) -> bool:
    """Return True if ``clean_symbol`` is an option or future contract rather than a spot ticker."""
    try:
        parsed = parse_trading_symbol(clean_symbol)
        if parsed.instrument_type in (
            InstrumentTypeEnum.CE,
            InstrumentTypeEnum.PE,
            InstrumentTypeEnum.FUT,
        ):
            return True
    except Exception:
        if any(clean_symbol.endswith(suffix) for suffix in ("CE", "PE", "FUT")):
            return True
    return any(tok in ("CE", "PE", "FUT") for tok in clean_symbol.split())


def build_upstox_lookup(items: list[dict[str, Any]]) -> dict[str, str]:
    """Parse Upstox instrument master items into a comprehensive symbol-to-key dictionary.

    Maps:
    - Raw trading_symbol (with and without spaces)
    - Underlying company name (equities & indices only — never F&O contracts)
    - ISIN
    - Standard NSE compact option format (``UNDERLYING + YY + MON + STRIKE + TYPE``)
    - Weekly option formats (with day and single-char month format)
    - Standard NSE futures format (``UNDERLYING + YY + MON + FUT``)

    Args:
        items: List of raw instrument dicts parsed from Upstox ``NSE.json.gz``.

    Returns:
        Dictionary mapping normalized symbol strings to ``instrument_key``.
    """
    lookup: dict[str, str] = {}

    for d in items:
        key = d.get("instrument_key")
        if not key:
            continue

        seg = d.get("segment")
        raw_ts = (d.get("trading_symbol") or "").upper().strip()
        name = (d.get("name") or "").upper().strip()
        isin = (d.get("isin") or "").upper().strip()
        is_derivative_item = (seg is not None and seg.endswith("_FO")) or (
            (d.get("instrument_type") or "").upper().strip() in _DERIVATIVE_TYPES
        )
        is_primary = (seg in ("NSE_EQ", "NSE_INDEX")) or key.startswith(_PRIMARY_KEY_PREFIXES)

        if raw_ts:
            for variant in (
                raw_ts,
                raw_ts.replace(" ", ""),
                raw_ts.replace("-", ""),
                raw_ts.replace(" ", "").replace("-", ""),
            ):
                _set_lookup(lookup, variant, key, primary=is_primary)
        if name and not is_derivative_item:
            # Derivative rows often set `name` to the bare underlying symbol (e.g. "BHEL");
            # skip them so an NSE_FO token never shadows the equity NSE_EQ|<isin> key.
            _set_lookup(lookup, name, key, primary=is_primary)
            _set_lookup(lookup, name.replace(" ", ""), key, primary=is_primary)
        if isin:
            _set_lookup(lookup, isin, key, primary=is_primary)

        if seg == "NSE_FO":
            _index_fo_contract(lookup, d, key)

    return lookup


def download_upstox_instruments(url: Optional[str] = None) -> list[dict[str, Any]]:
    """The raw Upstox NSE instrument master (a list of dicts)."""
    req = urllib.request.Request(
        url or UPSTOX_NSE_INSTRUMENTS_URL,
        headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        with gzip.GzipFile(fileobj=resp) as gz:
            return json.load(gz)


def select_futures_contracts(
    items: list[dict[str, Any]], today: dt.date, *, per_underlying: int = 2
) -> list[dict[str, Any]]:
    """The nearest ``per_underlying`` unexpired NSE futures of every underlying (stocks, indices).

    Each entry: ``instrument_key``, ``symbol`` (the underlying, e.g. ``NIFTY``), ``expiry`` (ISO
    date, IST), ``lot_size``, ``trading_symbol`` and ``underlying_key`` (its ``NSE_EQ`` or
    ``NSE_INDEX`` key).
    """
    by_underlying: dict[str, list[dict[str, Any]]] = {}
    for item in items:
        if (item.get("segment") or "") != "NSE_FO" or (item.get("instrument_type") or "") != "FUT":
            continue
        underlying = (
            (item.get("underlying_symbol") or item.get("asset_symbol") or "").upper().strip()
        )
        expiry_ms = item.get("expiry")
        if not underlying or not expiry_ms or not item.get("instrument_key"):
            continue
        expiry = (
            dt.datetime.fromtimestamp(expiry_ms / 1000, tz=dt.UTC)
            + dt.timedelta(hours=5, minutes=30)
        ).date()
        if expiry < today:
            continue
        by_underlying.setdefault(underlying, []).append(
            {
                "instrument_key": item["instrument_key"],
                "symbol": underlying,
                "expiry": expiry.isoformat(),
                "lot_size": item.get("lot_size"),
                "trading_symbol": item.get("trading_symbol"),
                "underlying_key": item.get("underlying_key"),
            }
        )
    contracts: list[dict[str, Any]] = []
    for rows in by_underlying.values():
        contracts.extend(sorted(rows, key=lambda r: r["expiry"])[:per_underlying])
    return sorted(contracts, key=lambda r: (r["symbol"], r["expiry"]))


def fetch_and_parse_upstox_instruments(url: Optional[str] = None) -> dict[str, str]:
    """Download Upstox compressed instrument master and build symbol lookup mapping.

    Args:
        url: Master file URL (defaults to ``UPSTOX_NSE_INSTRUMENTS_URL``).

    Returns:
        Dictionary mapping all symbol variants to Upstox ``instrument_key``.
    """
    target_url = url or UPSTOX_NSE_INSTRUMENTS_URL
    logger.info("Fetching Upstox instrument master from %s...", target_url)

    data = download_upstox_instruments(target_url)
    logger.info("Fetched %d raw items from Upstox master feed. Building lookup...", len(data))
    lookup = build_upstox_lookup(data)
    logger.info("Constructed Upstox lookup map with %d entries.", len(lookup))
    return lookup


def sync_upstox_instruments_to_redis(
    redis_client: Any,
    ttl_seconds: int = 172800,  # 48 hours
    chunk_size: int = 10000,
) -> int:
    """Download Upstox master file and cache all instrument keys in Redis.

    Args:
        redis_client: Connected Redis client.
        ttl_seconds: Redis hash TTL in seconds (default 48 hours).
        chunk_size: Pipelining batch size.

    Returns:
        Total number of keys written to Redis.
    """
    if redis_client is None:
        logger.warning("No Redis client provided. Skipping Upstox instrument sync to Redis.")
        return 0

    try:
        lookup = fetch_and_parse_upstox_instruments()
        if not lookup:
            logger.warning("Empty Upstox instrument lookup. Aborting Redis sync.")
            return 0

        # Update in-memory cache as well
        _IN_MEMORY_KEY_CACHE.update(lookup)

        # Write to Redis Hash in chunks
        items = list(lookup.items())
        total = len(items)

        for i in range(0, total, chunk_size):
            chunk = dict(items[i : i + chunk_size])
            redis_client.hset(REDIS_KEY_UPSTOX_INSTRUMENTS, mapping=chunk)

        redis_client.expire(REDIS_KEY_UPSTOX_INSTRUMENTS, ttl_seconds)
        logger.info(
            "Successfully synced %d Upstox instrument keys into Redis hash %s.",
            total,
            REDIS_KEY_UPSTOX_INSTRUMENTS,
        )
        return total
    except Exception as exc:
        logger.exception("Failed to sync Upstox instruments to Redis: %s", exc)
        return 0


def _cache_resolved(symbol: str, clean_symbol: str, key: str) -> str:
    _IN_MEMORY_KEY_CACHE[symbol] = key
    _IN_MEMORY_KEY_CACHE[clean_symbol] = key
    return key


def _resolve_from_redis(
    redis_client: Optional[Any],
    clean_symbol: str,
    *,
    is_derivative: bool,
    cold_prime: bool = False,
) -> Optional[str]:
    if redis_client is None:
        return None
    try:
        if cold_prime and redis_client.hlen(REDIS_KEY_UPSTOX_INSTRUMENTS) == 0:
            logger.info("Redis Upstox instruments hash is empty. Priming from master feed...")
            sync_upstox_instruments_to_redis(redis_client)
        for field in (clean_symbol, clean_symbol.replace("-", ""), clean_symbol.replace(" ", "")):
            val = redis_client.hget(REDIS_KEY_UPSTOX_INSTRUMENTS, field)
            if not val:
                continue
            decoded = val.decode("utf-8") if isinstance(val, bytes) else str(val)
            if not is_derivative and decoded.startswith("NSE_FO|"):
                logger.warning(
                    "Ignoring poisoned NSE_FO key %s in Redis for spot ticker %s.",
                    decoded,
                    clean_symbol,
                )
                return None
            return decoded
    except Exception as exc:
        logger.warning("Redis lookup failed for Upstox instrument %s: %s", clean_symbol, exc)
    return None


def _resolve_from_db(db: Optional[Session], clean_symbol: str) -> Optional[str]:
    if db is None:
        return None
    try:
        row = (
            db.query(Instrument.isin, Instrument.is_index)
            .filter(func.upper(Instrument.symbol) == clean_symbol)
            .first()
        )
        if not row:
            return None
        if row.is_index == 1:
            return f"NSE_INDEX|{clean_symbol}"
        return f"NSE_EQ|{row.isin}" if row.isin else f"NSE_EQ|{clean_symbol}"
    except Exception as exc:
        logger.warning("DB lookup failed for Upstox instrument %s: %s", clean_symbol, exc)
        return None


def _resolve_via_search_api(
    access_token: Optional[str],
    clean_symbol: str,
    *,
    is_derivative: bool,
    redis_client: Optional[Any],
) -> Optional[str]:
    if not access_token:
        return None
    try:
        params: dict[str, str] = {"query": clean_symbol}
        if is_derivative:
            params["segments"] = "FO"
        resp = requests.get(
            UpstoxApiConfig.url("/instruments/search"),
            headers=UpstoxApiConfig.bearer_headers(access_token),
            params=params,
            timeout=10,
        )
        if not resp.ok:
            return None
        items = resp.json().get("data", [])
        if not items:
            return None
        target_no_space = clean_symbol.replace(" ", "")
        target_no_dash = clean_symbol.replace("-", "")
        for item in items:
            item_ts = (item.get("trading_symbol") or "").upper().replace(" ", "")
            item_key = item.get("instrument_key")
            if item_key and item_ts in (target_no_space, target_no_dash):
                if redis_client is not None:
                    try:
                        redis_client.hset(REDIS_KEY_UPSTOX_INSTRUMENTS, clean_symbol, item_key)
                    except Exception:
                        pass
                return item_key
        return items[0].get("instrument_key")
    except Exception as exc:
        logger.warning("Upstox Search API failed for %s: %s", clean_symbol, exc)
        return None


def _extract_formatted_key(symbol: str, raw: str) -> tuple[Optional[str], str]:
    """Return ``(resolved_key, clean_symbol)`` if ``raw`` is already formatted or an ISIN."""
    if "|" in raw:
        prefix, token = raw.split("|", 1)
        token_clean = token.upper().replace("-EQ", "").strip()
        if token_clean.startswith(("INE", "INF", "IN9")) and len(token_clean) == 12:
            return _cache_resolved(symbol, token_clean, f"{prefix}|{token_clean}"), token_clean
        if prefix in ("NSE_INDEX", "BSE_INDEX", "NSE_FO"):
            _IN_MEMORY_KEY_CACHE[symbol] = raw
            return raw, token_clean
        return None, token_clean
    clean_symbol = raw.upper().replace("-EQ", "").strip()
    if clean_symbol.startswith(("INE", "INF", "IN9")) and len(clean_symbol) == 12:
        return _cache_resolved(symbol, clean_symbol, f"NSE_EQ|{clean_symbol}"), clean_symbol
    return None, clean_symbol


def resolve_upstox_instrument_key(
    symbol: str,
    redis_client: Optional[Any] = None,
    db: Optional[Session] = None,
    access_token: Optional[str] = None,
) -> Optional[str]:
    """Resolve a stock or derivative contract symbol to an Upstox instrument key.

    Resolution hierarchy:
    1. Already formatted key (``NSE_EQ|...``, ``NSE_FO|...``, ``NSE_INDEX|...``, etc.)
    2. In-memory cache
    3. Redis hash ``market:upstox:instruments``
    4. Database ``Instrument`` table (for equities ISIN / index)
    5. Automatic cold-cache sync to Redis from master feed if Redis hash is empty
    6. Upstox Search API (``GET /v2/instruments/search``) if token available
    7. Fallback guard: if contract is a derivative (Option / Future) and still
       unresolved, returns ``None`` to prevent circuit breaker trip.

    Args:
        symbol: Symbol or contract string (e.g. 'ADANIPORTS26SEP1800CE', 'RELIANCE', 'NIFTY 50').
        redis_client: Optional Redis client.
        db: Optional SQLAlchemy Session.
        access_token: Optional Upstox Bearer token for search API fallback.

    Returns:
        Valid Upstox instrument_key string or None if unresolvable.
    """
    if not symbol:
        return None

    direct_key, clean_symbol = _extract_formatted_key(symbol, symbol.strip())
    if direct_key:
        return direct_key

    # Detect whether symbol is a derivative contract up front so cached NSE_FO
    # keys can never shadow a plain equity/index ticker (e.g. "BHEL" -> NSE_FO|...).
    is_derivative = _looks_like_derivative(clean_symbol)

    cached_key = _IN_MEMORY_KEY_CACHE.get(clean_symbol)
    if cached_key and (is_derivative or not cached_key.startswith("NSE_FO|")):
        return cached_key

    resolved = (
        _resolve_from_redis(redis_client, clean_symbol, is_derivative=is_derivative)
        or _resolve_from_db(db, clean_symbol)
        or _resolve_from_redis(
            redis_client, clean_symbol, is_derivative=is_derivative, cold_prime=True
        )
        or _resolve_via_search_api(
            access_token, clean_symbol, is_derivative=is_derivative, redis_client=redis_client
        )
    )
    if resolved:
        return _cache_resolved(symbol, clean_symbol, resolved)

    if is_derivative:
        logger.error(
            "Could not resolve Upstox instrument key for derivative contract %s. "
            "Rejecting to prevent circuit breaker trip.",
            clean_symbol,
        )
        return None

    return _cache_resolved(symbol, clean_symbol, f"NSE_EQ|{clean_symbol}")


def reset_upstox_circuit_breaker(redis_client: Any, endpoint_class: str = "order") -> bool:
    """Reset the Upstox circuit breaker to CLOSED in Redis.

    Args:
        redis_client: Connected Redis client.
        endpoint_class: Circuit breaker endpoint class (default 'order').

    Returns:
        True if breaker was successfully reset.
    """
    if redis_client is None:
        return False
    try:
        key = f"http:breaker:UPSTOX:{endpoint_class}"
        redis_client.hset(key, mapping={"state": 1, "failures": 0})
        logger.info("Successfully reset Upstox circuit breaker for %s to CLOSED in Redis.", key)
        return True
    except Exception as exc:
        logger.exception("Failed to reset Upstox circuit breaker in Redis: %s", exc)
        return False


def resolve_near_month_future(
    redis_client: Any, underlying: str, today: dt.date, *, months_ahead: int = 2
) -> Optional[tuple[str, dt.date]]:
    """The Upstox key and expiry of ``underlying``'s nearest future expiring on or after ``today``.

    Read from the instrument cache (``market:upstox:instruments``), whose dated futures fields look
    like ``NIFTY26DEC29FUT``. Returns None when the cache holds no such contract.
    """
    if redis_client is None:
        return None
    underlying = underlying.upper().replace("-", "")
    found: list[tuple[dt.date, str]] = []
    year, month = today.year, today.month
    for _ in range(months_ahead + 1):
        stem = f"{underlying}{year % 100:02d}{MONTH_NAMES[month - 1]}"
        for field, key in redis_client.hscan_iter(
            REDIS_KEY_UPSTOX_INSTRUMENTS, match=f"{stem}??FUT", count=5000
        ):
            field = field.decode() if isinstance(field, bytes) else str(field)
            key = key.decode() if isinstance(key, bytes) else str(key)
            day = field[len(stem) : len(stem) + 2]
            if day.isdigit():
                expiry = dt.date(year, month, int(day))
                if expiry >= today:
                    found.append((expiry, key))
        if found:
            break
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    if not found:
        return None
    expiry, key = min(found)
    return key, expiry
