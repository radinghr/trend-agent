"""YouTube Data API v3 fetcher — supports multi-country (DACH) parallel fetch."""

import asyncio

import httpx
import structlog

from trend_digest.config import Settings
from trend_digest.fetchers.base import Fetcher
from trend_digest.models import TrendItem

log = structlog.get_logger(__name__)

_YT_VIDEOS_URL = "https://www.googleapis.com/youtube/v3/videos"
_SNIPPET_MAX = 500
_TIMEOUT = 30.0
_MAX_RETRIES = 1


class YouTubeFetcher(Fetcher):
    def __init__(self, settings: Settings) -> None:
        if not settings.youtube_api_key:
            raise ValueError("youtube_api_key is required for YouTubeFetcher")
        self._api_key: str = settings.youtube_api_key
        self._countries: list[str] = settings.region_countries
        self._max_results: int = settings.youtube_max_results

    async def fetch(self) -> list[TrendItem]:
        country_results: list[list[TrendItem]] = list(
            await asyncio.gather(*[self._fetch_country(c) for c in self._countries])
        )
        # Deduplicate by video ID — keep first (highest-engagement) occurrence per country order
        seen: set[str] = set()
        items: list[TrendItem] = []
        for batch in country_results:
            for item in batch:
                vid_id = str(item.metadata.get("video_id", item.url))
                if vid_id not in seen:
                    seen.add(vid_id)
                    items.append(item)
        log.info("youtube.fetch_complete", total=len(items), countries=self._countries)
        return items

    async def _fetch_country(self, country: str) -> list[TrendItem]:
        for attempt in range(_MAX_RETRIES + 1):
            try:
                return await self._fetch_country_once(country)
            except _QuotaError as exc:
                log.warning("youtube.quota_exceeded", country=country, error=str(exc))
                return []
            except Exception as exc:
                if attempt < _MAX_RETRIES:
                    log.warning(
                        "youtube.fetch_retry", country=country, attempt=attempt + 1, error=str(exc)
                    )
                else:
                    log.error("youtube.fetch_failed", country=country, error=str(exc))
                    return []
        return []

    async def _fetch_country_once(self, country: str) -> list[TrendItem]:
        params = {
            "key": self._api_key,
            "part": "snippet,statistics",
            "chart": "mostPopular",
            "regionCode": country,
            "maxResults": str(self._max_results),
        }
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            response = await client.get(_YT_VIDEOS_URL, params=params)

        if response.status_code == 403:
            data = response.json()
            errors = data.get("error", {}).get("errors", [])
            reasons = [e.get("reason", "") for e in errors]
            if any("quota" in r.lower() for r in reasons):
                raise _QuotaError("YouTube API quota exceeded")

        response.raise_for_status()
        data = response.json()

        items: list[TrendItem] = []
        for video in data.get("items", []):
            item = _parse_video(video, country)
            if item:
                items.append(item)

        log.info("youtube.fetched", count=len(items), country=country)
        return items


def _parse_video(video: dict, country: str) -> TrendItem | None:  # type: ignore[type-arg]
    try:
        vid_id = video["id"]
        snippet = video["snippet"]
        stats = video.get("statistics", {})

        title = snippet.get("title", "")
        description = snippet.get("description", "")[:_SNIPPET_MAX]
        channel_title = snippet.get("channelTitle", "")
        tags = snippet.get("tags", [])
        view_count = int(stats.get("viewCount", 0))

        return TrendItem(
            source="youtube",
            title=title,
            url=f"https://www.youtube.com/watch?v={vid_id}",
            engagement=view_count,
            snippet=description,
            metadata={"video_id": vid_id, "channel": channel_title, "tags": tags, "country": country},
        )
    except (KeyError, ValueError, TypeError) as exc:
        log.warning("youtube.parse_error", error=str(exc))
        return None


class _QuotaError(Exception):
    pass
