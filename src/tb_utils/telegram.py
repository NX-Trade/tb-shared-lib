"""Telegram Notification Utility with multi-channel routing."""

import html
import logging
import os
import re
import time
from enum import StrEnum
from typing import Optional

import requests

logger = logging.getLogger("tb_utils.telegram")


def escape_html(text: str) -> str:
    """Escape HTML characters to prevent Telegram parse errors."""
    return html.escape(str(text), quote=False)


_TAG = re.compile(r"</?(?:b|i|u|s|em|strong|code|pre|a|tg-spoiler)(?:\s[^<>]*)?>", re.IGNORECASE)


def _strip_tags(text: str) -> str:
    """The message without Telegram's HTML formatting tags, for the plain-text resend."""
    return html.unescape(_TAG.sub("", text))


def _chunk_message(text: str, max_chars: int = 4000) -> list[str]:
    """Split message into chunks <= max_chars along line breaks where possible."""
    if len(text) <= max_chars:
        return [text]

    chunks: list[str] = []
    lines = text.split("\n")
    current_chunk: list[str] = []
    current_len = 0

    for line in lines:
        line_len = len(line) + 1
        if current_len + line_len > max_chars and current_chunk:
            chunks.append("\n".join(current_chunk))
            current_chunk = [line]
            current_len = line_len
        else:
            current_chunk.append(line)
            current_len += line_len

    if current_chunk:
        chunks.append("\n".join(current_chunk))

    return chunks


class TelegramChannel(StrEnum):
    """Telegram routing channels."""

    DEFAULT = "DEFAULT"
    # Shown in Telegram as "NX Alpha Info" (was "NX Trade" until 13 Dec 2026; the chat id, which
    # is what TG_ALPHA_CHAT_ID holds, did not change).
    ALPHA = "ALPHA"  # Signals, trade fills, position exits, orders, filings, the pre-market note
    ERRORS = "ERRORS"  # Circuit breakers, fatal task failures, unhandled worker exceptions
    SYNC = "SYNC"  # EOD data sync, bhavcopy ingest, participant OI updates


class TelegramNotifier:
    """Telegram Notifier using standard Bot API with multi-channel support."""

    def __init__(
        self,
        token: Optional[str] = None,
        chat_id: Optional[str] = None,
        channel: str | TelegramChannel = TelegramChannel.DEFAULT,
    ) -> None:
        if isinstance(channel, TelegramChannel):
            self.channel = channel.value
        elif isinstance(channel, str) and channel.strip():
            self.channel = channel.strip().upper()
        else:
            self.channel = TelegramChannel.DEFAULT.value

        # Resolve Token: explicit -> TG_{CHANNEL}_TOKEN -> TG_TOKEN
        if token:
            self.token = token
        elif self.channel != TelegramChannel.DEFAULT.value and os.getenv(
            f"TG_{self.channel}_TOKEN"
        ):
            self.token = os.getenv(f"TG_{self.channel}_TOKEN")
        else:
            self.token = os.getenv("TG_TOKEN")

        # Resolve Chat ID: explicit -> TG_{CHANNEL}_CHAT_ID -> TG_CHAT_ID
        if chat_id:
            resolved_id = str(chat_id).strip()
        elif self.channel != TelegramChannel.DEFAULT.value and os.getenv(
            f"TG_{self.channel}_CHAT_ID"
        ):
            resolved_id = os.getenv(f"TG_{self.channel}_CHAT_ID", "").strip()
        else:
            resolved_id = os.getenv("TG_CHAT_ID", "").strip()

        # Sanitize Telegram channel/supergroup chat IDs:
        # Telegram channel/supergroup IDs must start with '-100' (e.g. -1001740265319).
        # If configured without the leading '-' sign, automatically prefix it.
        if (
            resolved_id
            and resolved_id.isdigit()
            and resolved_id.startswith("100")
            and len(resolved_id) >= 12
        ):
            resolved_id = f"-{resolved_id}"

        self.chat_id = resolved_id

        self.api_url = (
            f"https://api.telegram.org/bot{self.token}/sendMessage" if self.token else None
        )

    def send(
        self,
        message: str,
        channel: Optional[str | TelegramChannel] = None,
    ) -> bool:
        """Send a message to the configured Telegram chat, chunking if too long."""
        if channel is not None:
            target_ch = (
                channel.value
                if isinstance(channel, TelegramChannel)
                else str(channel).strip().upper()
            )
            if target_ch != self.channel:
                return TelegramNotifier(channel=target_ch).send(message)

        if not self.token or not self.chat_id:
            logger.warning(
                "Telegram Notifier: Missing TG_TOKEN or TG_CHAT_ID for channel %s. "
                "Notification skipped.",
                self.channel,
            )
            return False

        chunks = _chunk_message(message, max_chars=4000)
        overall_success = True

        for idx, chunk in enumerate(chunks):
            if idx > 0:
                time.sleep(2.5)
            payload = {"chat_id": self.chat_id, "text": chunk, "parse_mode": "HTML"}
            try:
                response = requests.post(self.api_url, json=payload, timeout=10)
                if response.status_code == 429:
                    retry_after = self._extract_retry_after(response)
                    logger.warning(
                        "Telegram rate-limited (429) on %s; sleeping %.1fs and retrying.",
                        self.channel,
                        retry_after,
                    )
                    time.sleep(retry_after)
                    response = requests.post(self.api_url, json=payload, timeout=10)
                if response.status_code == 400 and "can't parse entities" in response.text:
                    # A stray "<" in the text ("RSI <= 30") is not valid HTML for Telegram and the
                    # whole alert is refused. Resend it as plain text rather than lose it.
                    logger.warning(
                        "Telegram refused the HTML in an alert; resending as plain text."
                    )
                    plain = {"chat_id": self.chat_id, "text": _strip_tags(chunk)}
                    response = requests.post(self.api_url, json=plain, timeout=10)
                response.raise_for_status()
            except requests.exceptions.RequestException as exc:
                resp_text = ""
                if hasattr(exc, "response") and exc.response is not None:
                    resp_text = f" | Response: {exc.response.text}"
                logger.exception(
                    "Failed to send Telegram notification to channel %s (chat_id=%s)%s",
                    self.channel,
                    self.chat_id,
                    resp_text,
                )
                overall_success = False

        if overall_success:
            logger.info("Telegram notification sent successfully to %s.", self.channel)

        return overall_success

    @staticmethod
    def _extract_retry_after(response: requests.Response) -> float:
        """Read Telegram's 429 retry_after delay (capped at 15s, default 5s)."""
        try:
            body = response.json()
            retry_after = float(body.get("parameters", {}).get("retry_after", 5))
            return max(1.0, min(retry_after, 15.0))
        except Exception:
            return 5.0


def send_telegram_alert(
    message: str,
    channel: str | TelegramChannel = TelegramChannel.DEFAULT,
) -> bool:
    """Convenience function to send a quick Telegram notification to a specific channel."""
    try:
        notifier = TelegramNotifier(channel=channel)
        return notifier.send(message)
    except Exception as tg_err:
        logger.exception("Failed to send Telegram alert: %s", tg_err)
        return False


def send_alpha_alert(message: str) -> bool:
    """Convenience function to send an alert to the ALPHA signals and orders channel."""
    return send_telegram_alert(message, channel=TelegramChannel.ALPHA)


def send_error_alert(
    title: str,
    error: Optional[Exception | str] = None,
    details: Optional[str] = None,
) -> bool:
    """Send a structured error alert to the ERRORS channel with automatic HTML escaping."""
    lines = [f"🚨 <b>{escape_html(title)}</b>"]
    if error is not None:
        lines.append(f"<b>Error:</b> <code>{escape_html(str(error))}</code>")
    if details:
        lines.append(f"<b>Details:</b> {escape_html(details)}")
    return send_telegram_alert("\n".join(lines), channel=TelegramChannel.ERRORS)


def send_sync_alert(message: str) -> bool:
    """Convenience function to send an alert to the SYNC data pipeline channel."""
    return send_telegram_alert(message, channel=TelegramChannel.SYNC)


def send_telegram_batch(
    messages: list[str],
    channel: str | TelegramChannel = TelegramChannel.DEFAULT,
    delay_seconds: float = 3.0,
) -> int:
    """Send multiple Telegram alerts sequentially with a stagger delay to avoid HTTP 429."""
    sent = 0
    for idx, msg in enumerate(messages):
        if idx > 0 and delay_seconds > 0:
            time.sleep(delay_seconds)
        if send_telegram_alert(msg, channel=channel):
            sent += 1
    return sent
