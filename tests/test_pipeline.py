"""Integration and unit tests for the pipeline."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
import respx

from tests.conftest import make_settings
from trend_digest.models import Digest, TrendingTopic, TrendItem
from trend_digest.pipeline import ConfigError, build_fetchers, fetch_only, run_pipeline

_YT_URL = "https://www.googleapis.com/youtube/v3/videos"
_GDELT_URL = "https://api.gdeltproject.org/api/v2/doc/doc"

_YT_RESPONSE = {
    "items": [
        {
            "id": "vid1",
            "snippet": {
                "title": "Pipeline Test Video",
                "description": "desc",
                "channelTitle": "Chan",
                "tags": [],
            },
            "statistics": {"viewCount": "100000"},
        }
    ]
}


def _make_real_digest() -> Digest:
    return Digest(
        generated_at=datetime.now(UTC),
        region="DACH",
        topics=[
            TrendingTopic(
                rank=i,
                title=f"Pipeline Topic {i}",
                description="A two sentence description. Second sentence here.",
                sources=["youtube", "gdelt"],
            )
            for i in range(1, 16)
        ],
    )


# ── build_fetchers tests ───────────────────────────────────────────────────────

def test_build_fetchers_youtube_only() -> None:
    s = make_settings(enable_youtube=True, youtube_api_key="key")
    fetchers = build_fetchers(s)
    assert len(fetchers) == 1
    assert type(fetchers[0]).__name__ == "YouTubeFetcher"


def test_build_fetchers_gdelt_only() -> None:
    s = make_settings(enable_gdelt=True)
    fetchers = build_fetchers(s)
    assert len(fetchers) == 1
    assert type(fetchers[0]).__name__ == "GDELTFetcher"


def test_build_fetchers_google_trends_only() -> None:
    s = make_settings(enable_google_trends=True)
    fetchers = build_fetchers(s)
    assert len(fetchers) == 1
    assert type(fetchers[0]).__name__ == "GoogleTrendsFetcher"


def test_build_fetchers_all_disabled_raises() -> None:
    s = make_settings()  # all disabled by default in make_settings
    with pytest.raises(ConfigError, match="No sources enabled"):
        build_fetchers(s)


def test_build_fetchers_multiple_sources() -> None:
    s = make_settings(
        enable_youtube=True,
        youtube_api_key="key",
        enable_gdelt=True,
        enable_google_trends=True,
    )
    fetchers = build_fetchers(s)
    assert len(fetchers) == 3


def test_build_fetchers_reddit_requires_creds() -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        make_settings(enable_reddit=True)  # missing reddit creds


# ── Pipeline integration tests ─────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_pipeline_end_to_end() -> None:
    settings = make_settings(
        enable_youtube=True,
        youtube_api_key="yt-key",
        enable_gdelt=False,
        enable_google_trends=False,
        region_code="DACH",
    )
    real_digest = _make_real_digest()

    with (
        respx.mock,
        patch("trend_digest.pipeline.Analyzer") as mock_analyzer_cls,
        patch("trend_digest.pipeline.TelegramPublisher") as mock_tg_cls,
    ):
        respx.get(_YT_URL).mock(return_value=httpx.Response(200, json=_YT_RESPONSE))

        mock_analyzer_instance = MagicMock()
        mock_analyzer_instance.analyze.return_value = real_digest
        mock_analyzer_cls.return_value = mock_analyzer_instance

        mock_tg_instance = MagicMock()
        mock_tg_instance.publish = AsyncMock()
        mock_tg_cls.return_value = mock_tg_instance

        digest = await run_pipeline(settings)

    assert digest.region == "DACH"
    assert len(digest.topics) == 15


@pytest.mark.asyncio
async def test_pipeline_raises_when_no_items_collected() -> None:
    settings = make_settings(enable_gdelt=True)

    with (
        respx.mock,
        patch("trend_digest.pipeline.GDELTFetcher") as mock_gdelt_cls,
    ):
        mock_gdelt = MagicMock()
        mock_gdelt.fetch = AsyncMock(return_value=[])
        mock_gdelt_cls.return_value = mock_gdelt

        with pytest.raises(RuntimeError, match="No items collected"):
            await run_pipeline(settings)


@pytest.mark.asyncio
async def test_one_source_failing_continues_with_others() -> None:
    """If one fetcher raises unexpectedly, the pipeline continues with remaining sources."""
    settings = make_settings(enable_gdelt=True, enable_google_trends=True)

    gdelt_item = TrendItem(
        source="gdelt",
        title="GDELT Story",
        url="https://example.com/1",
        engagement=0,
        snippet="",
        metadata={"country": "DE"},
    )

    real_digest = _make_real_digest()

    with (
        patch("trend_digest.pipeline.GDELTFetcher") as mock_gdelt_cls,
        patch("trend_digest.pipeline.GoogleTrendsFetcher") as mock_gt_cls,
        patch("trend_digest.pipeline.Analyzer") as mock_analyzer_cls,
        patch("trend_digest.pipeline.TelegramPublisher") as mock_tg_cls,
    ):
        # GDELT raises unexpectedly
        mock_gdelt = MagicMock()
        mock_gdelt.fetch = AsyncMock(side_effect=RuntimeError("GDELT down"))
        mock_gdelt_cls.return_value = mock_gdelt

        # Google Trends succeeds
        mock_gt = MagicMock()
        mock_gt.fetch = AsyncMock(return_value=[gdelt_item])
        mock_gt_cls.return_value = mock_gt

        mock_analyzer_instance = MagicMock()
        mock_analyzer_instance.analyze.return_value = real_digest
        mock_analyzer_cls.return_value = mock_analyzer_instance

        mock_tg_instance = MagicMock()
        mock_tg_instance.publish = AsyncMock()
        mock_tg_cls.return_value = mock_tg_instance

        # Should NOT raise — GDELT failure is absorbed
        digest = await run_pipeline(settings)

    assert digest is not None


@pytest.mark.asyncio
async def test_fetch_only_returns_combined_items() -> None:
    settings = make_settings(enable_gdelt=True, enable_google_trends=True)

    gdelt_item = TrendItem(
        source="gdelt",
        title="GDELT item",
        url="https://example.com/1",
        engagement=0,
        snippet="",
        metadata={"country": "DE"},
    )
    gt_item = TrendItem(
        source="google_trends",
        title="GT trend",
        url="https://trends.google.com/?q=test&geo=DE",
        engagement=10,
        snippet="",
        metadata={"country": "DE", "rank": 1},
    )

    with (
        patch("trend_digest.pipeline.GDELTFetcher") as mock_gdelt_cls,
        patch("trend_digest.pipeline.GoogleTrendsFetcher") as mock_gt_cls,
    ):
        mock_gdelt = MagicMock()
        mock_gdelt.fetch = AsyncMock(return_value=[gdelt_item])
        mock_gdelt_cls.return_value = mock_gdelt

        mock_gt = MagicMock()
        mock_gt.fetch = AsyncMock(return_value=[gt_item])
        mock_gt_cls.return_value = mock_gt

        items = await fetch_only(settings)

    assert len(items) == 2
    sources = {i.source for i in items}
    assert sources == {"gdelt", "google_trends"}
