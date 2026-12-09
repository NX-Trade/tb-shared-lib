from tb_utils.global_markets import GLOBAL_MARKETS, get_global_market


def test_codes_and_tickers_are_unique_and_fit_the_column():
    codes = [m.code for m in GLOBAL_MARKETS]
    assert len(codes) == len(set(codes)) and all(len(c) <= 20 for c in codes)
    assert len({m.ticker for m in GLOBAL_MARKETS}) == len(codes)


def test_lookup_ignores_case_and_hides_the_vendor_ticker():
    nasdaq = get_global_market("nasdaq")
    assert nasdaq is not None and nasdaq.closes_after_india and "ticker" not in nasdaq.as_dict()
    assert get_global_market("NOPE") is None
