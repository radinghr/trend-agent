"""Tests for the Reddit fetcher."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from tests.conftest import make_settings
from trend_digest.fetchers.reddit import RedditFetcher


def _reddit_settings(**kwargs: object) -> object:
    return make_settings(
        enable_reddit=True,
        reddit_client_id="cid",
        reddit_client_secret="csec",
        reddit_user_agent="test-agent",
        reddit_subreddits="popular",
        reddit_posts_per_sub=10,
        **kwargs,
    )


def _make_post(
    title: str = "Test Post",
    score: int = 500,
    selftext: str = "",
    url: str = "https://reddit.com/r/test/1",
    stickied: bool = False,
    subreddit: str = "popular",
    num_comments: int = 42,
) -> MagicMock:
    post = MagicMock()
    post.title = title
    post.score = score
    post.selftext = selftext
    post.url = url
    post.stickied = stickied
    post.subreddit = subreddit
    post.num_comments = num_comments
    return post


async def _async_iter(items: list) -> object:  # type: ignore[return]
    for item in items:
        yield item


@pytest.fixture()
def fetcher() -> RedditFetcher:
    return RedditFetcher(_reddit_settings())  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_fetch_parses_posts(fetcher: RedditFetcher) -> None:
    posts = [_make_post(title="Hot topic", score=9999, subreddit="popular")]

    mock_subreddit = MagicMock()
    mock_subreddit.top = MagicMock(return_value=_async_iter(posts))

    mock_reddit = AsyncMock()
    mock_reddit.subreddit = AsyncMock(return_value=mock_subreddit)
    mock_reddit.close = AsyncMock()

    with patch("trend_digest.fetchers.reddit.asyncpraw.Reddit", return_value=mock_reddit):
        items = await fetcher.fetch()

    assert len(items) == 1
    assert items[0].source == "reddit"
    assert items[0].title == "Hot topic"
    assert items[0].engagement == 9999
    assert items[0].metadata["subreddit"] == "popular"


@pytest.mark.asyncio
async def test_skips_stickied_posts(fetcher: RedditFetcher) -> None:
    posts = [
        _make_post(title="Stickied mod post", stickied=True),
        _make_post(title="Normal post", stickied=False),
    ]

    mock_subreddit = MagicMock()
    mock_subreddit.top = MagicMock(return_value=_async_iter(posts))

    mock_reddit = AsyncMock()
    mock_reddit.subreddit = AsyncMock(return_value=mock_subreddit)
    mock_reddit.close = AsyncMock()

    with patch("trend_digest.fetchers.reddit.asyncpraw.Reddit", return_value=mock_reddit):
        items = await fetcher.fetch()

    assert len(items) == 1
    assert items[0].title == "Normal post"


@pytest.mark.asyncio
async def test_handles_auth_failure(fetcher: RedditFetcher) -> None:
    mock_reddit = AsyncMock()
    mock_reddit.subreddit = AsyncMock(side_effect=Exception("401 Unauthorized"))
    mock_reddit.close = AsyncMock()

    with patch("trend_digest.fetchers.reddit.asyncpraw.Reddit", return_value=mock_reddit):
        items = await fetcher.fetch()

    assert items == []


@pytest.mark.asyncio
async def test_uses_title_when_selftext_empty(fetcher: RedditFetcher) -> None:
    posts = [_make_post(title="Link post title", selftext="")]

    mock_subreddit = MagicMock()
    mock_subreddit.top = MagicMock(return_value=_async_iter(posts))

    mock_reddit = AsyncMock()
    mock_reddit.subreddit = AsyncMock(return_value=mock_subreddit)
    mock_reddit.close = AsyncMock()

    with patch("trend_digest.fetchers.reddit.asyncpraw.Reddit", return_value=mock_reddit):
        items = await fetcher.fetch()

    assert items[0].snippet == "Link post title"


def test_time_filter_day_for_lookback_1() -> None:
    """lookback_days=1 should produce time_filter='day'."""
    fetcher = RedditFetcher(_reddit_settings(lookback_days=1))  # type: ignore[arg-type]
    assert fetcher._time_filter == "day"


def test_time_filter_week_for_lookback_7() -> None:
    """lookback_days=7 (default) should produce time_filter='week'."""
    fetcher = RedditFetcher(_reddit_settings())  # type: ignore[arg-type]
    assert fetcher._time_filter == "week"


def test_time_filter_month_for_lookback_30() -> None:
    """lookback_days=30 should produce time_filter='month'."""
    fetcher = RedditFetcher(_reddit_settings(lookback_days=30))  # type: ignore[arg-type]
    assert fetcher._time_filter == "month"


@pytest.mark.asyncio
async def test_time_filter_passed_to_top_call() -> None:
    """The resolved time_filter should be forwarded to subreddit.top()."""
    fetcher = RedditFetcher(_reddit_settings(lookback_days=1))  # time_filter="day"

    captured_kwargs: list[dict] = []

    mock_subreddit = MagicMock()

    async def _top(**kwargs):  # type: ignore[no-untyped-def]
        captured_kwargs.append(kwargs)
        return
        yield  # make it an async generator

    mock_subreddit.top = _top

    mock_reddit = AsyncMock()
    mock_reddit.subreddit = AsyncMock(return_value=mock_subreddit)
    mock_reddit.close = AsyncMock()

    with patch("trend_digest.fetchers.reddit.asyncpraw.Reddit", return_value=mock_reddit):
        await fetcher.fetch()

    assert captured_kwargs[0]["time_filter"] == "day"
