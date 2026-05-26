"""Pydantic data models for trend-digest."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class TrendItem(BaseModel):
    source: Literal["youtube", "gdelt", "google_trends", "reddit"]
    title: str
    url: str
    engagement: int
    snippet: str = Field(description="Description/selftext truncated to ~500 chars")
    metadata: dict[str, Any] = Field(default_factory=dict)


class TrendingTopic(BaseModel):
    rank: int = Field(ge=1, le=15)
    title: str = Field(max_length=60)
    description: str
    sources: list[str]


class Digest(BaseModel):
    generated_at: datetime
    region: str
    topics: list[TrendingTopic] = Field(min_length=15, max_length=15)
