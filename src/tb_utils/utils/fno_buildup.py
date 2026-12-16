"""F&O build-up: the four price / open-interest states and the one rule that assigns them."""

from enum import StrEnum
from typing import Optional


class OIBuildupEnum(StrEnum):
    """Price and open interest moving together.

    A ``str`` enum: equal to the plain values already stored.
    """

    LONG_BUILDUP = "LONG_BUILDUP"  # price up, OI up: fresh longs
    SHORT_BUILDUP = "SHORT_BUILDUP"  # price down, OI up: fresh shorts
    SHORT_COVERING = "SHORT_COVERING"  # price up, OI down: shorts closing
    LONG_UNWINDING = "LONG_UNWINDING"  # price down, OI down: longs closing

    @property
    def label(self) -> str:
        """Display form, e.g. "Long Buildup"."""
        return self.value.replace("_", " ").title()

    @property
    def is_bullish(self) -> bool:
        return self in (OIBuildupEnum.LONG_BUILDUP, OIBuildupEnum.SHORT_COVERING)


def classify_oi_buildup(price_change: float, oi_change: float) -> Optional[OIBuildupEnum]:
    """The build-up state for a change in price and in OI; None when either did not move."""
    if price_change == 0 or oi_change == 0:
        return None
    if price_change > 0:
        return OIBuildupEnum.LONG_BUILDUP if oi_change > 0 else OIBuildupEnum.SHORT_COVERING
    return OIBuildupEnum.SHORT_BUILDUP if oi_change > 0 else OIBuildupEnum.LONG_UNWINDING


FNO_BUILDUP_QUERY = """
WITH LatestDates AS (
    SELECT
        MAX(timestamp) AS t_today,
        (SELECT MAX(timestamp) FROM futures_oi WHERE timestamp < (SELECT MAX(timestamp) FROM futures_oi)) AS t_yesterday
    FROM futures_oi
),
NearMonthExpiry AS (
    SELECT
        fo.symbol,
        MIN(fo.expiry_date) AS expiry_date
    FROM futures_oi fo
    CROSS JOIN LatestDates ld
    WHERE fo.timestamp = ld.t_today
    GROUP BY fo.symbol
),
TodayMetrics AS (
    SELECT
        fo.symbol,
        fo.timestamp,
        SUM(fo.open_interest) AS total_oi,
        MAX(CASE WHEN fo.expiry_date = nme.expiry_date THEN fo.close END) AS near_close
    FROM futures_oi fo
    JOIN NearMonthExpiry nme ON fo.symbol = nme.symbol
    CROSS JOIN LatestDates ld
    WHERE fo.timestamp = ld.t_today
    GROUP BY fo.symbol, fo.timestamp
),
YesterdayMetrics AS (
    SELECT
        fo.symbol,
        SUM(fo.open_interest) AS total_oi,
        MAX(CASE WHEN fo.expiry_date = nme.expiry_date THEN fo.close END) AS near_close
    FROM futures_oi fo
    JOIN NearMonthExpiry nme ON fo.symbol = nme.symbol
    CROSS JOIN LatestDates ld
    WHERE fo.timestamp = ld.t_yesterday
    GROUP BY fo.symbol
)
SELECT
    tm.timestamp,
    tm.symbol,
    tm.near_close AS close,
    ym.near_close AS prev_close,
    CASE
        WHEN ym.near_close > 0 THEN ((tm.near_close - ym.near_close) / ym.near_close) * 100
        ELSE 0
    END AS p_change,
    tm.total_oi AS open_interest,
    ym.total_oi AS prev_open_interest,
    CASE
        WHEN ym.total_oi > 0 THEN ((tm.total_oi - ym.total_oi) / ym.total_oi) * 100
        ELSE 0
    END AS oi_change
FROM TodayMetrics tm
LEFT JOIN YesterdayMetrics ym ON tm.symbol = ym.symbol
JOIN instrument i ON tm.symbol = i.symbol
WHERE i.is_fno = 1 AND i.is_index = 0 AND i.is_active
ORDER BY ABS(CASE WHEN ym.total_oi > 0 THEN ((tm.total_oi - ym.total_oi) / ym.total_oi) * 100 ELSE 0 END) DESC;
"""


def categorize_fno_buildup(rows) -> dict:
    """Group stock rows into buildup categories and sort them by significance."""
    groups: dict[OIBuildupEnum, list[dict]] = {state: [] for state in OIBuildupEnum}

    for row in rows:
        symbol = str(row.symbol)
        close = float(row.close) if row.close is not None else 0.0
        p_change = float(row.p_change) if row.p_change is not None else 0.0
        open_interest = int(row.open_interest) if row.open_interest is not None else 0
        oi_change = float(row.oi_change) if row.oi_change is not None else 0.0

        stock_data = {
            "symbol": symbol,
            "close": close,
            "p_change": p_change,
            "open_interest": open_interest,
            "oi_change": oi_change,
        }

        state = classify_oi_buildup(p_change, oi_change)
        if state is not None:
            stock_data["buildup_type"] = state.label
            groups[state].append(stock_data)

    # Sort candidates
    for (
        state,
        rows_,
    ) in groups.items():  # OI build-ups: biggest rise first; unwinding / covering: biggest fall
        rows_.sort(
            key=lambda x: x["oi_change"],
            reverse=state in (OIBuildupEnum.LONG_BUILDUP, OIBuildupEnum.SHORT_BUILDUP),
        )
    order = (
        OIBuildupEnum.LONG_BUILDUP,
        OIBuildupEnum.SHORT_BUILDUP,
        OIBuildupEnum.LONG_UNWINDING,
        OIBuildupEnum.SHORT_COVERING,
    )
    return {state.value.lower(): groups[state] for state in order}
