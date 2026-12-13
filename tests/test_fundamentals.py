"""Screener fundamentals: parsing, derived ratios, market metrics, scores and flags."""

import datetime as dt

from tb_utils import fundamentals as f

RAW = {
    "Current Price": "1,200.5",
    "Market Capitalization": "30000",
    "Price to Earning": "24",
    "Historical PE 5Years": "40",
    "Industry PE": "30",
    "OPM latest quarter": "22",
    "OPM preceding year quarter": "18",
    "YOY Quarterly profit growth": "35",
    "Profit growth": "12",
    "Debt": "300",
    "Debt 3Years back": "600",
    "Capital work in progress": "400",
    "Net block": "1000",
    "Debtor days": "70",
    "Debtor days 3years back": "50",
    "Free cash flow 3years": "1800",
    "Change in FII holding": "0.8",
    "Change in DII holding": "0.5",
    "Number of Shareholders": "130000",
    "Number of Shareholders 1year back": "100000",
    "Pledged percentage": "",
    "Last result date": "202609.00",
}


def test_cells_are_parsed_and_blanks_are_unknown():
    m = f.parse_row(RAW)
    assert m["price"] == 1200.5 and m["pe"] == 24 and m["pledged"] is None
    assert m["last_result"] == "2026-09" and m["roe"] is None
    assert f.number("1,57,317.59") == 157317.59 and f.number("-") is None


def test_derived_ratios():
    d = f.derive(f.parse_row(RAW), financial=False)
    assert d["pe_vs_history"] == 0.6 and d["pe_vs_industry"] == 0.8
    assert d["margin_expansion_pp"] == 4 and d["earnings_acceleration_pp"] == 23
    assert d["debt_ratio_3y"] == 0.5 and d["capex_pipeline"] == 0.4
    assert d["receivable_creep_days"] == 20
    assert d["fcf_yield_pct"] == 2.0  # 1,800 over 3 years = 600 a year on 30,000
    assert d["smart_money_pp"] == 1.3 and d["shareholder_growth_pct"] == 30.0


def test_financials_skip_industrial_ratios():
    d = f.derive(f.parse_row(RAW), financial=True)
    assert (
        d["fcf_yield_pct"] is None
        and d["debt_ratio_3y"] is None
        and d["margin_expansion_pp"] is None
    )
    assert d["pe_vs_history"] == 0.6
    assert f.is_financial("Banks") and not f.is_financial("Auto Components")


def bars(n, start=100.0, step=0.5, volume=1e6):
    day = dt.date(2025, 1, 1)
    return [
        (
            day + dt.timedelta(days=i),
            start + i * step + 1,
            start + i * step - 1,
            start + i * step,
            volume,
        )
        for i in range(n)
    ]


def test_market_metrics_from_our_own_data():
    b = bars(300)
    m = f.market_metrics(
        bars=b,
        nifty_closes=[100.0] * 300,
        delivery_pct=[40.0] * 40 + [55.0] * 20,
        deals=[("BUY", 1_000_000, 250.0), ("SELL", 200_000, 250.0)],
        filing_directions=["POSITIVE", "NEGATIVE", "POSITIVE", None],
        oi_by_day=[100.0, 100, 100, 100, 100, 120],
    )
    assert m["ret_1m"] == round((249.5 / 239.0 - 1) * 100, 2)
    assert m["rs_6m_pp"] == m["ret_6m"]  # NIFTY flat
    assert m["above_dma200"] is True and m["dma200_slope_1m_pct"] > 0
    assert m["pct_from_52w_high"] < 0
    assert m["traded_value_20d_cr"] > 0
    assert m["delivery_pct_20d"] == 55.0 and m["delivery_trend_pp"] == 10.0
    assert m["deals_90d_net_cr"] == 20.0 and m["deals_90d_count"] == 2
    assert (m["filings_30d_positive"], m["filings_30d_negative"]) == (2, 1)
    assert m["oi_buildup_5d"] == "LONG_BUILDUP" and m["oi_change_5d_pct"] == 20.0


def test_market_metrics_with_no_data_are_unknown():
    m = f.market_metrics(
        bars=[], nifty_closes=[], delivery_pct=[], deals=[], filing_directions=[], oi_by_day=[]
    )
    assert m["ret_1y"] is None and m["above_dma200"] is None and m["deals_90d_net_cr"] is None


def company(symbol, roe, group="Auto Components", **raw):
    return {"symbol": symbol, "industry_group": group, "raw": {"Return on equity": str(roe), **raw}}


def test_universe_ranks_best_first_and_scores_financials_apart():
    good = {
        k: "30"
        for k in (
            "Return on capital employed",
            "Median return on capital employed 5Years",
            "Return on invested capital",
            "OPM 5Year",
            "Sales growth 3Years",
            "Profit growth 3Years",
            "Sales growth 5Years",
            "Profit growth 5Years",
            "Sales growth",
            "Profit growth",
            "YOY Quarterly sales growth",
            "YOY Quarterly profit growth",
            "Operating profit growth",
            "EVEBITDA",
        )
    }
    weak = {k: "5" for k in good}
    companies = [
        company("GOOD", 30, **good, **{"Price to Earning": "20", "Historical PE 5Years": "30"}),
        company(
            "MID",
            15,
            **{k: "15" for k in good},
            **{"Price to Earning": "30", "Historical PE 5Years": "30"},
        ),
        company("WEAK", 5, **weak, **{"Price to Earning": "60", "Historical PE 5Years": "30"}),
        company("BANK1", 18, "Banks", **{"Return on assets": "1.8"}),
        company("BANK2", 10, "Banks", **{"Return on assets": "0.9"}),
    ]
    out = f.score_universe(companies)
    by = {r["symbol"]: r for r in out}
    assert by["GOOD"]["scores"]["quality"] > by["WEAK"]["scores"]["quality"]
    assert (
        by["GOOD"]["scores"]["composite"]
        > by["MID"]["scores"]["composite"]
        > by["WEAK"]["scores"]["composite"]
    )
    assert out[0]["symbol"] == "GOOD"
    assert (
        by["BANK1"]["financial"] and by["BANK1"]["scores"]["quality"] == 100.0
    )  # ranked among banks only
    assert (
        by["GOOD"]["industry_rank"] == 100.0 and by["BANK1"]["industry_rank"] is None
    )  # 2 banks: too few


def test_flags_name_facts():
    row = f.derive(f.parse_row(RAW), financial=False) | f.parse_row(RAW)
    assert set(f.flags(row, f.RED_FLAGS)) == {"RECEIVABLES_CREEP"}
    assert {
        "MARGINS_AND_PROFIT_UP",
        "ACCELERATING",
        "CAPACITY_COMING",
        "DELEVERAGING",
        "INSTITUTIONS_BUYING",
        "CHEAP_VS_HISTORY",
    } <= set(f.flags(row, f.GREEN_FLAGS))
    assert all(code in f.FLAG_WORDS for code, _, _ in f.RED_FLAGS + f.GREEN_FLAGS)


def test_atr_with_a_short_history_pairs_each_bar_with_the_one_before():
    m = f.market_metrics(
        bars=bars(5), nifty_closes=[], delivery_pct=[], deals=[], filing_directions=[], oi_by_day=[]
    )
    assert m["atr_pct"] == round(2.0 / 102.0 * 100, 2)  # every bar: high - low = 2, last close 102


def test_lenders_are_not_flagged_for_interest_cover_or_cash_conversion():
    row = {"interest_coverage": 1.2, "cfo_ebitda": 30.0}
    assert {"THIN_COVER", "WEAK_CASH"} <= set(f.flags(row, f.RED_FLAGS))
    assert not {"THIN_COVER", "WEAK_CASH"} & set(f.flags(row | {"financial": True}, f.RED_FLAGS))


def test_a_quarter_less_bad_than_the_year_is_not_acceleration():
    assert "ACCELERATING" not in f.flags(
        {"earnings_acceleration_pp": 30, "q_profit_yoy": -10}, f.GREEN_FLAGS
    )
    assert "ACCELERATING" in f.flags(
        {"earnings_acceleration_pp": 30, "q_profit_yoy": 40}, f.GREEN_FLAGS
    )


def test_clean_daily_bars_adjusts_a_split_and_drops_a_spike():
    raw = [
        ("d1", 2100, 2140, 2090, 2130, 100),
        ("d2", 2130, 2140, 2120, 2132, 100),
        ("d3", 426, 430, 418, 421, 500),  # 1:5 split
        ("d4", 421, 430, 418, 425, 500),
        ("d5", 280, 290, 278, 283, 500),  # bad row from another source
        ("d6", 425, 432, 420, 430, 500),
    ]
    out = f.clean_daily_bars(raw)
    assert [b[0] for b in out] == ["d1", "d2", "d3", "d4", "d6"]
    assert out[0][3] == 2130 / 5 and out[0][4] == 500
    assert out[2][3] == 421


def test_clean_daily_bars_keeps_a_real_fall():
    raw = [("d1", 100, 101, 99, 100, 1), ("d2", 90, 91, 80, 80, 1), ("d3", 80, 82, 79, 81, 1)]
    assert [b[3] for b in f.clean_daily_bars(raw)] == [100, 80, 81]


def test_industry_comparison_ranks_against_peers_with_direction():
    peers = {
        "A": {"roe": 30.0, "debt_to_equity": 0.1, "roa": 3.0},
        "B": {"roe": 10.0, "debt_to_equity": 1.0},
        "C": {"roe": 12.0, "debt_to_equity": 0.8},
        "D": {"roe": 14.0, "debt_to_equity": 2.0},
    }
    out = f.industry_comparison("A", peers, financial=False)
    roe = next(m for m in out["measures"] if m["key"] == "roe")
    assert roe["percentile"] == 100 and roe["median"] == 13.0 and roe["peers"] == 4
    debt = next(m for m in out["measures"] if m["key"] == "debt_to_equity")
    assert debt["percentile"] == 100 and debt["higher_is_better"] is False
    assert {m["key"] for m in out["strengths"]} >= {"roe", "debt_to_equity"}
    assert not any(m["key"] == "roa" for m in out["measures"])  # too few peers with it
    assert out["weaknesses"] == []


def test_cash_conversion_is_a_percentage():
    assert "WEAK_CASH" not in f.flags({"cfo_ebitda": 91.8}, f.RED_FLAGS)  # TCS
    assert "WEAK_CASH" in f.flags({"cfo_ebitda": 40.0}, f.RED_FLAGS)
