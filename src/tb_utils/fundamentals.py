"""Fundamentals of the Screener.in universe screen: fields, derived ratios, scores, flags (pure).

The collector stores each company's Screener export row in ``fundamental_universe.raw_metrics``
(55 chosen columns, owner, 13 Dec 2026). This module turns a row into numbers, adds the ratios
Screener does not give, and ranks the whole universe. No database, Redis or HTTP here: tb-backend
serves it (cached), and a strategy or backtest can call the same functions.

Scores are percentile ranks (0-100) inside the universe, so an outlier cannot dominate and every
pillar reads the same way: 80 means better than 80% of the 590-odd companies. A pillar needs at
least half of its measures, else it is ``None`` (unknown, never zero). The pillar weights of the
composite are a judgement, not a backtest result: treat the composite as a sort order for research,
not a signal.

Financials (banks, NBFCs, insurers, capital-market firms) have no meaningful operating margin,
ROCE, debt-to-equity or free cash flow: their quality is ROE / ROA and their value P/B.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any, Optional

# Screener export header -> our key. Every number is as Screener gives it: rupees crore for amounts,
# percent for growth / margins / holdings, days for days.
SCREENER_FIELDS: dict[str, str] = {
    "Current Price": "price",
    "Market Capitalization": "mcap_cr",
    # valuation
    "Price to Earning": "pe",
    "Historical PE 5Years": "pe_5y",
    "Industry PE": "industry_pe",
    "Price to book value": "pb",
    "Historical PBV 5Years": "pb_5y",
    "EVEBITDA": "ev_ebitda",
    "Price to Free Cash Flow": "p_fcf",
    # quality
    "Return on capital employed": "roce",
    "Median return on capital employed 5Years": "roce_5y_median",
    "Return on equity": "roe",
    "Return on assets": "roa",
    "Return on invested capital": "roic",
    "OPM": "opm",
    "OPM 5Year": "opm_5y",
    "Piotroski score": "piotroski",
    # growth
    "Sales growth 3Years": "sales_growth_3y",
    "Sales growth 5Years": "sales_growth_5y",
    "Profit growth 3Years": "profit_growth_3y",
    "Profit growth 5Years": "profit_growth_5y",
    "Sales growth": "sales_growth_ttm",
    "Profit growth": "profit_growth_ttm",
    # latest quarter
    "YOY Quarterly sales growth": "q_sales_yoy",
    "YOY Quarterly profit growth": "q_profit_yoy",
    "QoQ Sales": "q_sales_qoq",
    "QoQ Profits": "q_profit_qoq",
    "OPM latest quarter": "q_opm",
    "OPM preceding year quarter": "q_opm_year_ago",
    "Operating profit growth": "op_profit_growth",
    "Last result date": "last_result",
    # balance sheet
    "Debt to equity": "debt_to_equity",
    "Debt": "debt_cr",
    "Debt 3Years back": "debt_3y_cr",
    "Interest Coverage Ratio": "interest_coverage",
    "Current ratio": "current_ratio",
    # cash flow
    "CFO PAT": "cfo_pat",
    "Free cash flow last year": "fcf_cr",
    "Free cash flow 3years": "fcf_3y_total_cr",
    "CFO to EBITDA last year": "cfo_ebitda",
    "Cash Conversion Cycle": "cash_conversion_days",
    # capacity and working capital
    "Capital work in progress": "cwip_cr",
    "Net block": "net_block_cr",
    "Net block 3Years back": "net_block_3y_cr",
    "Debtor days": "debtor_days",
    "Debtor days 3years back": "debtor_days_3y",
    # ownership
    "Promoter holding": "promoter",
    "Change in promoter holding": "promoter_change",
    "Pledged percentage": "pledged",
    "FII holding": "fii",
    "Change in FII holding": "fii_change",
    "DII holding": "dii",
    "Change in DII holding": "dii_change",
    "Number of Shareholders": "shareholders",
    "Number of Shareholders 1year back": "shareholders_1y",
}

FINANCIAL_GROUPS = frozenset({"Banks", "Finance", "Insurance", "Capital Markets"})

# Composite weights (judgement, not fitted): quality first, then the leading pillars.
WEIGHTS: dict[str, float] = {
    "quality": 0.30,
    "growth": 0.20,
    "value": 0.20,
    "momentum": 0.20,
    "ownership": 0.10,
}


def number(value: Any) -> Optional[float]:
    """A Screener cell as a float: commas and % stripped; blank, '-' and NaN are None."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return None if isinstance(value, float) and math.isnan(value) else float(value)
    text = str(value).strip().replace(",", "").replace("%", "")
    if not text or text in {"-", "--"} or text.lower() in {"none", "nan"}:
        return None
    try:
        out = float(text)
    except ValueError:
        return None
    return None if math.isnan(out) else out


def result_month(value: Any) -> Optional[str]:
    """Screener's last-result date (202609.00) as 'YYYY-MM', or None."""
    n = number(value)
    if n is None:
        return None
    ym = int(n)
    year, month = divmod(ym, 100)
    return f"{year:04d}-{month:02d}" if 1990 <= year <= 2100 and 1 <= month <= 12 else None


def parse_row(raw: dict[str, Any]) -> dict[str, Optional[float]]:
    """Our keys from one Screener export row (``raw_metrics``)."""
    out: dict[str, Any] = {key: number(raw.get(header)) for header, key in SCREENER_FIELDS.items()}
    out["last_result"] = result_month(raw.get("Last result date"))
    return out


def is_financial(industry_group: Optional[str]) -> bool:
    return (industry_group or "").strip() in FINANCIAL_GROUPS


def _ratio(a: Optional[float], b: Optional[float]) -> Optional[float]:
    """a / b when both are positive (a ratio of negatives says nothing), rounded."""
    if a is None or b is None or a <= 0 or b <= 0:
        return None
    return round(a / b, 3)


def _diff(a: Optional[float], b: Optional[float]) -> Optional[float]:
    return None if a is None or b is None else round(a - b, 2)


def derive(m: dict[str, Any], financial: bool) -> dict[str, Optional[float]]:
    """The ratios Screener does not give, from one parsed row."""
    shareholders_growth = _ratio(m.get("shareholders"), m.get("shareholders_1y"))
    net_block_growth = _ratio(m.get("net_block_cr"), m.get("net_block_3y_cr"))
    fcf_3y = m.get("fcf_3y_total_cr")
    mcap = m.get("mcap_cr")
    fii, dii = m.get("fii_change"), m.get("dii_change")
    return {
        # valuation against the company's own 5-year history and its industry (below 1 = cheaper)
        "pe_vs_history": _ratio(m.get("pe"), m.get("pe_5y")),
        "pb_vs_history": _ratio(m.get("pb"), m.get("pb_5y")),
        "pe_vs_industry": _ratio(m.get("pe"), m.get("industry_pe")),
        # cash return at today's price: average yearly FCF of 3 years over market cap, %
        "fcf_yield_pct": (
            None
            if financial or fcf_3y is None or not mcap or mcap <= 0
            else round(fcf_3y / 3 / mcap * 100, 2)
        ),
        # leading: operating margin this quarter against the same quarter a year ago, points
        "margin_expansion_pp": None
        if financial
        else _diff(m.get("q_opm"), m.get("q_opm_year_ago")),
        # leading: last quarter's YoY profit growth against the trailing year's
        "earnings_acceleration_pp": _diff(m.get("q_profit_yoy"), m.get("profit_growth_ttm")),
        # debt now against 3 years ago (below 0.7 = deleveraging)
        "debt_ratio_3y": None if financial else _ratio(m.get("debt_cr"), m.get("debt_3y_cr")),
        # capital work in progress against the plant in use: capacity still to come
        "capex_pipeline": None if financial else _ratio(m.get("cwip_cr"), m.get("net_block_cr")),
        "net_block_growth_3y_pct": None
        if net_block_growth is None
        else round((net_block_growth - 1) * 100, 1),
        # receivable days now minus 3 years ago (rising = selling on credit)
        "receivable_creep_days": None
        if financial
        else _diff(m.get("debtor_days"), m.get("debtor_days_3y")),
        # institutions' change in holding over the last quarter, points
        "smart_money_pp": None
        if fii is None and dii is None
        else round((fii or 0) + (dii or 0), 2),
        "shareholder_growth_pct": None
        if shareholders_growth is None
        else round((shareholders_growth - 1) * 100, 1),
    }


# ── Our own market data (pure; the collector gathers the inputs) ─────────────────────────────

SESSIONS = {"1M": 21, "3M": 63, "6M": 126, "1Y": 252}


def _ret(closes: list[float], n: int) -> Optional[float]:
    if len(closes) <= n or closes[-1 - n] <= 0:
        return None
    return round((closes[-1] / closes[-1 - n] - 1) * 100, 2)


def _mean(values: list[float]) -> Optional[float]:
    return sum(values) / len(values) if values else None


# Overnight price ratios that are a split or a bonus (old price / new price): 1:2 bonus 1.5,
# 1:1 bonus or 1:2 split 2, 1:5 bonus 6, 1:10 split 10, ... 1:3 and 1:4 bonuses (1.33, 1.25)
# are left out: a 20-25% fall on results looks the same.
SPLIT_FACTORS: tuple[float, ...] = (1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 10.0)
SPLIT_TOLERANCE = 0.05
# A close this far from both its neighbours, in the same direction, is a bad row (the 1 Feb 2026
# budget session was loaded from an adjusted source between raw bhavcopy days), not a move.
SPIKE_RATIO = 1.3


def clean_daily_bars(  # pylint: disable=too-many-locals
    bars: list[tuple[Any, float, float, float, float, float]],
) -> list[tuple[Any, float, float, float, float]]:
    """Raw bhavcopy candles made comparable across corporate actions; pure.

    ``bars``: (date, open, high, low, close, volume), oldest first, unadjusted. Returns (date,
    high, low, close, volume) with one-day spikes dropped and every earlier bar divided by the
    factor of each split or bonus found from prices: an overnight ratio (previous close / open,
    or previous close / close) within 5% of a factor in ``SPLIT_FACTORS`` with the other within
    15%. Volume is multiplied by the same factor.
    """
    rows = [b for b in bars if b[4] and b[4] > 0]
    kept = []
    for i, row in enumerate(rows):
        if 0 < i < len(rows) - 1:
            before, after = rows[i - 1][4] / row[4], rows[i + 1][4] / row[4]
            if min(before, after) > SPIKE_RATIO or max(before, after) < 1 / SPIKE_RATIO:
                continue
        kept.append(row)
    factors = [1.0] * len(kept)
    for i in range(1, len(kept)):
        prev_close, day_open, close = kept[i - 1][4], kept[i][1] or kept[i][4], kept[i][4]
        r_open, r_close = prev_close / day_open, prev_close / close
        for k in SPLIT_FACTORS:
            d_open, d_close = abs(r_open / k - 1), abs(r_close / k - 1)
            if min(d_open, d_close) < SPLIT_TOLERANCE and max(d_open, d_close) < 0.15:
                factors[i] = k
                break
    out: list[tuple[Any, float, float, float, float]] = []
    adj = 1.0
    # newest first: each split divides everything before it
    for i in range(len(kept) - 1, -1, -1):
        day, _, high, low, close, volume = kept[i]
        out.append((day, high / adj, low / adj, close / adj, volume * adj))
        adj *= factors[i]
    return out[::-1]


def market_metrics(  # pylint: disable=too-many-arguments,too-many-locals
    *,
    bars: list[tuple[Any, float, float, float, float]],
    nifty_closes: list[float],
    delivery_pct: list[float],
    deals: list[tuple[str, float, float]],
    filing_directions: list[Optional[str]],
    oi_by_day: list[float],
) -> dict[str, Any]:
    """Trend, strength, liquidity and positioning from our own tables, for one stock.

    ``bars``: daily (date, high, low, close, volume), oldest first, about a year and a bit.
    ``nifty_closes``: NIFTY 50 daily closes over the same sessions. ``delivery_pct``: daily
    delivery %, oldest first. ``deals``: bulk and block deals of the last 90 days as
    (BUY/SELL, quantity, price). ``filing_directions``: direction of each filing Gemini read in
    the last 30 days. ``oi_by_day``:
    total futures OI per day (all expiries), oldest first; empty for a stock outside F&O.
    """
    closes = [b[3] for b in bars if b[3]]
    out: dict[str, Any] = {f"ret_{k.lower()}": _ret(closes, n) for k, n in SESSIONS.items()}
    nifty_6m = _ret(nifty_closes, SESSIONS["6M"])
    nifty_3m = _ret(nifty_closes, SESSIONS["3M"])
    out["rs_6m_pp"] = (
        None if out["ret_6m"] is None or nifty_6m is None else round(out["ret_6m"] - nifty_6m, 2)
    )
    out["rs_3m_pp"] = (
        None if out["ret_3m"] is None or nifty_3m is None else round(out["ret_3m"] - nifty_3m, 2)
    )

    year = bars[-252:]
    if year and closes:
        high = max(b[1] for b in year)
        low = min(b[2] for b in year)
        out["pct_from_52w_high"] = round((closes[-1] / high - 1) * 100, 2) if high > 0 else None
        out["pct_from_52w_low"] = round((closes[-1] / low - 1) * 100, 2) if low > 0 else None
    else:
        out["pct_from_52w_high"] = out["pct_from_52w_low"] = None

    dma50 = _mean(closes[-50:]) if len(closes) >= 50 else None
    dma200 = _mean(closes[-200:]) if len(closes) >= 200 else None
    dma200_month_ago = _mean(closes[-221:-21]) if len(closes) >= 221 else None
    out["above_dma50"] = None if dma50 is None else closes[-1] > dma50
    out["above_dma200"] = None if dma200 is None else closes[-1] > dma200
    out["pct_vs_dma200"] = None if not dma200 else round((closes[-1] / dma200 - 1) * 100, 2)
    out["dma200_slope_1m_pct"] = (
        None
        if not dma200 or not dma200_month_ago
        else round((dma200 / dma200_month_ago - 1) * 100, 2)
    )

    ranges = []
    for prev, cur in list(zip(bars[:-1], bars[1:], strict=True))[-14:]:
        ranges.append(max(cur[1] - cur[2], abs(cur[1] - prev[3]), abs(cur[2] - prev[3])))
    out["atr_pct"] = round(_mean(ranges) / closes[-1] * 100, 2) if ranges and closes else None
    traded = [b[3] * b[4] for b in bars[-20:] if b[4]]
    out["traded_value_20d_cr"] = round(_mean(traded) / 1e7, 2) if traded else None

    d20, d60 = _mean(delivery_pct[-20:]), _mean(delivery_pct[-60:])
    out["delivery_pct_20d"] = None if d20 is None else round(d20, 1)
    out["delivery_pct_60d"] = None if d60 is None else round(d60, 1)
    out["delivery_trend_pp"] = None if d20 is None or d60 is None else round(d20 - d60, 1)

    buys = sum(q * p for side, q, p in deals if side.upper().startswith("B"))
    sells = sum(q * p for side, q, p in deals if side.upper().startswith("S"))
    out["deals_90d_count"] = len(deals)
    out["deals_90d_net_cr"] = round((buys - sells) / 1e7, 2) if deals else None

    out["filings_30d_positive"] = sum(1 for d in filing_directions if d == "POSITIVE")
    out["filings_30d_negative"] = sum(1 for d in filing_directions if d == "NEGATIVE")

    if len(oi_by_day) >= 6 and oi_by_day[-6] > 0 and len(closes) >= 6:
        oi_change = (oi_by_day[-1] / oi_by_day[-6] - 1) * 100
        price_change = (closes[-1] / closes[-6] - 1) * 100
        out["oi_change_5d_pct"] = round(oi_change, 1)
        out["oi_buildup_5d"] = (
            ("LONG_BUILDUP" if price_change > 0 else "SHORT_BUILDUP")
            if oi_change > 0
            else ("SHORT_COVERING" if price_change > 0 else "LONG_UNWINDING")
        )
    else:
        out["oi_change_5d_pct"] = out["oi_buildup_5d"] = None
    return out


@dataclass(frozen=True)
class Measure:
    """One input to a pillar: where it comes from and whether higher is better."""

    key: str
    higher_is_better: bool = True
    cap: Optional[float] = (
        None  # values above this rank alike (interest coverage of 200 is no better than 20)
    )


# Pillars for non-financials and financials; keys are parsed or derived fields.
PILLARS: dict[str, tuple[Measure, ...]] = {
    "quality": (
        Measure("roce_5y_median"),
        Measure("roic"),
        Measure("roe"),
        Measure("opm_5y"),
        Measure("cfo_ebitda"),
        Measure("piotroski"),
        Measure("interest_coverage", cap=20.0),
        Measure("debt_to_equity", higher_is_better=False),
    ),
    "growth": (
        Measure("sales_growth_3y"),
        Measure("profit_growth_3y"),
        Measure("sales_growth_5y"),
        Measure("profit_growth_5y"),
        Measure("sales_growth_ttm"),
        Measure("profit_growth_ttm"),
    ),
    "value": (
        Measure("pe_vs_history", higher_is_better=False),
        Measure("pb_vs_history", higher_is_better=False),
        Measure("pe_vs_industry", higher_is_better=False),
        Measure("ev_ebitda", higher_is_better=False),
        Measure("fcf_yield_pct"),
    ),
    "momentum": (
        Measure("q_sales_yoy"),
        Measure("q_profit_yoy"),
        Measure("margin_expansion_pp"),
        Measure("earnings_acceleration_pp"),
        Measure("op_profit_growth"),
    ),
    "ownership": (
        Measure("smart_money_pp"),
        Measure("promoter_change"),
        Measure("pledged", higher_is_better=False),
        Measure("shareholder_growth_pct", higher_is_better=False),  # retail crowding in
    ),
}
# Price trend from our own data: kept out of the composite (fundamentals) and shown beside it, so
# "a good business" and "the market is starting to agree" stay two separate questions.
TREND: tuple[Measure, ...] = (
    Measure("rs_6m_pp"),
    Measure("rs_3m_pp"),
    Measure("pct_from_52w_high"),
    Measure("pct_vs_dma200", cap=30.0),
    Measure("dma200_slope_1m_pct"),
    Measure("delivery_trend_pp"),
)
FINANCIAL_PILLARS: dict[str, tuple[Measure, ...]] = {
    **PILLARS,
    "quality": (Measure("roe"), Measure("roa"), Measure("piotroski")),
    "value": (
        Measure("pb_vs_history", higher_is_better=False),
        Measure("pe_vs_history", higher_is_better=False),
        Measure("pe_vs_industry", higher_is_better=False),
    ),
}


def _percentiles(values: dict[str, Optional[float]], measure: Measure) -> dict[str, float]:
    """Percentile rank (0-100, ties averaged) of each symbol's value; missing values left out."""
    known: list[tuple[float, str]] = []
    for symbol, value in values.items():
        if value is None:
            continue
        v = min(value, measure.cap) if measure.cap is not None else value
        known.append((v if measure.higher_is_better else -v, symbol))
    if len(known) < 2:
        return {}
    known.sort()
    ranks: dict[str, float] = {}
    i = 0
    while i < len(known):
        j = i
        while j + 1 < len(known) and known[j + 1][0] == known[i][0]:
            j += 1
        pct = ((i + j) / 2) / (len(known) - 1) * 100
        for k in range(i, j + 1):
            ranks[known[k][1]] = round(pct, 1)
        i = j + 1
    return ranks


def _pillar_scores(
    rows: dict[str, dict[str, Any]], pillars: dict[str, tuple[Measure, ...]]
) -> dict[str, dict[str, Optional[float]]]:
    out: dict[str, dict[str, Optional[float]]] = {s: {} for s in rows}
    for pillar, measures in pillars.items():
        ranked = [_percentiles({s: r.get(m.key) for s, r in rows.items()}, m) for m in measures]
        for symbol in rows:
            got = [r[symbol] for r in ranked if symbol in r]
            out[symbol][pillar] = (
                round(sum(got) / len(got), 1) if len(got) * 2 >= len(measures) else None
            )
    return out


def composite(scores: dict[str, Optional[float]]) -> Optional[float]:
    """Weighted mean of the pillars present (weights renormalised); None with fewer than three."""
    present = {p: s for p, s in scores.items() if s is not None and p in WEIGHTS}
    if len(present) < 3:
        return None
    total = sum(WEIGHTS[p] for p in present)
    return round(sum(WEIGHTS[p] * s for p, s in present.items()) / total, 1)


# (flag, test, words). A flag is a fact to look at, not a verdict.
Rule = tuple[str, Callable[[dict[str, Any]], bool], str]
RED_FLAGS: tuple[Rule, ...] = (
    (
        "PLEDGE",
        lambda r: (r.get("pledged") or 0) > 10,
        "Promoters have pledged over 10% of their shares",
    ),
    (
        "PROMOTER_SELLING",
        lambda r: (r.get("promoter_change") or 0) < -1,
        "Promoter holding fell over 1 point last quarter",
    ),
    (
        "RECEIVABLES_CREEP",
        lambda r: (r.get("receivable_creep_days") or 0) > 15,
        "Debtor days up over 15 in 3 years",
    ),
    (
        "WEAK_CASH",
        lambda r: (
            # Screener's "CFO to EBITDA" is a percentage (TCS 91.8), not a ratio
            not r.get("financial") and r.get("cfo_ebitda") is not None and r["cfo_ebitda"] < 50
        ),
        "Under half of EBITDA came in as cash",
    ),
    (
        "THIN_COVER",  # a lender's interest is its cost of goods: not a test for financials
        lambda r: (
            not r.get("financial")
            and r.get("interest_coverage") is not None
            and r["interest_coverage"] < 2
        ),
        "Interest coverage below 2",
    ),
    (
        "DEBT_RISING",
        lambda r: (r.get("debt_ratio_3y") or 0) > 1.5 and (r.get("debt_to_equity") or 0) > 1,
        "Debt up over 50% in 3 years, debt-to-equity above 1",
    ),
    (
        "RETAIL_CROWDING",
        lambda r: (
            (r.get("shareholder_growth_pct") or 0) > 20 and (r.get("smart_money_pp") or 0) < 0
        ),
        "Shareholders up over 20% in a year while institutions sold",
    ),
    (
        "DOWNTREND",
        lambda r: r.get("above_dma200") is False and (r.get("dma200_slope_1m_pct") or 0) < 0,
        "Below a falling 200-day average",
    ),
    (
        "BLOCK_SELLING",
        lambda r: (r.get("deals_90d_net_cr") or 0) < 0,
        "Bulk/block deals net selling in 90 days",
    ),
)
GREEN_FLAGS: tuple[Rule, ...] = (
    (
        "MARGINS_AND_PROFIT_UP",
        lambda r: (r.get("margin_expansion_pp") or 0) > 2 and (r.get("q_profit_yoy") or 0) > 20,
        "Quarter margin up over 2 points and profit up over 20% YoY",
    ),
    (
        "ACCELERATING",  # a quarter merely less bad than the year is not acceleration
        lambda r: (
            (r.get("earnings_acceleration_pp") or 0) > 15 and (r.get("q_profit_yoy") or 0) > 15
        ),
        "Quarter profit up over 15% YoY and growing faster than the trailing year",
    ),
    (
        "CAPACITY_COMING",
        lambda r: (r.get("capex_pipeline") or 0) > 0.3,
        "Capital work in progress over 30% of the plant in use",
    ),
    (
        "DELEVERAGING",
        lambda r: r.get("debt_ratio_3y") is not None and r["debt_ratio_3y"] < 0.7,
        "Debt down over 30% in 3 years",
    ),
    (
        "INSTITUTIONS_BUYING",
        lambda r: (r.get("smart_money_pp") or 0) > 1,
        "FII + DII holding up over 1 point last quarter",
    ),
    (
        "CHEAP_VS_HISTORY",
        lambda r: r.get("pe_vs_history") is not None and r["pe_vs_history"] < 0.8,
        "P/E over 20% below its 5-year level",
    ),
    (
        "ACCUMULATION",
        lambda r: (r.get("delivery_trend_pp") or 0) > 5 and r.get("above_dma200") is True,
        "Delivery % rising (20 vs 60 sessions) above the 200-day average",
    ),
    (
        "BLOCK_BUYING",
        lambda r: (r.get("deals_90d_net_cr") or 0) > 0,
        "Bulk/block deals net buying in 90 days",
    ),
)
FLAG_WORDS: dict[str, str] = {code: words for code, _, words in RED_FLAGS + GREEN_FLAGS}


def flags(row: dict[str, Any], rules: Iterable[Rule]) -> list[str]:
    return [code for code, test, _ in rules if test(row)]


# Facts the collector adds beside ``market_metrics``: the next results date and index membership.
MARKET_FACTS = frozenset({"next_results", "is_fno", "indices"})
MARKET_KEYS = MARKET_FACTS | frozenset(
    market_metrics(
        bars=[], nifty_closes=[], delivery_pct=[], deals=[], filing_directions=[], oi_by_day=[]
    )
)


def score_universe(companies: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Score every company of the screen.

    Each input dict needs ``symbol``, ``industry_group`` and ``raw`` (the Screener row), optionally
    ``market`` (``market_metrics``); other keys are carried through. Returns one dict per company:
    ``metrics`` (parsed + derived), ``market``, ``scores``
    (pillars and composite, percentiles in the universe), ``industry_rank`` (composite percentile
    among its industry group, with at least 3 peers), ``red_flags`` and ``green_flags``. Sorted by
    composite, best first; unknown composites last.
    """
    rows: dict[str, dict[str, Any]] = {}
    base: dict[str, dict[str, Any]] = {}
    for company in companies:
        symbol = company["symbol"]
        financial = is_financial(company.get("industry_group"))
        parsed = parse_row(company.get("raw") or {})
        rows[symbol] = {**parsed, **derive(parsed, financial), **(company.get("market") or {})}
        base[symbol] = {k: v for k, v in company.items() if k not in ("raw", "market")} | {
            "financial": financial
        }

    financial_syms = {s for s, b in base.items() if b["financial"]}
    scores = _pillar_scores({s: r for s, r in rows.items() if s not in financial_syms}, PILLARS)
    scores |= _pillar_scores(
        {s: r for s, r in rows.items() if s in financial_syms}, FINANCIAL_PILLARS
    )
    for s in scores:
        scores[s]["composite"] = composite(scores[s])
    trend = _pillar_scores(rows, {"trend": TREND})
    for s in scores:
        scores[s]["trend"] = trend[s]["trend"]

    by_group: dict[str, dict[str, Optional[float]]] = {}
    for s, b in base.items():
        by_group.setdefault(b.get("industry_group") or "", {})[s] = scores[s]["composite"]
    industry_rank: dict[str, float] = {}
    for members in by_group.values():
        if sum(v is not None for v in members.values()) >= 3:
            industry_rank |= _percentiles(members, Measure("composite"))

    out = [
        {
            **base[s],
            "metrics": {k: v for k, v in row.items() if k not in MARKET_KEYS},
            "market": {k: v for k, v in row.items() if k in MARKET_KEYS},
            "scores": scores[s],
            "industry_rank": industry_rank.get(s),
            "red_flags": flags(row | {"financial": base[s]["financial"]}, RED_FLAGS),
            "green_flags": flags(row | {"financial": base[s]["financial"]}, GREEN_FLAGS),
        }
        for s, row in rows.items()
    ]
    out.sort(key=lambda r: (r["scores"]["composite"] is None, -(r["scores"]["composite"] or 0)))
    return out


# A comparison needs this many companies with the figure; fewer and its percentile means little.
MIN_PEERS = 4


def industry_comparison(
    symbol: str, peers: dict[str, dict[str, Any]], financial: bool
) -> dict[str, Any]:
    """One company against its industry, measure by measure; pure.

    ``peers``: every company of the industry (``symbol`` included), each its ``metrics`` and
    ``market`` merged. Uses the same measures as the scores (the financial set for lenders and
    insurers, plus the price trend). Returns ``measures`` (key, pillar, value, industry median,
    percentile with better = higher, number of peers with the figure, higher_is_better),
    ``strengths`` (percentile 75 or more) and ``weaknesses`` (25 or less), at most four each,
    most extreme first.
    """
    pillars = {**(FINANCIAL_PILLARS if financial else PILLARS), "trend": TREND}
    measures: list[dict[str, Any]] = []
    for pillar, items in pillars.items():
        for m in items:
            values = {s: r.get(m.key) for s, r in peers.items()}
            known = sorted(v for v in values.values() if v is not None)
            if values.get(symbol) is None or len(known) < MIN_PEERS:
                continue
            mid = len(known) // 2
            median = known[mid] if len(known) % 2 else (known[mid - 1] + known[mid]) / 2
            measures.append(
                {
                    "key": m.key,
                    "pillar": pillar,
                    "value": values[symbol],
                    "median": round(median, 2),
                    "percentile": _percentiles(values, m).get(symbol),
                    "peers": len(known),
                    "higher_is_better": m.higher_is_better,
                }
            )
    ranked = [x for x in measures if x["percentile"] is not None]
    return {
        "measures": measures,
        "strengths": sorted(
            (x for x in ranked if x["percentile"] >= 75), key=lambda x: -x["percentile"]
        )[:4],
        "weaknesses": sorted(
            (x for x in ranked if x["percentile"] <= 25), key=lambda x: x["percentile"]
        )[:4],
    }
