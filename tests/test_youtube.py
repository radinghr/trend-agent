"""Tests for the YouTube fetcher."""

import httpx
import pytest
import respx

from tests.conftest import make_settings
from trend_digest.fetchers.youtube import YouTubeFetcher

_YT_URL = "https://www.googleapis.com/youtube/v3/videos"

SAMPLE_RESPONSE = {
    "items": [
        {
            "id": "abc123",
            "snippet": {
                "title": "Test Video Title",
                "description": "A test description that is long enough to check truncation works.",
                "channelTitle": "Test Channel",
                "tags": ["test", "video"],
            },
            "statistics": {"viewCount": "1234567"},
        },
        {
            "id": "def456",
            "snippet": {
                "title": "Second Video",
                "description": "Another description.",
                "channelTitle": "Another Channel",
                "tags": [],
            },
            "statistics": {"viewCount": "987654"},
        },
    ]
}

QUOTA_ERROR_RESPONSE = {
    "error": {
        "code": 403,
        "errors": [{"reason": "quotaExceeded", "message": "Quota exceeded"}],
    }
}


def _yt_fetcher(region: str = "US") -> YouTubeFetcher:
    return YouTubeFetcher(
        make_settings(enable_youtube=True, youtube_api_key="test-key", region_code=region)
    )


@pytest.mark.asyncio
async def test_fetch_parses_sample_response() -> None:
    with respx.mock:
        respx.get(_YT_URL).mock(return_value=httpx.Response(200, json=SAMPLE_RESPONSE))
        items = await _yt_fetcher().fetch()

    assert len(items) == 2
    assert items[0].source == "youtube"
    assert items[0].title == "Test Video Title"
    assert items[0].url == "https://www.youtube.com/watch?v=abc123"
    assert items[0].engagement == 1234567
    assert items[0].metadata["channel"] == "Test Channel"
    assert items[0].metadata["tags"] == ["test", "video"]
    assert items[0].metadata["country"] == "US"


@pytest.mark.asyncio
async def test_fetch_handles_quota_error() -> None:
    with respx.mock:
        respx.get(_YT_URL).mock(return_value=httpx.Response(403, json=QUOTA_ERROR_RESPONSE))
        items = await _yt_fetcher().fetch()

    assert items == []


@pytest.mark.asyncio
async def test_fetch_handles_empty_results() -> None:
    with respx.mock:
        respx.get(_YT_URL).mock(return_value=httpx.Response(200, json={"items": []}))
        items = await _yt_fetcher().fetch()

    assert items == []


@pytest.mark.asyncio
async def test_fetch_returns_empty_on_network_failure() -> None:
    with respx.mock:
        respx.get(_YT_URL).mock(side_effect=httpx.ConnectError("connection failed"))
        items = await _yt_fetcher().fetch()

    assert items == []


@pytest.mark.asyncio
async def test_snippet_truncated_to_500_chars() -> None:
    long_description = "x" * 1000
    response = {
        "items": [
            {
                "id": "vid1",
                "snippet": {
                    "title": "Long desc video",
                    "description": long_description,
                    "channelTitle": "Chan",
                    "tags": [],
                },
                "statistics": {"viewCount": "100"},
            }
        ]
    }
    with respx.mock:
        respx.get(_YT_URL).mock(return_value=httpx.Response(200, json=response))
        items = await _yt_fetcher().fetch()

    assert len(items[0].snippet) <= 500


@pytest.mark.asyncio
async def test_dach_fetches_all_three_countries() -> None:
    """DACH mode makes one request per country and deduplicates by video ID."""
    call_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        return httpx.Response(200, json=SAMPLE_RESPONSE)

    with respx.mock:
        respx.get(_YT_URL).mock(side_effect=handler)
        items = await _yt_fetcher(region="DACH").fetch()

    # 3 countries x 2 videos each, but deduped to 2 unique video IDs
    assert call_count == 3
    assert len(items) == 2


@pytest.mark.asyncio
async def test_deduplicates_by_video_id() -> None:
    """Same video appearing in multiple countries is included only once."""
    with respx.mock:
        respx.get(_YT_URL).mock(return_value=httpx.Response(200, json=SAMPLE_RESPONSE))
        fetcher = YouTubeFetcher(
            make_settings(enable_youtube=True, youtube_api_key="key", region_code="DACH")
        )
        items = await fetcher.fetch()

    video_ids = [item.metadata["video_id"] for item in items]
    assert len(video_ids) == len(set(video_ids))
