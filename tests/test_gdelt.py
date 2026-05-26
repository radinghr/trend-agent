"""Tests for the GDELT fetcher."""

from unittest.mock import AsyncMock, patch

import httpx
import pytest
import respx

from tests.conftest import make_settings
from trend_digest.fetchers.gdelt import GDELTFetcher

_GDELT_URL = "https://api.gdeltproject.org/api/v2/doc/doc"

SAMPLE_RESPONSE = {
    "articles": [
        {
            "url": "https://www.spiegel.de/politik/article1.html",
            "title": "Bundestagswahl: Neue Umfragen zeigen Verschiebungen",
            "domain": "spiegel.de",
            "language": "German",
            "sourcecountry": "Germany",
        },
        {
            "url": "https://www.derstandard.at/article2.html",
            "title": "Österreich diskutiert neues Klimapaket",
            "domain": "derstandard.at",
            "language": "German",
            "sourcecountry": "Austria",
        },
    ],
    "totalresults": 2,
}


def _gdelt_fetcher(region: str = "DE") -> GDELTFetcher:
    return GDELTFetcher(make_settings(enable_gdelt=True, region_code=region))


@pytest.mark.asyncio
async def test_parses_sample_response() -> None:
    with respx.mock:
        respx.get(_GDELT_URL).mock(return_value=httpx.Response(200, json=SAMPLE_RESPONSE))
        items = await _gdelt_fetcher().fetch()

    assert len(items) == 2
    assert items[0].source == "gdelt"
    assert items[0].title == "Bundestagswahl: Neue Umfragen zeigen Verschiebungen"
    assert items[0].url == "https://www.spiegel.de/politik/article1.html"
    assert items[0].engagement == 0
    assert items[0].metadata["country"] == "DE"
    assert items[0].metadata["domain"] == "spiegel.de"


@pytest.mark.asyncio
async def test_handles_malformed_json() -> None:
    with respx.mock:
        respx.get(_GDELT_URL).mock(
            return_value=httpx.Response(200, content=b"not valid json {{{")
        )
        items = await _gdelt_fetcher().fetch()

    assert items == []


@pytest.mark.asyncio
async def test_handles_missing_articles_key() -> None:
    with respx.mock:
        respx.get(_GDELT_URL).mock(return_value=httpx.Response(200, json={"totalresults": 0}))
        items = await _gdelt_fetcher().fetch()

    assert items == []


@pytest.mark.asyncio
async def test_returns_empty_on_network_failure() -> None:
    with respx.mock, patch("asyncio.sleep", new_callable=AsyncMock):
        respx.get(_GDELT_URL).mock(side_effect=httpx.ConnectError("timeout"))
        items = await _gdelt_fetcher().fetch()

    assert items == []


@pytest.mark.asyncio
async def test_dach_adds_german_language_filter() -> None:
    """DACH mode should include sourcelang:german in the query for DE/AT/CH."""
    captured_params: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_params.append(dict(request.url.params))
        return httpx.Response(200, json={"articles": []})

    with respx.mock:
        respx.get(_GDELT_URL).mock(side_effect=handler)
        await _gdelt_fetcher(region="DACH").fetch()

    assert len(captured_params) == 3
    for params in captured_params:
        query = params.get("query", "")
        assert "sourcelang:german" in query


@pytest.mark.asyncio
async def test_single_country_no_language_filter() -> None:
    """Non-DACH single country should NOT add a language filter."""
    captured_params: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_params.append(dict(request.url.params))
        return httpx.Response(200, json={"articles": []})

    with respx.mock:
        respx.get(_GDELT_URL).mock(side_effect=handler)
        await _gdelt_fetcher(region="US").fetch()

    assert len(captured_params) == 1
    query = captured_params[0].get("query", "")
    assert "sourcelang" not in query
    assert "sourcecountry:US" in query


@pytest.mark.asyncio
async def test_deduplicates_by_url() -> None:
    """Same URL returned for multiple countries should appear only once."""
    duplicate_response = {
        "articles": [
            {
                "url": "https://www.bbc.com/shared-article",
                "title": "Shared article",
                "domain": "bbc.com",
                "language": "German",
            }
        ]
    }
    with respx.mock:
        respx.get(_GDELT_URL).mock(return_value=httpx.Response(200, json=duplicate_response))
        items = await _gdelt_fetcher(region="DACH").fetch()

    assert len(items) == 1


@pytest.mark.asyncio
async def test_uses_lookback_days_for_timespan() -> None:
    """GDELTFetcher should send the timespan derived from lookback_days to the API."""
    captured_params: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_params.append(dict(request.url.params))
        return httpx.Response(200, json={"articles": []})

    fetcher = GDELTFetcher(make_settings(enable_gdelt=True, region_code="DE", lookback_days=14))
    with respx.mock:
        respx.get(_GDELT_URL).mock(side_effect=handler)
        await fetcher.fetch()

    assert len(captured_params) == 1
    assert captured_params[0]["timespan"] == "14d"


@pytest.mark.asyncio
async def test_default_lookback_produces_7d_timespan() -> None:
    """Default lookback_days=7 should produce timespan '7d'."""
    captured_params: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_params.append(dict(request.url.params))
        return httpx.Response(200, json={"articles": []})

    with respx.mock:
        respx.get(_GDELT_URL).mock(side_effect=handler)
        await _gdelt_fetcher().fetch()

    assert captured_params[0]["timespan"] == "7d"
