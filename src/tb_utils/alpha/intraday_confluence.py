"""Pure 5-minute intraday confluence, VWAP Z-score, and 1m->5m candle resampling."""

from typing import Any

import numpy as np
import pandas as pd

INTRA_EMA_FAST = 5
INTRA_EMA_MID = 13
INTRA_EMA_SLOW = 21
INTRA_RSI_PERIOD = 14
INTRA_EFI_PERIOD = 13
INTRA_EFI_SIGNAL_PERIOD = 5
INTRA_ATR_PERIOD = 14
VWAP_ZSCORE_WINDOW = 20

RSI_BULL_MIN = 50.0
RSI_BULL_MAX = 72.0
RSI_BEAR_MIN = 28.0
RSI_BEAR_MAX = 50.0
VWAP_ZSCORE_BUY_MAX = 2.0
VWAP_ZSCORE_SELL_MIN = -2.0


def compute_rsi(series: pd.Series, period: int = INTRA_RSI_PERIOD) -> pd.Series:
    """Compute Wilder-smoothed RSI on a price series."""
    delta = series.diff()
    gain = delta.clip(lower=0)
    loss = (-delta).clip(lower=0)
    avg_gain = gain.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    rsi = 100.0 - (100.0 / (1.0 + rs))
    rsi = rsi.where(avg_loss != 0, 100.0)
    return rsi.where(~((avg_gain == 0) & (avg_loss == 0)), 50.0)


def resample_1m_candles(
    candles: list[list[Any]],
    symbol: str = "",
    timeframe: str = "5min",
) -> pd.DataFrame:
    """Resample raw 1-minute ``[ts, open, high, low, close, volume, ...]`` bars to OHLCV+VWAP."""
    if not candles:
        return pd.DataFrame()

    num_cols = len(candles[0])
    base_cols = ["timestamp", "open", "high", "low", "close", "volume"]
    cols = [*base_cols, "oi"][:num_cols] if num_cols >= 7 else base_cols[:num_cols]

    df = pd.DataFrame(candles, columns=cols)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df.drop_duplicates(subset=["timestamp"], inplace=True)
    df.set_index("timestamp", inplace=True)
    df.sort_index(inplace=True)
    df.drop(columns=["oi"], errors="ignore", inplace=True)
    df.index = df.index.tz_convert("Asia/Kolkata")

    end_time_filter = "15:25" if timeframe in ("5min", "5m") else "15:15"
    df_res = (
        df.resample(timeframe, closed="left", label="left")
        .agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"})
        .dropna(subset=["open"])
    )
    if df_res.empty:
        return df_res

    typical_price = (df_res["high"] + df_res["low"] + df_res["close"]) / 3.0
    tp_vol = typical_price * df_res["volume"]
    session_date = df_res.index.date
    cum_tp_vol = tp_vol.groupby(session_date).cumsum()
    cum_vol = df_res["volume"].groupby(session_date).cumsum()
    df_res["vwap"] = cum_tp_vol / cum_vol.replace(0, float("nan"))
    df_res = df_res.between_time("09:15", end_time_filter).copy()
    if symbol:
        df_res["symbol"] = symbol
    return df_res


def calculate_intraday_indicators(df_intra: pd.DataFrame) -> pd.DataFrame:
    """Compute 5m EMA(5/13/21), RSI(14), EFI(13/5), ATR(14), and VWAP Z-score."""
    df = df_intra.copy()
    close = df["close"].astype(float)
    volume = df["volume"].astype(float)
    high = df["high"].astype(float)
    low = df["low"].astype(float)

    df["ema_5"] = close.ewm(span=INTRA_EMA_FAST, adjust=False).mean()
    df["ema_13"] = close.ewm(span=INTRA_EMA_MID, adjust=False).mean()
    df["ema_21"] = close.ewm(span=INTRA_EMA_SLOW, adjust=False).mean()
    df["rsi_14"] = compute_rsi(close, INTRA_RSI_PERIOD)

    raw_force = close.diff() * volume
    df["efi_13"] = raw_force.ewm(span=INTRA_EFI_PERIOD, adjust=False).mean()
    df["efi_signal"] = df["efi_13"].ewm(span=INTRA_EFI_SIGNAL_PERIOD, adjust=False).mean()

    prev_close = close.shift(1)
    tr = pd.concat([high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1).max(
        axis=1
    )
    df["atr_14"] = tr.ewm(span=INTRA_ATR_PERIOD, adjust=False).mean()

    if "vwap" in df.columns:
        vwap_diff = close - df["vwap"].astype(float)
        roll_mean = vwap_diff.rolling(VWAP_ZSCORE_WINDOW, min_periods=5).mean()
        roll_std = vwap_diff.rolling(VWAP_ZSCORE_WINDOW, min_periods=5).std()
        df["vwap_zscore"] = (vwap_diff - roll_mean) / roll_std.replace(0, np.nan)
    else:
        df["vwap_zscore"] = np.nan

    return df


def _safe_float(val: Any) -> float | None:
    if val is None:
        return None
    fval = float(val)
    return None if np.isnan(fval) else round(fval, 4)


def _extract_snapshot(row: pd.Series) -> dict[str, float | None]:
    fields = (
        "close",
        "ema_5",
        "ema_13",
        "ema_21",
        "rsi_14",
        "efi_13",
        "efi_signal",
        "atr_14",
        "vwap",
        "vwap_zscore",
    )
    return {field: _safe_float(row.get(field)) for field in fields}


def _check_direction_flags(snap: dict[str, float | None], is_buy: bool) -> dict[str, bool]:
    close = snap["close"]
    ema_5, ema_13, ema_21 = snap["ema_5"], snap["ema_13"], snap["ema_21"]
    rsi_14, efi_13, efi_sig = snap["rsi_14"], snap["efi_13"], snap["efi_signal"]
    vwap, vwap_z = snap["vwap"], snap["vwap_zscore"]

    if is_buy:
        return {
            "ema_aligned": ema_5 > ema_13 > ema_21,
            "close_vs_vwap": True if vwap is None else close > vwap,
            "rsi_ok": RSI_BULL_MIN <= rsi_14 <= RSI_BULL_MAX,
            "efi_ok": efi_13 > 0 and efi_13 > efi_sig,
            "vwap_z_ok": True if vwap_z is None else vwap_z < VWAP_ZSCORE_BUY_MAX,
        }
    return {
        "ema_aligned": ema_5 < ema_13 < ema_21,
        "close_vs_vwap": True if vwap is None else close < vwap,
        "rsi_ok": RSI_BEAR_MIN <= rsi_14 <= RSI_BEAR_MAX,
        "efi_ok": efi_13 < 0 and efi_13 < efi_sig,
        "vwap_z_ok": True if vwap_z is None else vwap_z > VWAP_ZSCORE_SELL_MIN,
    }


def evaluate_intraday_confluence(df_ind: pd.DataFrame, direction: str = "BUY") -> dict[str, Any]:
    """Evaluate 5m momentum + VWAP confluence on the latest bar without 1D bias constraints."""
    if df_ind is None or df_ind.empty or "ema_5" not in df_ind.columns:
        return {"confirmed": False, "reason": "insufficient_bars"}

    snap = _extract_snapshot(df_ind.iloc[-1])
    required = ("close", "ema_5", "ema_13", "ema_21", "rsi_14", "efi_13", "efi_signal")
    if any(snap[k] is None for k in required):
        return {"confirmed": False, "reason": "nan_indicators"}

    flags = _check_direction_flags(snap, is_buy=direction.upper() == "BUY")
    confirmed = all(flags.values())
    reasons = [
        name
        for name, ok in (
            ("ema_not_aligned", flags["ema_aligned"]),
            ("wrong_side_of_vwap", flags["close_vs_vwap"]),
            (f"rsi_{snap['rsi_14']:.1f}_out_of_range", flags["rsi_ok"]),
            ("efi_unconfirmed", flags["efi_ok"]),
            (f"vwap_z_{snap['vwap_zscore'] or 0.0:+.2f}_extended", flags["vwap_z_ok"]),
        )
        if not ok
    ]
    return {
        "confirmed": confirmed,
        **flags,
        **snap,
        "reason": "confirmed" if confirmed else ",".join(reasons),
    }
