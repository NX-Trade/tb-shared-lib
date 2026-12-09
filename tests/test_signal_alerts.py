"""Telegram alert for new signals (9 Dec 2026)."""

from unittest.mock import MagicMock, patch

from tb_utils import signal_alerts as sa


def _sig(action="BUY", name="event_breakout", symbol="TATAPOWER"):
    return {"symbol": symbol, "strategy_name": name, "action": action, "timeframe": "INTRADAY",
            "entry": 412.5, "target": 430.0, "stop": 403.75, "reason": "EVENT_BREAKOUT above 410 <x>"}  # fmt: skip


def test_message_says_which_signals_trade_and_escapes_text():
    msg = sa.format_signal_alert(
        [_sig(), _sig("SELL", "research_mover_shadow", "SAIL")], {"event_breakout": 1}
    )
    assert "2 new signals" in msg
    assert (
        "BUY TATAPOWER" in msg
        and "Event breakout (intraday)" in msg
        and "trades on 1 account" in msg
    )
    assert "SELL SAIL" in msg and "not traded" in msg
    assert "Entry 412.50 · Target 430.00 · Stop 403.75" in msg
    assert "&lt;x&gt;" in msg


def test_watch_rows_are_not_announced():
    assert sa.format_signal_alert([_sig("WATCH")], {}) is None
    assert sa.notify_new_signals(MagicMock(), [_sig("WATCH")]) is False


def test_a_long_batch_is_cut():
    msg = sa.format_signal_alert([_sig(symbol=f"S{i}") for i in range(20)], {})
    assert "and 5 more" in msg and "S14" in msg and "S15" not in msg


def test_a_failure_never_raises():
    db = MagicMock()
    db.query.side_effect = RuntimeError("db down")
    assert sa.notify_new_signals(db, [_sig()]) is False
    with (
        patch.object(sa, "subscriber_counts", return_value={}),
        patch.object(sa, "send_telegram_alert", side_effect=RuntimeError("telegram down")),
    ):
        assert sa.notify_new_signals(MagicMock(), [_sig()]) is False


def test_the_verdict_is_shown_with_what_it_changes():
    rej = {
        "verdict": "REJECT",
        "confidence": 0.85,
        "reasoning": "short build-up at 1240",
        "degraded": False,
    }
    msg = sa.format_signal_alert([{**_sig(), "verdict": rej}], {"event_breakout": 1})
    assert (
        "❌ REJECT 85%" in msg
        and "short build-up at 1240" in msg
        and "the stock order is not blocked" in msg
    )
    spread = {**_sig(name="index_options_regime", symbol="NIFTY50"), "verdict": rej}
    assert "no spread without APPROVE" in sa.format_signal_alert(
        [spread], {"index_options_regime": 1}
    )
    shadow = sa.format_signal_alert([{**_sig(name="research_mover_shadow"), "verdict": rej}], {})
    assert "REJECT" in shadow and "blocked" not in shadow  # not traded: nothing to block
    assert "no verdict" in sa.format_signal_alert([{**_sig(), "verdict": None}], {})
    assert "no verdict" in sa.format_signal_alert(
        [{**_sig(), "verdict": {**rej, "degraded": True}}], {}
    )
