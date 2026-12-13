# pylint: disable=import-outside-toplevel,redefined-outer-name,reimported
"""Unit tests for TelegramNotifier and multi-channel routing."""

import os
from unittest.mock import MagicMock, patch

import requests

from tb_utils import (
    TelegramChannel,
    TelegramNotifier,
    send_telegram_alert,
    send_telegram_batch,
)


def test_telegram_channel_enum_values():
    """Verify channel enum values."""
    assert TelegramChannel.DEFAULT.value == "DEFAULT"
    assert TelegramChannel.ALPHA.value == "ALPHA"
    assert TelegramChannel.ERRORS.value == "ERRORS"
    assert TelegramChannel.SYNC.value == "SYNC"
    assert TelegramChannel.TRADES.value == "TRADES"


def test_telegram_notifier_explicit_credentials():
    """Explicit credentials override env vars."""
    notifier = TelegramNotifier(token="custom_token", chat_id="custom_chat_123")
    assert notifier.token == "custom_token"
    assert notifier.chat_id == "custom_chat_123"
    assert notifier.channel == TelegramChannel.DEFAULT.value
    assert notifier.api_url == "https://api.telegram.org/botcustom_token/sendMessage"


def test_telegram_notifier_default_channel_fallback():
    """Default channel resolves from TG_TOKEN and TG_CHAT_ID."""
    with patch.dict(
        os.environ, {"TG_TOKEN": "default_tok", "TG_CHAT_ID": "default_chat"}, clear=True
    ):
        notifier = TelegramNotifier()
        assert notifier.token == "default_tok"
        assert notifier.chat_id == "default_chat"
        assert notifier.channel == "DEFAULT"


def test_telegram_notifier_alpha_channel_specific_env():
    """ALPHA channel resolves from TG_ALPHA_TOKEN and TG_ALPHA_CHAT_ID."""
    env = {
        "TG_TOKEN": "fallback_tok",
        "TG_CHAT_ID": "fallback_chat",
        "TG_ALPHA_TOKEN": "alpha_tok",
        "TG_ALPHA_CHAT_ID": "-100123456789",
    }
    with patch.dict(os.environ, env, clear=True):
        notifier = TelegramNotifier(channel=TelegramChannel.ALPHA)
        assert notifier.token == "alpha_tok"
        assert notifier.chat_id == "-100123456789"
        assert notifier.channel == "ALPHA"


def test_telegram_notifier_channel_fallback_to_default():
    """Channel with no specific env falls back to TG_TOKEN and TG_CHAT_ID."""
    env = {
        "TG_TOKEN": "fallback_tok",
        "TG_CHAT_ID": "fallback_chat",
    }
    with patch.dict(os.environ, env, clear=True):
        notifier = TelegramNotifier(channel=TelegramChannel.ERRORS)
        assert notifier.token == "fallback_tok"
        assert notifier.chat_id == "fallback_chat"
        assert notifier.channel == "ERRORS"


def test_telegram_notifier_string_channel_normalized():
    """String channel names are normalized to uppercase."""
    env = {
        "TG_SYNC_TOKEN": "sync_tok",
        "TG_SYNC_CHAT_ID": "sync_chat",
    }
    with patch.dict(os.environ, env, clear=True):
        notifier = TelegramNotifier(channel="sync")
        assert notifier.channel == "SYNC"
        assert notifier.token == "sync_tok"
        assert notifier.chat_id == "sync_chat"


def test_telegram_notifier_missing_credentials():
    """Missing token or chat_id returns False without raising."""
    with patch.dict(os.environ, {}, clear=True):
        notifier = TelegramNotifier()
        assert notifier.send("Test message") is False


@patch("requests.post")
def test_telegram_notifier_send_success(mock_post):
    """Successful send returns True and posts payload with HTML parse_mode."""
    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_post.return_value = mock_resp

    notifier = TelegramNotifier(token="tok123", chat_id="chat456")
    res = notifier.send("<b>Hello World</b>")

    assert res is True
    mock_post.assert_called_once_with(
        "https://api.telegram.org/bottok123/sendMessage",
        json={"chat_id": "chat456", "text": "<b>Hello World</b>", "parse_mode": "HTML"},
        timeout=10,
    )


@patch("requests.post")
def test_telegram_notifier_send_failure(mock_post):
    """Request exception returns False without crashing."""
    mock_post.side_effect = requests.exceptions.RequestException("Connection error")

    notifier = TelegramNotifier(token="tok123", chat_id="chat456")
    res = notifier.send("Test alert")

    assert res is False


@patch("requests.post")
def test_telegram_notifier_send_with_channel_override(mock_post):
    """Calling send(channel=...) dispatches to the specified channel."""
    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_post.return_value = mock_resp

    env = {
        "TG_TOKEN": "tok_default",
        "TG_CHAT_ID": "chat_default",
        "TG_ERRORS_CHAT_ID": "chat_errors",
    }
    with patch.dict(os.environ, env, clear=True):
        notifier = TelegramNotifier()
        res = notifier.send("Error occurred!", channel=TelegramChannel.ERRORS)
        assert res is True
        mock_post.assert_called_once_with(
            "https://api.telegram.org/bottok_default/sendMessage",
            json={"chat_id": "chat_errors", "text": "Error occurred!", "parse_mode": "HTML"},
            timeout=10,
        )


@patch("requests.post")
def test_send_telegram_alert_convenience(mock_post):
    """send_telegram_alert dispatches to the specified channel."""
    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_post.return_value = mock_resp

    env = {
        "TG_ALPHA_TOKEN": "tok_alpha",
        "TG_ALPHA_CHAT_ID": "chat_alpha",
    }
    with patch.dict(os.environ, env, clear=True):
        res = send_telegram_alert("New STC Signal!", channel=TelegramChannel.ALPHA)
        assert res is True
        mock_post.assert_called_once_with(
            "https://api.telegram.org/bottok_alpha/sendMessage",
            json={"chat_id": "chat_alpha", "text": "New STC Signal!", "parse_mode": "HTML"},
            timeout=10,
        )


def test_escape_html():
    """Verify HTML special characters are properly escaped."""
    from tb_utils import escape_html

    assert escape_html("x < 10 & y > 5") == "x &lt; 10 &amp; y &gt; 5"
    assert escape_html(123) == "123"


@patch("requests.post")
def test_telegram_notifier_chunks_long_message(mock_post):
    """Messages longer than 4000 chars are split into multiple requests."""
    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_post.return_value = mock_resp

    long_message = "\n".join([f"Line {i}: " + "A" * 100 for i in range(50)])  # ~5000 chars
    assert len(long_message) > 4000

    notifier = TelegramNotifier(token="tok", chat_id="chat")
    res = notifier.send(long_message)

    assert res is True
    assert mock_post.call_count >= 2


@patch("requests.post")
def test_send_channel_helpers(mock_post):
    """Test send_alpha_alert, send_error_alert, send_sync_alert."""
    from tb_utils import (  # pylint: disable=import-outside-toplevel
        send_alpha_alert,
        send_error_alert,
        send_sync_alert,
    )

    mock_resp = MagicMock()
    mock_resp.raise_for_status.return_value = None
    mock_post.return_value = mock_resp

    env = {
        "TG_TOKEN": "base_tok",
        "TG_CHAT_ID": "base_chat",
        "TG_ALPHA_TOKEN": "alpha_tok",
        "TG_ERRORS_TOKEN": "errors_tok",
        "TG_SYNC_TOKEN": "sync_tok",
    }
    with patch.dict(os.environ, env, clear=True):
        assert send_alpha_alert("Alpha trade fill") is True
        assert send_sync_alert("Bhavcopy synced") is True
        assert (
            send_error_alert("Task crashed", error=ValueError("Bad <value>"), details="In pipeline")
            is True
        )

    assert mock_post.call_count == 3
    # Verify error alert auto-escaped bad characters
    error_call = mock_post.call_args_list[2]
    assert "&lt;value&gt;" in error_call[1]["json"]["text"]


@patch("requests.post")
def test_telegram_notifier_handles_http_error(mock_post):
    """Verify HTTPError with response body is handled gracefully without crashing."""
    import requests

    mock_resp = MagicMock()
    mock_resp.text = '{"ok":false,"error_code":400,"description":"Bad Request: chat not found"}'
    mock_resp.status_code = 400
    mock_err = requests.exceptions.HTTPError(response=mock_resp)
    mock_resp.raise_for_status.side_effect = mock_err
    mock_post.return_value = mock_resp

    notifier = TelegramNotifier(token="tok", chat_id="invalid_chat", channel=TelegramChannel.ALPHA)
    success = notifier.send("Test message")

    assert success is False
    assert mock_post.called


def test_an_alert_telegram_cannot_parse_is_resent_as_plain_text():
    """A raw '<' makes Telegram refuse the HTML; the alert must still arrive."""
    refused = MagicMock(
        status_code=400, text='{"description":"Bad Request: can\'t parse entities"}'
    )
    accepted = MagicMock(status_code=200, text="{}")
    accepted.raise_for_status.return_value = None

    with patch("tb_utils.telegram.requests.post", side_effect=[refused, accepted]) as post:
        ok = TelegramNotifier(token="t", chat_id="c").send("<b>SIGNAL</b> RSI <= 30 &amp; rising")

    assert ok is True
    assert post.call_count == 2
    resent = post.call_args_list[1].kwargs["json"]
    assert "parse_mode" not in resent
    assert resent["text"] == "SIGNAL RSI <= 30 & rising"


def test_telegram_notifier_retries_on_429_retry_after():
    """HTTP 429 reads parameters.retry_after, sleeps, and retries once."""
    rate_limited = MagicMock()
    rate_limited.status_code = 429
    rate_limited.json.return_value = {"parameters": {"retry_after": 3}}

    ok_resp = MagicMock()
    ok_resp.status_code = 200
    ok_resp.raise_for_status.return_value = None

    notifier = TelegramNotifier(token="tok", chat_id="chat")
    with (
        patch("tb_utils.telegram.requests.post", side_effect=[rate_limited, ok_resp]) as post,
        patch("tb_utils.telegram.time.sleep") as mock_sleep,
    ):
        ok = notifier.send("SIGNAL TEST")

    assert ok is True
    assert post.call_count == 2
    mock_sleep.assert_called_once_with(3.0)


def test_send_telegram_batch_staggers_messages():
    """send_telegram_batch sleeps delay_seconds between consecutive messages."""
    with (
        patch("tb_utils.telegram.send_telegram_alert", return_value=True) as mock_send,
        patch("tb_utils.telegram.time.sleep") as mock_sleep,
    ):
        sent = send_telegram_batch(["msg1", "msg2", "msg3"], channel="ALPHA", delay_seconds=3.0)

    assert sent == 3
    assert mock_send.call_count == 3
    assert mock_sleep.call_count == 2
    mock_sleep.assert_called_with(3.0)


def test_trades_go_to_their_own_chat_or_stay_in_alpha_until_one_is_set():
    """TRADES has its own chat once TG_TRADES_CHAT_ID is set; until then it uses ALPHA's."""
    env = {"TG_TOKEN": "t", "TG_CHAT_ID": "-1000000000001", "TG_ALPHA_CHAT_ID": "-1000000000002"}
    with patch.dict(os.environ, env, clear=True):
        assert TelegramNotifier(channel=TelegramChannel.TRADES).chat_id == "-1000000000002"
    with patch.dict(os.environ, {**env, "TG_TRADES_CHAT_ID": "-1000000000003"}, clear=True):
        assert TelegramNotifier(channel="trades").chat_id == "-1000000000003"


def test_sync_without_its_own_chat_goes_to_the_system_chat():
    env = {"TG_TOKEN": "t", "TG_CHAT_ID": "-1000000000001", "TG_ERRORS_CHAT_ID": "-1000000000009"}
    with patch.dict(os.environ, env, clear=True):
        assert TelegramNotifier(channel=TelegramChannel.SYNC).chat_id == "-1000000000009"


def test_only_beat_tasks_that_run_a_few_times_a_day_are_announced():
    from datetime import timedelta
    from types import SimpleNamespace

    from tb_utils.telegram import announce_success, runs_per_day

    def crontab(hour, minute):  # celery's crontab exposes the expanded sets the same way
        def expand(v, top):
            if isinstance(v, int):
                return {v}
            if v.startswith("*/"):
                return set(range(0, top, int(v[2:])))
            if "-" in v:
                lo, hi = map(int, v.split("-"))
                return set(range(lo, hi + 1))
            return {int(x) for x in v.split(",")}

        return SimpleNamespace(hour=expand(hour, 24), minute=expand(minute, 60))

    beat = {
        "daily": {"task": "x.daily", "schedule": crontab(hour=13, minute=30)},
        "twice": {"task": "x.twice", "schedule": crontab(hour="3,15", minute=0)},
        "every-5": {"task": "x.scan", "schedule": crontab(hour="3-10", minute="*/5")},
        "interval": {"task": "x.poll", "schedule": timedelta(seconds=15)},
        "seconds": {"task": "x.raw", "schedule": 30.0},
    }
    assert runs_per_day(beat["every-5"]["schedule"]) == 96
    assert announce_success("x.daily", beat) and announce_success("x.twice", beat)
    assert not announce_success("x.scan", beat)
    assert not announce_success("x.poll", beat) and not announce_success("x.raw", beat)
    assert not announce_success("x.subtask", beat)  # not in beat: chained or manual


def test_three_variables_one_per_telegram_chat():
    """INFO carries ALPHA, TRADES carries TRADES, SYSTEM carries ERRORS, SYNC and the rest."""
    env = {
        "TG_TOKEN": "t",
        "TG_INFO_CHAT_ID": "-1001",
        "TG_TRADES_CHAT_ID": "-1002",
        "TG_SYSTEM_CHAT_ID": "-1003",
    }
    expected = {
        "ALPHA": "-1001",
        "TRADES": "-1002",
        "ERRORS": "-1003",
        "SYNC": "-1003",
        "DEFAULT": "-1003",
    }
    with patch.dict(os.environ, env, clear=True):
        assert {c: TelegramNotifier(channel=c).chat_id for c in expected} == expected


def test_the_new_variables_win_over_the_old_ones():
    env = {
        "TG_TOKEN": "t",
        "TG_SYSTEM_CHAT_ID": "-1003",
        "TG_ERRORS_CHAT_ID": "-1009",
        "TG_CHAT_ID": "-1008",
    }
    with patch.dict(os.environ, env, clear=True):
        assert TelegramNotifier(channel=TelegramChannel.ERRORS).chat_id == "-1003"
