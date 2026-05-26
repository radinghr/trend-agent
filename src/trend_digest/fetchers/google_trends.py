"""Google Trends fetcher using the public RSS feed — no API key required."""

import asyncio
import urllib.parse
import xml.etree.ElementTree as ET

import httpx
import structlog

from trend_digest.config import Settings
from trend_digest.fetchers.base import Fetcher
from trend_digest.models import TrendItem

log = structlog.get_logger(__name__)

_RSS_URL = "https://trends.google.com/trending/rss"
_HT_NS = "https://trends.google.com/trending/rss"
_TIMEOUT = 20.0
_MAX_RETRIES = 1


class GoogleTrendsFetcher(Fetcher):
    def __init__(self, settings: Settings) -> None:
        self._countries: list[str] = settings.region_countries
        self._max_terms: int = settings.google_trends_max_terms
        self._language: str = settings.google_trends_language

    async def fetch(self) -> list[TrendItem]:
        country_results: list[list[TrendItem]] = list(
            await asyncio.gather(*[self._fetch_country(c) for c in self._countries])
        )
        seen: set[tuple[str, str]] = set()
        items: list[TrendItem] = []
        for batch in country_results:
            for item in batch:
                key = (item.title.lower(), str(item.metadata.get("country", "")))
                if key not in seen:
                    seen.add(key)
                    items.append(item)
        log.info("google_trends.fetch_complete", total=len(items), countries=self._countries)
        return items

    async def _fetch_country(self, country: str) -> list[TrendItem]:
        for attempt in range(_MAX_RETRIES + 1):
            try:
                return await self._fetch_country_once(country)
            except Exception as exc:
                if attempt < _MAX_RETRIES:
                    log.warning(
                        "google_trends.fetch_retry",
                        country=country,
                        attempt=attempt + 1,
                        error=str(exc),
                    )
                else:
                    log.warning("google_trends.fetch_failed", country=country, error=str(exc))
                    return []
        return []

    async def _fetch_country_once(self, country: str) -> list[TrendItem]:
        params = {"geo": country, "hl": self._language}
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            response = await client.get(_RSS_URL, params=params)
        response.raise_for_status()
        items = _parse_rss(response.text, country, self._max_terms)
        log.info("google_trends.fetched", count=len(items), country=country)
        return items


def _parse_rss(xml_text: str, country: str, max_terms: int) -> list[TrendItem]:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        log.warning("google_trends.parse_error", country=country, error=str(exc))
        return []

    ns = {"ht": _HT_NS}
    channel = root.find("channel")
    if channel is None:
        return []

    items: list[TrendItem] = []
    for rank, item_elem in enumerate(channel.findall("item")):
        if rank >= max_terms:
            break

        title_elem = item_elem.find("title")
        link_elem = item_elem.find("link")
        traffic_elem = item_elem.find("ht:approx_traffic", ns)

        title = (title_elem.text or "").strip() if title_elem is not None else ""
        link = (link_elem.text or "").strip() if link_elem is not None else ""
        traffic_str = (traffic_elem.text or "0").strip() if traffic_elem is not None else "0"

        if not title:
            continue

        # Google's RSS sometimes returns the feed URL itself as the item link.
        # Always construct a direct explore URL from the title.
        encoded = urllib.parse.quote_plus(title)
        if not link or "trending/rss" in link:
            link = f"https://trends.google.com/trending/explore?q={encoded}&geo={country}"

        items.append(
            TrendItem(
                source="google_trends",
                title=title,
                url=link,
                engagement=_parse_traffic(traffic_str),
                snippet="",
                metadata={"country": country, "rank": rank + 1, "approx_traffic": traffic_str},
            )
        )

    return items


def _parse_traffic(traffic_str: str) -> int:
    """Convert '200,000+' or '50K+' to an integer."""
    s = traffic_str.replace(",", "").replace("+", "").strip()
    if s.upper().endswith("K"):
        try:
            return int(float(s[:-1]) * 1_000)
        except ValueError:
            return 0
    if s.upper().endswith("M"):
        try:
            return int(float(s[:-1]) * 1_000_000)
        except ValueError:
            return 0
    try:
        return int(s)
    except ValueError:
        return 0
