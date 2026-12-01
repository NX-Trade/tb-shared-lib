"""Shared 1-minute to 5-minute intraday candle loader (Redis cache -> Upstox REST fallback)."""

import datetime as dt
import logging
from typing import Any, Optional
from urllib.parse import quote

import pandas as pd
import requests

from tb_utils.alpha.intraday_confluence import resample_1m_candles

logger = logging.getLogger(__name__)

UPSTOX_INTRADAY_URL = (
    "https://api.upstox.com/v2/historical-candle/intraday/{instrument_key}/1minute"
)
UPSTOX_HISTORICAL_URL = (
    "https://api.upstox.com/v2/historical-candle/{instrument_key}/1minute/{to_date}/{from_date}"
)
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def _fetch_upstox_json(url: str, token: str, timeout: float = 10.0) -> list[list[Any]]:
    try:
        resp = requests.get(
            url,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            timeout=timeout,
        )
        if resp.status_code != 200:
            logger.debug("Upstox candle GET %s returned HTTP %s", url, resp.status_code)
            return []
        payload = resp.json() or {}
        return list((payload.get("data") or {}).get("candles") or [])
    except Exception:  # pylint: disable=broad-exception-caught
        logger.warning("Upstox candle GET failed for %s", url, exc_info=True)
        return []


def load_intraday_5m_candles(
    symbol: str,
    *,
    instrument_key: Optional[str] = None,
    isin: Optional[str] = None,
    redis_store: Optional[Any] = None,
    days: int = 5,
    max_cache_age_seconds: int = 300,
) -> pd.DataFrame:
    """Return 5m OHLCV+VWAP DataFrame for ``symbol`` using fresh Redis 1m cache or Upstox REST."""
    now = dt.datetime.now(IST)
    candles: list[list[Any]] = []

    if redis_store is not None:
        cached = redis_store.get_cached_market_candles(symbol, security_type="EQUITY")
        if cached and cached.get("candles") and cached.get("updated_at"):
            try:
                updated_at = dt.datetime.fromisoformat(cached["updated_at"])
                if (now - updated_at).total_seconds() <= max_cache_age_seconds:
                    candles = list(cached["candles"])
            except ValueError:
                pass

    if not candles:
        key = instrument_key or (f"NSE_EQ|{isin}" if isin else "")
        token = redis_store.get_upstox_access_token() if redis_store is not None else None
        if not key or not token:
            return pd.DataFrame()
        encoded_key = quote(key, safe="")
        to_date = now.date().isoformat()
        from_date = (now.date() - dt.timedelta(days=days)).isoformat()
        intra_url = UPSTOX_INTRADAY_URL.format(instrument_key=encoded_key)
        hist_url = UPSTOX_HISTORICAL_URL.format(
            instrument_key=encoded_key, to_date=to_date, from_date=from_date
        )
        candles.extend(_fetch_upstox_json(intra_url, token))
        candles.extend(_fetch_upstox_json(hist_url, token))

    if not candles:
        return pd.DataFrame()
    return resample_1m_candles(candles, symbol=symbol, timeframe="5min")
