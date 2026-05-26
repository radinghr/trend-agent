"""Telegram Bot API publisher for sending digest messages."""

import asyncio
import re
from datetime import UTC, datetime

import httpx
import structlog

from trend_digest.models import Digest

log = structlog.get_logger(__name__)

# Characters that must be escaped in MarkdownV2
_MDV2_SPECIAL = r"\_*[]()~`>#+-=|{}.!"
_MDV2_RE = re.compile(r"([" + re.escape(_MDV2_SPECIAL) + r"])")

TELEGRAM_MAX_CHARS = 4096
_INTER_MESSAGE_DELAY = 0.5  # seconds between messages to avoid flood limits


def escape_mdv2(text: str) -> str:
    """Escape all MarkdownV2 special characters in plain text."""
    return _MDV2_RE.sub(r"\\\1", text)


def _format_digest(digest: Digest) -> str:
    date_str = digest.generated_at.strftime("%Y-%m-%d")
    header = (
        f"📊 *Daily Trending Topics — {escape_mdv2(digest.region)} — {escape_mdv2(date_str)}*\n\n"
    )

    parts: list[str] = [header]
    for topic in digest.topics:
        rank_title = f"*{topic.rank}\\. {escape_mdv2(topic.title)}*\n"
        desc = escape_mdv2(topic.description) + "\n"
        sources_line = f"_Sources: {escape_mdv2(', '.join(topic.sources))}_\n\n"
        parts.append(rank_title + desc + sources_line)

    return "".join(parts)


def _split_messages(text: str) -> list[str]:
    """Split a message into chunks that fit within Telegram's 4096-char limit."""
    if len(text) <= TELEGRAM_MAX_CHARS:
        return [text]

    chunks: list[str] = []
    current = ""
    # Split on double newlines (between topic blocks) to avoid mid-block cuts
    for block in text.split("\n\n"):
        candidate = current + block + "\n\n"
        if len(candidate) > TELEGRAM_MAX_CHARS:
            if current:
                chunks.append(current.rstrip())
            current = block + "\n\n"
        else:
            current = candidate

    if current.strip():
        chunks.append(current.rstrip())

    return chunks or [text[:TELEGRAM_MAX_CHARS]]


class TelegramPublisher:
    def __init__(self, bot_token: str, channel_id: str) -> None:
        self._base_url = f"https://api.telegram.org/bot{bot_token}"
        self._channel_id = channel_id

    async def _send_message(self, client: httpx.AsyncClient, text: str) -> None:
        payload = {
            "chat_id": self._channel_id,
            "text": text,
            "parse_mode": "MarkdownV2",
            "disable_web_page_preview": True,
        }
        response = await client.post(
            f"{self._base_url}/sendMessage",
            json=payload,
            timeout=30.0,
        )
        data = response.json()
        if not data.get("ok"):
            raise RuntimeError(f"Telegram API error: {data.get('description', 'unknown error')}")
        log.debug("telegram.message_sent", chat_id=self._channel_id)

    async def publish(self, digest: Digest) -> None:
        text = _format_digest(digest)
        chunks = _split_messages(text)
        log.info("telegram.publishing", chunks=len(chunks), total_chars=len(text))

        async with httpx.AsyncClient() as client:
            for i, chunk in enumerate(chunks):
                if i > 0:
                    await asyncio.sleep(_INTER_MESSAGE_DELAY)
                await self._send_message(client, chunk)

        log.info("telegram.published", topics=len(digest.topics))

    async def send_test_message(self) -> None:
        now = datetime.now(UTC)
        test_text = escape_mdv2(
            f"✅ trend-digest test message — {now.strftime('%Y-%m-%d %H:%M:%S')} UTC\n"
            "If you see this, Telegram is configured correctly."
        )
        async with httpx.AsyncClient() as client:
            await self._send_message(client, test_text)
        log.info("telegram.test_sent")
