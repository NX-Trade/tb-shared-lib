from tb_utils.order_tags import tag_intent
from tb_utils.utils.enums import OrderIntentEnum


def test_exit_tags_written_by_the_engine():
    assert tag_intent("auto_square_off") == OrderIntentEnum.EXIT
    assert tag_intent("target_holding_exit") == OrderIntentEnum.TARGET
    assert tag_intent("sl_12") == OrderIntentEnum.STOP
    assert tag_intent("monitor_stop") == OrderIntentEnum.STOP
    assert tag_intent("close_spread_7") == OrderIntentEnum.SPREAD_LEG
    assert tag_intent("panic_liquidation") == OrderIntentEnum.EXIT


def test_entry_tags_say_nothing():
    for tag in (None, "", "event_breakout", "manual_portal", "multi_week_reversal"):
        assert tag_intent(tag) is None
