"""Are an expiry's options cheap or rich against the expected move? (owner, 18 Dec 2026). Pure.

Compares the option market's price for the move to expiry (ATM implied volatility, calendar days,
as Upstox and ``tb_utils.greeks`` quote it) with a forecast of the move that will actually happen:

* **Realised variance per session** from 5-minute bars: the sum of squared 5-minute log returns, the
  first bar's own open-to-close move, and the squared overnight gap (previous session's last close
  to this session's first open).
* **HAR-RV forecast** (Corsi 2009) on log variance: the next 5 sessions' mean variance regressed on
  the last session's, the last 5 sessions' and the last 22 sessions' mean, fitted on every target
  already known, with Duan's smearing back from logs.
* **Same clock as IV:** forecast variance per session x sessions left to expiry, annualised over
  calendar days (x 365 / calendar days), exactly as ``scripts/study_nifty_vol_premium.py`` measured.

``ratio = IV / forecast``. Cut-offs are the study's in-sample terciles for NIFTY weeklies entered
4-8 calendar days before expiry (2024-2026): below 0.97 CHEAP, above 1.08 RICH. In that study,
selling premium in CHEAP weeks lost in both halves (out-of-sample t -1.8) and in RICH weeks earned
(out-of-sample t 2.8, 16 weeks). Outside that window, and for any stock, the reading is shown but
marked untested (``tested``). It is information: nothing trades on it.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Optional

import numpy as np

CHEAP_BELOW = 0.97
RICH_ABOVE = 1.08
TESTED_DAYS = (4.0, 8.0)  # calendar days to expiry the cut-offs were measured on
TESTED_SYMBOLS = frozenset({"NIFTY50", "NIFTY"})
MIN_BARS_PER_SESSION = 60  # a half-filled day would understate its variance
MIN_TRAIN_ROWS = 200
HAR_HORIZON = 5

CHEAP = "CHEAP"
FAIR = "FAIR"
RICH = "RICH"

READING = {
    CHEAP: (
        "Options are cheap against the move expected: selling premium is a poor bet; "
        "buy, or use debit structures."
    ),
    FAIR: "Options are priced about right for the move expected: no edge from the side you take.",
    RICH: (
        "Options are rich against the move expected: selling premium (defined-risk) has the edge."
    ),
}


@dataclass(frozen=True)
class Bar:
    """One 5-minute bar: its session day and its open and close."""

    day: date
    open: float
    close: float


def session_variances(bars: Sequence[Bar]) -> list[tuple[date, float]]:
    """Realised variance of each complete session, oldest first. Bars must be in time order."""
    out: list[tuple[date, float]] = []
    prev_close: Optional[float] = None
    day: Optional[date] = None
    intraday = 0.0
    count = 0
    first_open = 0.0
    last_close = 0.0

    def close_day() -> None:
        nonlocal prev_close
        if day is None:
            return
        if count >= MIN_BARS_PER_SESSION:
            gap = math.log(first_open / prev_close) ** 2 if prev_close else 0.0
            out.append((day, intraday + gap))
        prev_close = last_close

    for b in bars:
        if b.open <= 0 or b.close <= 0:
            continue
        if b.day != day:
            close_day()
            day, count, first_open = b.day, 0, b.open
            intraday = math.log(b.close / b.open) ** 2
        else:
            intraday += math.log(b.close / last_close) ** 2
        last_close = b.close
        count += 1
    close_day()
    return out


def har_forecast(variances: Sequence[float]) -> Optional[float]:
    """Forecast mean variance per session over the next 5 sessions, from the last stored one.

    Fitted on every row whose 5-session target is fully known. None with too little history.
    """
    v = np.clip(np.asarray(variances, dtype=float), 1e-9, None)
    n = len(v)
    if n < MIN_TRAIN_ROWS + 22 + HAR_HORIZON:
        return None
    logv = np.log(v)
    csum = np.concatenate([[0.0], np.cumsum(v)])

    def mean_back(i: int, k: int) -> float:  # mean of v[i-k+1 .. i]
        return (csum[i + 1] - csum[i + 1 - k]) / k

    rows = range(21, n)
    feats = np.array(
        [[1.0, logv[i], math.log(mean_back(i, 5)), math.log(mean_back(i, 22))] for i in rows]
    )
    train_idx = [k for k, i in enumerate(rows) if i + HAR_HORIZON < n]
    y = np.array([math.log(mean_back(rows[k] + HAR_HORIZON, HAR_HORIZON)) for k in train_idx])
    x = feats[train_idx]
    beta, *_ = np.linalg.lstsq(x, y, rcond=None)
    smear = float(np.mean(np.exp(y - x @ beta)))
    return float(math.exp(feats[-1] @ beta) * smear)


def forecast_vol(
    per_session_variance: float, sessions: float, calendar_days: float
) -> Optional[float]:
    """The forecast as an annualised volatility on IV's calendar-day basis (0.12 = 12%)."""
    if sessions <= 0 or calendar_days <= 0:
        return None
    return math.sqrt(per_session_variance * sessions * 365.0 / calendar_days)


def classify(ratio: float) -> str:
    if ratio < CHEAP_BELOW:
        return CHEAP
    if ratio > RICH_ABOVE:
        return RICH
    return FAIR


def percentile(value: float, history: Sequence[float]) -> Optional[float]:
    """Share of ``history`` at or below ``value``, 0-100. None with under 20 values."""
    h = [x for x in history if x is not None and not math.isnan(x)]
    if len(h) < 20:
        return None
    return round(100.0 * sum(1 for x in h if x <= value) / len(h), 1)


@dataclass
class VolView:
    atm_iv: float  # percent
    forecast_vol: float  # percent, same basis
    ratio: float
    label: str
    reading: str
    sessions_to_expiry: float
    calendar_days: float
    tested: bool
    untested_reasons: list[str] = field(default_factory=list)
    iv_percentile_1y: Optional[float] = None

    def to_dict(self) -> dict:
        return asdict(self)


def build_vol_view(
    *,
    symbol: str,
    atm_iv_pct: float,
    per_session_variance: float,
    sessions: float,
    calendar_days: float,
    iv_history_pct: Sequence[float] = (),
) -> Optional[VolView]:
    """Cheap / fair / rich for one expiry. None when the forecast cannot be put on IV's clock."""
    fv = forecast_vol(per_session_variance, sessions, calendar_days)
    if fv is None or fv <= 0 or atm_iv_pct <= 0:
        return None
    ratio = (atm_iv_pct / 100.0) / fv
    label = classify(ratio)
    reasons = []
    if symbol.upper() not in TESTED_SYMBOLS:
        reasons.append("The cut-offs were measured on NIFTY weeklies only; a stock's are untested.")
    lo, hi = TESTED_DAYS
    if not lo <= calendar_days <= hi:
        reasons.append(
            f"Expiry is {calendar_days:.1f} calendar days away; the cut-offs were "
            f"measured {lo:.0f}-{hi:.0f} days before expiry."
        )
    return VolView(
        atm_iv=round(atm_iv_pct, 2),
        forecast_vol=round(fv * 100.0, 2),
        ratio=round(ratio, 3),
        label=label,
        reading=READING[label],
        sessions_to_expiry=round(sessions, 2),
        calendar_days=round(calendar_days, 2),
        tested=not reasons,
        untested_reasons=reasons,
        iv_percentile_1y=percentile(atm_iv_pct, iv_history_pct),
    )
