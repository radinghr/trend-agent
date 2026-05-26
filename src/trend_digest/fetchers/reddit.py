"""Reddit fetcher using asyncpraw."""

from typing import Any

import asyncpraw
import structlog

from trend_digest.config import Settings
from trend_digest.fetchers.base import Fetcher
from trend_digest.models import TrendItem

log = structlog.get_logger(__name__)

_SNIPPET_MAX = 500
_MAX_RETRIES = 1


class RedditFetcher(Fetcher):
    def __init__(self, settings: Settings) -> None:
        # Credentials are guaranteed non-None when enable_reddit=True (validated in Settings)
        if not settings.reddit_client_id or not settings.reddit_client_secret or not settings.reddit_user_agent:
            raise ValueError("Reddit credentials are required for RedditFetcher")
        self._client_id: str = settings.reddit_client_id
        self._client_secret: str = settings.reddit_client_secret
        self._user_agent: str = settings.reddit_user_agent
        self._subreddits: list[str] = settings.subreddit_list
        self._posts_per_sub: int = settings.reddit_posts_per_sub
        self._time_filter: str = settings.reddit_time_filter

    async def fetch(self) -> list[TrendItem]:
        for attempt in range(_MAX_RETRIES + 1):
            try:
                return await self._fetch_once()
            except Exception as exc:
                if attempt < _MAX_RETRIES:
                    log.warning("reddit.fetch_retry", attempt=attempt + 1, error=str(exc))
                else:
                    log.error("reddit.fetch_failed", error=str(exc))
                    return []
        return []

    async def _fetch_once(self) -> list[TrendItem]:
        reddit = asyncpraw.Reddit(
            client_id=self._client_id,
            client_secret=self._client_secret,
            user_agent=self._user_agent,
        )

        items: list[TrendItem] = []
        try:
            for sub_name in self._subreddits:
                sub_items = await self._fetch_subreddit(reddit, sub_name)
                items.extend(sub_items)
        finally:
            await reddit.close()

        log.info("reddit.fetched", count=len(items), subreddits=len(self._subreddits))
        return items

    async def _fetch_subreddit(self, reddit: asyncpraw.Reddit, sub_name: str) -> list[TrendItem]:
        items: list[TrendItem] = []
        try:
            subreddit = await reddit.subreddit(sub_name)
            async for post in subreddit.top(time_filter=self._time_filter, limit=self._posts_per_sub):
                if getattr(post, "stickied", False):
                    continue
                item = _parse_post(post)
                if item:
                    items.append(item)
        except Exception as exc:
            log.warning("reddit.subreddit_error", subreddit=sub_name, error=str(exc))
        return items


def _parse_post(post: Any) -> TrendItem | None:
    try:
        title: str = post.title or ""
        selftext: str = (post.selftext or "")[:_SNIPPET_MAX]
        snippet = selftext if selftext.strip() else title[:_SNIPPET_MAX]
        url: str = post.url or ""
        score: int = int(post.score or 0)
        subreddit_name: str = str(post.subreddit)
        num_comments: int = int(getattr(post, "num_comments", 0))

        return TrendItem(
            source="reddit",
            title=title,
            url=url,
            engagement=score,
            snippet=snippet,
            metadata={"subreddit": subreddit_name, "num_comments": num_comments},
        )
    except (AttributeError, ValueError, TypeError) as exc:
        log.warning("reddit.parse_error", error=str(exc))
        return None
