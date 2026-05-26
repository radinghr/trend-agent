"""Abstract base class for all content fetchers."""

import abc

from trend_digest.models import TrendItem


class Fetcher(abc.ABC):
    @abc.abstractmethod
    async def fetch(self) -> list[TrendItem]:
        """Fetch trending items from the source.

        Must never raise — returns an empty list on failure and logs the error.
        """
