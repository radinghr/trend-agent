"""Main orchestration pipeline."""

import asyncio

import structlog

from trend_digest.analyzer import Analyzer
from trend_digest.config import Settings
from trend_digest.fetchers.base import Fetcher
from trend_digest.fetchers.gdelt import GDELTFetcher
from trend_digest.fetchers.google_trends import GoogleTrendsFetcher
from trend_digest.fetchers.youtube import YouTubeFetcher
from trend_digest.models import Digest, TrendItem
from trend_digest.telegram import TelegramPublisher

log = structlog.get_logger(__name__)


class ConfigError(Exception):
    pass


def build_fetchers(config: Settings) -> list[Fetcher]:
    """Build the list of active fetchers based on config toggles."""
    fetchers: list[Fetcher] = []
    if config.enable_youtube:
        fetchers.append(YouTubeFetcher(config))
    if config.enable_gdelt:
        fetchers.append(GDELTFetcher(config))
    if config.enable_google_trends:
        fetchers.append(GoogleTrendsFetcher(config))
    if config.enable_reddit:
        # Import here so asyncpraw (and aiohttp) is only loaded when Reddit is enabled
        from trend_digest.fetchers.reddit import RedditFetcher

        fetchers.append(RedditFetcher(config))
    if not fetchers:
        raise ConfigError(
            "No sources enabled — set at least one ENABLE_* variable to true"
        )
    return fetchers


async def _safe_fetch(fetcher: Fetcher) -> list[TrendItem]:
    """Run a fetcher, returning [] and logging on any uncaught exception."""
    try:
        return await fetcher.fetch()
    except Exception as exc:
        log.error(
            "pipeline.fetcher_exception",
            fetcher=type(fetcher).__name__,
            error=str(exc),
        )
        return []


async def run_pipeline(settings: Settings) -> Digest:
    fetchers = build_fetchers(settings)

    enabled = [type(f).__name__ for f in fetchers]
    log.info("pipeline.sources_enabled", sources=enabled, region=settings.region_label)

    results: list[list[TrendItem]] = list(
        await asyncio.gather(*[_safe_fetch(f) for f in fetchers])
    )

    source_counts = {
        type(fetchers[i]).__name__: len(results[i]) for i in range(len(fetchers))
    }
    log.info("pipeline.fetch_complete", **source_counts)

    all_items: list[TrendItem] = [item for batch in results for item in batch]
    if not all_items:
        raise RuntimeError("No items collected from any source — aborting.")

    analyzer = Analyzer(
        api_key=settings.anthropic_api_key,
        model=settings.anthropic_model,
        budget_usd=settings.anthropic_budget_usd,
    )
    digest = analyzer.analyze(all_items, region=settings.region_label, lookback_days=settings.lookback_days)

    publisher = TelegramPublisher(
        bot_token=settings.telegram_bot_token,
        channel_id=settings.telegram_channel_id,
    )
    await publisher.publish(digest)

    log.info("pipeline.done", topics=len(digest.topics), region=digest.region)
    return digest


async def fetch_only(settings: Settings) -> list[TrendItem]:
    fetchers = build_fetchers(settings)
    results: list[list[TrendItem]] = list(
        await asyncio.gather(*[_safe_fetch(f) for f in fetchers])
    )
    all_items: list[TrendItem] = [item for batch in results for item in batch]
    source_counts = {
        type(fetchers[i]).__name__: len(results[i]) for i in range(len(fetchers))
    }
    log.info("fetch_only.complete", **source_counts)
    return all_items
