import datetime as dt

from tb_utils.lot_sizes import column_month, lot_for_expiry, month_lots_from_row, parse_month_lots
from tb_utils.options.ideas import ChainData

# VOLTAS in NSE's fo_mktlots.csv on 8 Dec 2026.
ROW = {
    "UNDERLYING": "VOLTAS LTD",
    "SYMBOL": "VOLTAS",
    "DEC-26": " 375",
    "JAN-27": "475",
    "FEB-27": "475",
    "MAR-27": " ",
}


def test_columns_become_months():
    assert column_month("DEC-26") == "2026-12" and column_month("JAN-27") == "2027-01"
    assert column_month("SYMBOL") is None


def test_row_gives_each_listed_month_its_lot():
    assert month_lots_from_row(ROW) == {"2026-12": 375, "2027-01": 475, "2027-02": 475}


def test_an_expiry_takes_its_month_lot_or_the_default():
    lots = month_lots_from_row(ROW)
    assert lot_for_expiry(lots, dt.date(2026, 12, 29)) == 375
    assert lot_for_expiry(lots, dt.date(2027, 1, 26)) == 475
    assert lot_for_expiry(lots, dt.date(2027, 6, 29), default=475) == 475
    assert parse_month_lots("not json") == {} and parse_month_lots(None) == {}


def test_a_chain_prices_each_expiry_with_its_own_lot():
    chain = ChainData(
        "VOLTAS", dt.datetime(2026, 12, 9), 1251.0, 475, False, (), month_lots={"2026-12": 375}
    )
    assert chain.for_expiry(dt.date(2026, 12, 29)).lot_size == 375
    assert chain.for_expiry(dt.date(2027, 1, 26)) is chain  # no month figure: the default stands
