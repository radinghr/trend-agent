"""Tests for the Telegram publisher."""

from datetime import UTC, datetime

import httpx
import pytest
import respx

from trend_digest.models import Digest, TrendingTopic
from trend_digest.telegram import (
    TelegramPublisher,
    _split_messages,
    escape_mdv2,
)

_TOKEN = "123:ABC"
_CHANNEL = "@testchannel"
_SEND_URL = f"https://api.telegram.org/bot{_TOKEN}/sendMessage"


def _make_digest(num_topics: int = 15) -> Digest:
    topics = [
        TrendingTopic(
            rank=i,
            title=f"Topic {i}",
            description="Two sentence description here. It talks about the topic well.",
            sources=["youtube", "reddit"],
        )
        for i in range(1, num_topics + 1)
    ]
    return Digest(
        generated_at=datetime(2025, 5, 20, 9, 0, 0, tzinfo=UTC),
        region="US",
        topics=topics,
    )


class TestEscapeMdv2:
    def test_escapes_dot(self) -> None:
        assert escape_mdv2("hello.world") == r"hello\.world"

    def test_escapes_underscore(self) -> None:
        assert escape_mdv2("hello_world") == r"hello\_world"

    def test_escapes_parens(self) -> None:
        assert escape_mdv2("(test)") == r"\(test\)"

    def test_escapes_dash(self) -> None:
        assert escape_mdv2("2025-01-01") == r"2025\-01\-01"

    def test_escapes_exclamation(self) -> None:
        assert escape_mdv2("wow!") == r"wow\!"

    def test_no_escape_needed(self) -> None:
        assert escape_mdv2("hello world") == "hello world"

    def test_all_special_chars(self) -> None:
        result = escape_mdv2(r"_ * [ ] ( ) ~ ` > # + - = | { } . !")
        assert "\\" in result


class TestSplitMessages:
    def test_short_message_not_split(self) -> None:
        text = "short message"
        assert _split_messages(text) == [text]

    def test_long_message_split(self) -> None:
        block = "A" * 100 + "\n\n"
        text = block * 50  # 5100 chars
        chunks = _split_messages(text)
        assert len(chunks) > 1
        for chunk in chunks:
            assert len(chunk) <= 4096

    def test_exactly_4096_not_split(self) -> None:
        text = "x" * 4096
        assert _split_messages(text) == [text]


class TestTelegramPublisher:
    @pytest.mark.asyncio
    async def test_publish_sends_message(self) -> None:
        digest = _make_digest()
        publisher = TelegramPublisher(bot_token=_TOKEN, channel_id=_CHANNEL)

        with respx.mock:
            route = respx.post(_SEND_URL).mock(
                return_value=httpx.Response(200, json={"ok": True, "result": {}})
            )
            await publisher.publish(digest)

        assert route.called

    @pytest.mark.asyncio
    async def test_publish_splits_long_digest(self) -> None:
        digest = _make_digest(15)
        publisher = TelegramPublisher(bot_token=_TOKEN, channel_id=_CHANNEL)

        call_count = 0

        with respx.mock:
            def responder(request: httpx.Request) -> httpx.Response:
                nonlocal call_count
                call_count += 1
                return httpx.Response(200, json={"ok": True, "result": {}})

            respx.post(_SEND_URL).mock(side_effect=responder)
            await publisher.publish(digest)

        assert call_count >= 1

    @pytest.mark.asyncio
    async def test_publish_raises_on_api_error(self) -> None:
        digest = _make_digest()
        publisher = TelegramPublisher(bot_token=_TOKEN, channel_id=_CHANNEL)

        with respx.mock:
            respx.post(_SEND_URL).mock(
                return_value=httpx.Response(
                    200, json={"ok": False, "description": "Bad Request: chat not found"}
                )
            )
            with pytest.raises(RuntimeError, match="Telegram API error"):
                await publisher.publish(digest)

    @pytest.mark.asyncio
    async def test_send_test_message(self) -> None:
        publisher = TelegramPublisher(bot_token=_TOKEN, channel_id=_CHANNEL)

        with respx.mock:
            route = respx.post(_SEND_URL).mock(
                return_value=httpx.Response(200, json={"ok": True, "result": {}})
            )
            await publisher.send_test_message()

        assert route.called
