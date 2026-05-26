"""Tests for the Claude analyzer."""

import json
from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

import pytest
from pydantic import ValidationError

from trend_digest.analyzer import Analyzer
from trend_digest.models import TrendItem

_REGION = "DACH"

VALID_TOPICS = [
    {
        "rank": i,
        "title": f"Topic {i}",
        "description": "This is a two sentence description. It explains the topic well.",
        "sources": ["youtube", "gdelt"],
    }
    for i in range(1, 16)
]

VALID_DIGEST_JSON = json.dumps(
    {
        "generated_at": datetime.now(UTC).isoformat(),
        "region": _REGION,
        "topics": VALID_TOPICS,
    }
)

INVALID_JSON = "not valid json {"

WRONG_SCHEMA_JSON = json.dumps({"generated_at": "2025-01-01", "region": "DACH", "topics": []})


def _sample_items() -> list[TrendItem]:
    return [
        TrendItem(
            source="youtube",
            title="Big YouTube Video",
            url="https://youtube.com/watch?v=1",
            engagement=1_000_000,
            snippet="A viral video about something interesting.",
            metadata={"channel": "Test", "tags": [], "country": "DE"},
        ),
        TrendItem(
            source="gdelt",
            title="Breaking GDELT Story",
            url="https://spiegel.de/1",
            engagement=0,
            snippet="",
            metadata={"country": "DE", "domain": "spiegel.de", "language": "German"},
        ),
    ]


def _mock_message(text: str) -> MagicMock:
    content_block = MagicMock()
    content_block.text = text
    message = MagicMock()
    message.content = [content_block]
    return message


@pytest.fixture()
def analyzer() -> Analyzer:
    a = Analyzer(api_key="test-key", model="claude-opus-4-7")
    # Prevent real HTTP calls from count_tokens during budget checks
    mock_count = MagicMock()
    mock_count.input_tokens = 1_000
    a._client.messages.count_tokens = MagicMock(return_value=mock_count)  # type: ignore[method-assign]
    return a


def test_parses_valid_json_response(analyzer: Analyzer) -> None:
    with patch.object(analyzer._client.messages, "create", return_value=_mock_message(VALID_DIGEST_JSON)):
        digest = analyzer.analyze(_sample_items(), region=_REGION)

    assert len(digest.topics) == 15
    assert digest.region == _REGION
    assert digest.topics[0].rank == 1


def test_retries_on_invalid_json(analyzer: Analyzer) -> None:
    call_count = 0

    def side_effect(**kwargs):  # type: ignore[no-untyped-def]
        nonlocal call_count
        call_count += 1
        return _mock_message(VALID_DIGEST_JSON if call_count > 1 else INVALID_JSON)

    with patch.object(analyzer._client.messages, "create", side_effect=side_effect):
        digest = analyzer.analyze(_sample_items(), region=_REGION)

    assert call_count == 2
    assert len(digest.topics) == 15


def test_retries_on_schema_mismatch(analyzer: Analyzer) -> None:
    call_count = 0

    def side_effect(**kwargs):  # type: ignore[no-untyped-def]
        nonlocal call_count
        call_count += 1
        return _mock_message(VALID_DIGEST_JSON if call_count > 1 else WRONG_SCHEMA_JSON)

    with patch.object(analyzer._client.messages, "create", side_effect=side_effect):
        digest = analyzer.analyze(_sample_items(), region=_REGION)

    assert call_count == 2
    assert len(digest.topics) == 15


def test_raises_after_two_failures(analyzer: Analyzer) -> None:
    with patch.object(
        analyzer._client.messages, "create", return_value=_mock_message(INVALID_JSON)
    ), pytest.raises((json.JSONDecodeError, ValidationError, KeyError)):
        analyzer.analyze(_sample_items(), region=_REGION)


def test_system_prompt_includes_active_sources(analyzer: Analyzer) -> None:
    """The system prompt must list only the sources present in the input items."""
    captured_kwargs: list[dict] = []

    def capture(**kwargs):  # type: ignore[no-untyped-def]
        captured_kwargs.append(kwargs)
        return _mock_message(VALID_DIGEST_JSON)

    with patch.object(analyzer._client.messages, "create", side_effect=capture):
        analyzer.analyze(_sample_items(), region=_REGION)

    # system is a list of cache-control blocks; extract the text content
    system_blocks = captured_kwargs[0]["system"]
    system_text = "".join(
        block["text"] for block in system_blocks if isinstance(block, dict) and "text" in block
    )
    assert "youtube" in system_text
    assert "gdelt" in system_text
    # reddit not in items so should not be mentioned as an active source
    assert "reddit" not in system_text
