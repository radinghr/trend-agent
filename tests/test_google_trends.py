"""Tests for the Google Trends RSS fetcher."""

from unittest.mock import patch

import httpx
import pytest
import respx

from tests.conftest import make_settings
from trend_digest.fetchers.google_trends import GoogleTrendsFetcher, _parse_rss, _parse_traffic

_RSS_URL = "https://trends.google.com/trending/rss"


def _gt_fetcher(region: str = "DE") -> GoogleTrendsFetcher:
    return GoogleTrendsFetcher(
        make_settings(enable_google_trends=True, region_code=region, google_trends_max_terms=5)
    )


def _make_rss(terms: list[tuple[str, str]]) -> str:
    """Build minimal RSS XML with (title, approx_traffic) pairs."""
    items = ""
    for title, traffic in terms:
        escaped = title.replace("&", "&amp;").replace("<", "&lt;")
        items += f"""    <item>
      <title>{escaped}</title>
      <link>https://trends.google.com/trending/explore?q={title.replace(" ", "+")}</link>
      <ht:approx_traffic>{traffic}</ht:approx_traffic>
    </item>\n"""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:ht="https://trends.google.com/trending/rss">
  <channel>
    <title>Trending Searches</title>
{items}  </channel>
</rss>"""


class TestParseTraffic:
    def test_plain_number(self) -> None:
        assert _parse_traffic("50000") == 50000

    def test_with_commas_and_plus(self) -> None:
        assert _parse_traffic("200,000+") == 200000

    def test_k_suffix(self) -> None:
        assert _parse_traffic("50K+") == 50000

    def test_m_suffix(self) -> None:
        assert _parse_traffic("2M+") == 2_000_000

    def test_invalid_returns_zero(self) -> None:
        assert _parse_traffic("N/A") == 0


class TestParseRss:
    def test_parses_items(self) -> None:
        xml = _make_rss([("Bayern München", "100,000+"), ("Bundesliga", "50,000+")])
        items = _parse_rss(xml, "DE", max_terms=10)
        assert len(items) == 2
        assert items[0].title == "Bayern München"
        assert items[0].engagement == 100000

    def test_respects_max_terms(self) -> None:
        xml = _make_rss([("A", "10"), ("B", "9"), ("C", "8"), ("D", "7")])
        items = _parse_rss(xml, "DE", max_terms=2)
        assert len(items) == 2

    def test_handles_malformed_xml(self) -> None:
        items = _parse_rss("<not valid xml<<", "DE", max_terms=10)
        assert items == []

    def test_skips_items_with_empty_title(self) -> None:
        xml = _make_rss([("", "100"), ("ValidTopic", "50")])
        items = _parse_rss(xml, "DE", max_terms=10)
        assert len(items) == 1
        assert items[0].title == "ValidTopic"

    def test_sets_country_in_metadata(self) -> None:
        xml = _make_rss([("Trend", "10,000+")])
        items = _parse_rss(xml, "AT", max_terms=10)
        assert items[0].metadata["country"] == "AT"


@pytest.mark.asyncio
async def test_rank_based_engagement() -> None:
    """Higher-traffic trends get higher engagement values."""
    fetcher = _gt_fetcher()
    xml = _make_rss([
        ("TopTrend", "200,000+"),
        ("SecondTrend", "100,000+"),
        ("ThirdTrend", "50,000+"),
    ])

    with respx.mock:
        respx.get(_RSS_URL).mock(return_value=httpx.Response(200, text=xml))
        items = await fetcher._fetch_country_once("DE")

    assert items[0].title == "TopTrend"
    assert items[0].engagement > items[1].engagement
    assert items[1].engagement > items[2].engagement


@pytest.mark.asyncio
async def test_handles_rate_limiting_gracefully() -> None:
    """HTTP errors return empty list without raising."""
    fetcher = _gt_fetcher()

    with respx.mock:
        respx.get(_RSS_URL).mock(return_value=httpx.Response(429))
        items = await fetcher._fetch_country("DE")

    assert items == []


@pytest.mark.asyncio
async def test_dach_fetches_all_three_countries() -> None:
    """DACH mode queries DE, AT, CH separately."""
    fetcher = _gt_fetcher(region="DACH")
    call_countries: list[str] = []

    async def mock_fetch(country: str) -> list:
        call_countries.append(country)
        return []

    with patch.object(fetcher, "_fetch_country_once", side_effect=mock_fetch):
        await fetcher.fetch()

    assert set(call_countries) == {"DE", "AT", "CH"}


@pytest.mark.asyncio
async def test_deduplicates_by_title_and_country() -> None:
    """Same term for the same country appears only once."""
    fetcher = _gt_fetcher(region="DE")

    async def mock_fetch(country: str) -> list:
        from trend_digest.models import TrendItem

        item = TrendItem(
            source="google_trends",
            title="Trend",
            url="https://trends.google.com/trending/explore?q=Trend",
            engagement=10_000,
            snippet="",
            metadata={"country": country, "rank": 1, "approx_traffic": "10,000+"},
        )
        return [item, item]

    with patch.object(fetcher, "_fetch_country", side_effect=mock_fetch):
        items = await fetcher.fetch()

    assert len(items) == 1
    assert items[0].title == "Trend"
