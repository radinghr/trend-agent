"""GDELT 2.0 DOC API fetcher — no API key required."""

import asyncio
import json as json_mod

import httpx
import structlog

from trend_digest.config import Settings
from trend_digest.fetchers.base import Fetcher
from trend_digest.models import TrendItem

log = structlog.get_logger(__name__)

_GDELT_URL = "https://api.gdeltproject.org/api/v2/doc/doc"
_TIMEOUT = 30.0
_MAX_RETRIES = 2
_RETRY_DELAY = 5.0

# GDELT language code for German-language sources
_GERMAN_LANG = "german"
# Countries where we apply the German language filter (DACH)
_GERMAN_SPEAKING = {"DE", "AT", "CH"}


class GDELTFetcher(Fetcher):
    def __init__(self, settings: Settings) -> None:
        self._countries: list[str] = settings.region_countries
        self._max_records: int = settings.gdelt_max_records
        self._timespan: str = settings.gdelt_timespan
        self._is_dach: bool = settings.region_code.upper() == "DACH"

    async def fetch(self) -> list[TrendItem]:
        # Sequential to avoid 429s from GDELT's free-tier rate limits
        seen: set[str] = set()
        items: list[TrendItem] = []
        for country in self._countries:
            for item in await self._fetch_country(country):
                if item.url not in seen:
                    seen.add(item.url)
                    items.append(item)
        log.info("gdelt.fetch_complete", total=len(items), countries=self._countries)
        return items

    async def _fetch_country(self, country: str) -> list[TrendItem]:
        for attempt in range(_MAX_RETRIES + 1):
            try:
                return await self._fetch_country_once(country)
            except Exception as exc:
                if attempt < _MAX_RETRIES:
                    log.warning(
                        "gdelt.fetch_retry", country=country, attempt=attempt + 1, error=str(exc)
                    )
                    await asyncio.sleep(_RETRY_DELAY)
                else:
                    log.error("gdelt.fetch_failed", country=country, error=str(exc))
                    return []
        return []

    async def _fetch_country_once(self, country: str) -> list[TrendItem]:
        # Build query: add German language filter for DACH countries
        if self._is_dach and country in _GERMAN_SPEAKING:
            query = f"sourcecountry:{country} sourcelang:{_GERMAN_LANG}"
        else:
            query = f"sourcecountry:{country}"

        params = {
            "query": query,
            "mode": "ArtList",
            "maxrecords": str(self._max_records),
            "format": "json",
            "timespan": self._timespan,
            "sort": "hybridrel",
        }

        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            response = await client.get(_GDELT_URL, params=params)

        response.raise_for_status()

        # GDELT occasionally returns malformed JSON — be defensive
        try:
            data = response.json()
        except (json_mod.JSONDecodeError, ValueError) as exc:
            log.warning("gdelt.malformed_json", country=country, error=str(exc))
            return []

        if not isinstance(data, dict):
            log.warning("gdelt.unexpected_response_type", country=country)
            return []

        articles = data.get("articles")
        if not isinstance(articles, list):
            log.warning("gdelt.no_articles", country=country)
            return []

        items: list[TrendItem] = []
        for article in articles:
            item = _parse_article(article, country)
            if item:
                items.append(item)

        log.info("gdelt.fetched", count=len(items), country=country)
        return items


def _parse_article(article: object, country: str) -> TrendItem | None:
    if not isinstance(article, dict):
        return None
    try:
        url: str = article.get("url", "") or ""
        title: str = article.get("title", "") or ""
        domain: str = article.get("domain", "") or ""
        language: str = article.get("language", "") or ""

        if not url or not title:
            return None

        return TrendItem(
            source="gdelt",
            title=title,
            url=url,
            engagement=0,
            snippet="",
            metadata={"country": country, "domain": domain, "language": language},
        )
    except (KeyError, ValueError, TypeError) as exc:
        log.warning("gdelt.parse_error", error=str(exc))
        return None
