"""tb_utils.costs against the owner's contract notes (18 Dec 2026).

Each total must land within about ₹1 of the note (brokers round STT and stamp duty to the rupee;
the model does not)."""

import pytest

from tb_utils.costs import (
    EQUITY_DELIVERY,
    EQUITY_INTRADAY,
    OPTIONS,
    UPSTOX_BASIC_NOTES,
    brokerage_for,
    charges,
    equity_round_trip,
    option_round_trip,
    option_round_trip_by_broker,
)


def test_upstox_intraday_note_11_dec():
    # JSWENERGY 25 @ 490 / 492.50 and NH 5 @ 2114 / 2084.40: levies ₹26.61
    # (112.11 payable - 85.50 obligation).
    c = charges(
        "UPSTOX",
        EQUITY_INTRADAY,
        [12250.0, 10570.0],
        [12312.5, 10422.0],
        brokerage=UPSTOX_BASIC_NOTES[EQUITY_INTRADAY],
    )
    assert c.brokerage == pytest.approx(15.17, abs=0.01)
    assert c.stt == pytest.approx(5.68, abs=0.05)
    assert c.total == pytest.approx(26.61, abs=1.0)


def test_upstox_delivery_buy_note_14_dec():
    # ASTERDM 9 @ 826.40: levies ₹20.08 (7457.68 - 7437.60).
    basic = UPSTOX_BASIC_NOTES[EQUITY_DELIVERY]
    c = charges("UPSTOX", EQUITY_DELIVERY, [7437.6], [], brokerage=basic)
    assert c.brokerage == 10.0
    assert c.total == pytest.approx(20.08, abs=1.0)


def test_angelone_delivery_buy_note_28_oct():
    # MOTHERSON 200 @ 155: levies ₹60.76 (31060.76 - 31000), brokerage ₹20.
    c = charges("ANGELONE", EQUITY_DELIVERY, [31000.0], [])
    assert c.total == pytest.approx(60.76, abs=1.0)


def test_angelone_options_note_28_oct():
    # 16 option orders: brokerage ₹320, STT 166, exchange 80.97, GST 72.22, stamp 4, SEBI 0.23
    # = ₹643.42.
    buys = [23750, 25350, 14027.5, 4298.75, 16625, 10807.5, 4097.5, 18562.5]
    sells = [25000, 28000, 10090.75, 5973, 5687.5, 8910, 6050, 20652.5]
    c = charges("ANGELONE", OPTIONS, buys, sells)
    assert c.brokerage == 320.0
    assert c.stt == pytest.approx(166.0, abs=1.0)
    assert c.exchange == pytest.approx(80.97, abs=0.5)
    assert c.total == pytest.approx(643.42, abs=2.0)


def test_unknown_broker_is_flat_20_and_marked_unconfirmed():
    fee = brokerage_for("PAPER", EQUITY_INTRADAY)
    assert fee.per_order == 20.0 and not fee.confirmed
    assert equity_round_trip(None, 10, 100.0, intraday=True).brokerage == 40.0


def test_no_dp_charge_until_a_note_shows_one():
    assert charges("ANGELONE", EQUITY_DELIVERY, [], [31000.0]).dp == 0.0


def test_unknown_segment_is_refused():
    with pytest.raises(ValueError):
        brokerage_for("UPSTOX", "FUTURES")


def test_upstox_plus_takes_the_lower_of_30_and_the_percentage():
    assert charges("UPSTOX", EQUITY_INTRADAY, [10000.0], []).brokerage == 10.0  # 0.1%
    assert charges("UPSTOX", EQUITY_INTRADAY, [50000.0], []).brokerage == 30.0  # cap
    assert charges("UPSTOX", EQUITY_DELIVERY, [7437.6], []).brokerage == 30.0


def test_option_brokerage_is_per_order_not_per_lot():
    one_lot = option_round_trip("ANGELONE", [("BUY", 5000.0)])
    ten_lots = option_round_trip("ANGELONE", [("BUY", 50000.0)])
    assert one_lot.brokerage == ten_lots.brokerage == 40.0  # open + close


def test_iron_condor_round_trip_per_broker():
    legs = [("SELL", 3000.0), ("BUY", 1000.0), ("SELL", 3000.0), ("BUY", 1000.0)]
    by_broker = option_round_trip_by_broker(legs)
    assert by_broker["ANGELONE"]["brokerage"] == 160.0  # 8 orders x ₹20
    assert by_broker["UPSTOX"]["brokerage"] == 240.0  # 8 orders x ₹30
    # STT 0.15% of the 8,000 sold over the round trip
    assert by_broker["ANGELONE"]["stt"] == 12.0
    assert by_broker["UPSTOX"]["total"] > by_broker["ANGELONE"]["total"]
