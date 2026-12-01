"""Tests for pure 5m intraday confluence, VWAP Z-score, and 1m resampling."""

import datetime as dt

import pandas as pd

from tb_utils.alpha import (
    calculate_intraday_indicators,
    evaluate_intraday_confluence,
    resample_1m_candles,
)


def _make_1m_bars(count: int = 120, trend: float = 0.2, volume: float = 1000.0) -> list[list]:
    start = dt.datetime(2026, 7, 15, 9, 15, tzinfo=dt.timezone(dt.timedelta(hours=5, minutes=30)))
    bars = []
    price = 100.0
    for i in range(count):
        ts = (start + dt.timedelta(minutes=i)).isoformat()
        open_p = price
        close_p = price + trend
        high_p = max(open_p, close_p) + 0.1
        low_p = min(open_p, close_p) - 0.1
        bars.append([ts, open_p, high_p, low_p, close_p, volume + i * 10])
        price = close_p
    return bars


def test_resample_1m_candles_and_vwap():
    bars = _make_1m_bars(count=60, trend=0.1)
    df = resample_1m_candles(bars, symbol="SBIN", timeframe="5min")
    assert len(df) == 12
    assert list(df["symbol"].unique()) == ["SBIN"]
    assert "vwap" in df.columns
    assert df["vwap"].notna().all()


def test_evaluate_intraday_confluence_bullish_and_vwap_z_cap():
    bars = _make_1m_bars(count=150, trend=0.15)
    df_5m = resample_1m_candles(bars, symbol="RELIANCE", timeframe="5min")
    df_ind = calculate_intraday_indicators(df_5m)
    res = evaluate_intraday_confluence(df_ind, direction="BUY")
    assert res["ema_aligned"] is True
    assert res["close_vs_vwap"] is True
    assert res["efi_ok"] is True
    assert res["vwap_zscore"] is not None

    # Force RSI into valid bullish band [50, 72] and check vwap_zscore > +2.0 rejection
    df_ind.iloc[-1, df_ind.columns.get_loc("rsi_14")] = 62.0
    df_ind.iloc[-1, df_ind.columns.get_loc("vwap_zscore")] = 1.1
    assert evaluate_intraday_confluence(df_ind, direction="BUY")["confirmed"] is True

    df_ind.iloc[-1, df_ind.columns.get_loc("vwap_zscore")] = 2.3
    rejected = evaluate_intraday_confluence(df_ind, direction="BUY")
    assert rejected["confirmed"] is False
    assert rejected["vwap_z_ok"] is False
    assert "extended" in rejected["reason"]


def test_evaluate_intraday_confluence_empty_returns_unconfirmed():
    res = evaluate_intraday_confluence(pd.DataFrame(), direction="BUY")
    assert res["confirmed"] is False
    assert res["reason"] == "insufficient_bars"
