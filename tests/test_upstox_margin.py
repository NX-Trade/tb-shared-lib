# pylint: disable=line-too-long  # the recorded Upstox reply reads best as given
import datetime as dt

from tb_utils.broker.upstox_margin import MarginLeg, contract_field, margin_request, parse_margin

# The reply Upstox gave on 8 Dec 2026 for a NIFTY 26000/26200 CE bull call spread, one lot.
REPLY = {
    "status": "success",
    "data": {
        "margins": [
            {
                "span_margin": 0.0,
                "exposure_margin": 0.0,
                "net_buy_premium": 24960.0,
                "total_margin": 24960.0,
            },
            {
                "span_margin": 0.0,
                "exposure_margin": 34076.38,
                "net_buy_premium": 0.0,
                "total_margin": 34076.38,
            },
        ],
        "required_margin": 59036.38,
        "final_margin": 41015.13,
    },
}


def test_contract_field_uses_the_exchange_underlying_name():
    assert contract_field("NIFTY50", dt.date(2026, 12, 29), 26000, "CE") == "NIFTY26DEC2926000CE"


def test_request_body_is_one_instrument_per_leg_carried_forward():
    body = margin_request(
        [MarginLeg("NSE_FO|71505", 65, "BUY"), MarginLeg("NSE_FO|64127", 65, "SELL")]
    )
    assert body["instruments"][1] == {
        "instrument_key": "NSE_FO|64127", "quantity": 65, "transaction_type": "SELL", "product": "D",
    }  # fmt: skip


def test_parse_reads_final_margin_and_the_hedge_benefit():
    m = parse_margin(REPLY)
    assert m.total == 41015.13 and m.required == 59036.38
    assert m.premium == 24960.0 and m.exposure == 34076.38
    assert round(m.spread_benefit, 2) == 18021.25
    assert parse_margin({"status": "error"}) is None
