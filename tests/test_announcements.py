from tb_utils.announcements import ground, should_read, user_prompt, valid

TEXT = "BEML has received an order worth Rs 767.25 crore (Rs 76,725 lakh) from the Ministry of Defence, to be executed in 24 months."


def test_numbers_in_the_text_are_kept_others_dropped():
    answer = {
        "event_type": "ORDER_WIN", "headline": "h", "summary": "s", "direction": "POSITIVE", "materiality": "HIGH",
        "order": {"value_cr": 767.25, "counterparty": "MoD", "execution_months": 18},
        "financials": {"order_book_cr": 16000},
        "key_numbers": [{"label": "order", "value": 767.25, "unit": "Rs cr"}, {"label": "made up", "value": 999}],
        "risks": ["a", "b", "c", "d"],
    }  # fmt: skip
    out = ground(answer, TEXT)
    assert out["order"]["value_cr"] == 767.25 and out["order"]["execution_months"] is None
    assert out["financials"]["order_book_cr"] is None
    assert [k["label"] for k in out["key_numbers"]] == ["order"]
    assert set(out["ungrounded"]) == {
        "order.execution_months=18",
        "financials.order_book_cr=16000",
        "key_numbers.made up=999",
    }
    assert len(out["risks"]) == 3


def test_crore_stated_in_lakh_counts_as_grounded():
    out = ground({"order": {"value_cr": 767.25}, "key_numbers": []}, "an order of Rs 76,725 lakh")
    assert out["order"]["value_cr"] == 767.25


def test_vocabulary_and_categories():
    assert valid(
        {"event_type": "ORDER_WIN", "direction": "POSITIVE", "materiality": "HIGH", "headline": "x"}
    )
    assert not valid(
        {"event_type": "BIG_NEWS", "direction": "POSITIVE", "materiality": "HIGH", "headline": "x"}
    )
    assert should_read("Bagging/Receiving of orders/contracts") and not should_read(
        "Trading Window"
    )
    assert "NSE: BEML" in user_prompt("BEML", "BEML Ltd", "c", "stub", "t" * 50_000)
