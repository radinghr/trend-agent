"""Application configuration loaded from environment variables."""

from typing import Self

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── Source toggles ──────────────────────────────────────────────────────
    enable_youtube: bool = Field(default=True)
    enable_gdelt: bool = Field(default=True)
    enable_google_trends: bool = Field(default=True)
    enable_reddit: bool = Field(default=False)

    # ── Region ──────────────────────────────────────────────────────────────
    # Use "DACH" for Germany+Austria+Switzerland, or any ISO 3166-1 alpha-2 code.
    region_code: str = Field(default="DACH")

    # ── YouTube (required when enable_youtube=True) ─────────────────────────
    youtube_api_key: str | None = Field(default=None)
    youtube_max_results: int = Field(default=25)

    # ── Digest window ───────────────────────────────────────────────────────
    # How many days of historical data to fetch and analyse.
    # Drives gdelt_timespan and reddit_time_filter automatically.
    lookback_days: int = Field(default=7, ge=1)

    # ── GDELT (no credentials needed) ───────────────────────────────────────
    gdelt_max_records: int = Field(default=75)

    # ── Google Trends (no credentials needed) ───────────────────────────────
    google_trends_max_terms: int = Field(default=20)
    google_trends_language: str = Field(default="de-DE")
    google_trends_timezone_offset: int = Field(default=-60)

    # ── Reddit (required when enable_reddit=True) ───────────────────────────
    reddit_client_id: str | None = Field(default=None)
    reddit_client_secret: str | None = Field(default=None)
    reddit_user_agent: str | None = Field(default=None)
    reddit_subreddits: str = Field(
        default="de,Austria,Switzerland,germany,wien,Finanzen,Nachrichten,europe,worldnews"
    )
    reddit_posts_per_sub: int = Field(default=25)

    # ── Anthropic (always required) ─────────────────────────────────────────
    anthropic_api_key: str = Field(...)
    anthropic_model: str = Field(default="claude-opus-4-7")
    anthropic_budget_usd: float = Field(default=1.0, gt=0)

    # ── Telegram (always required) ──────────────────────────────────────────
    telegram_bot_token: str = Field(...)
    telegram_channel_id: str = Field(...)

    @field_validator("youtube_api_key", "reddit_client_id", "reddit_client_secret", "reddit_user_agent", mode="before")
    @classmethod
    def empty_str_to_none(cls, v: object) -> object:
        if v == "":
            return None
        return v

    @model_validator(mode="after")
    def validate_source_credentials(self) -> Self:
        if self.enable_youtube and not self.youtube_api_key:
            raise ValueError("ENABLE_YOUTUBE=true but YOUTUBE_API_KEY is not set")
        if self.enable_reddit:
            missing = [
                name
                for name, val in [
                    ("REDDIT_CLIENT_ID", self.reddit_client_id),
                    ("REDDIT_CLIENT_SECRET", self.reddit_client_secret),
                    ("REDDIT_USER_AGENT", self.reddit_user_agent),
                ]
                if not val
            ]
            if missing:
                raise ValueError(
                    f"ENABLE_REDDIT=true but missing credentials: {', '.join(missing)}"
                )
        return self

    @property
    def region_countries(self) -> list[str]:
        """Returns ['DE', 'AT', 'CH'] for DACH, or [code] for a single country."""
        if self.region_code.upper() == "DACH":
            return ["DE", "AT", "CH"]
        return [self.region_code.upper()]

    @property
    def region_label(self) -> str:
        """Returns 'DACH' or the uppercased ISO code for display (e.g. in Telegram header)."""
        if self.region_code.upper() == "DACH":
            return "DACH"
        return self.region_code.upper()

    @property
    def subreddit_list(self) -> list[str]:
        return [s.strip() for s in self.reddit_subreddits.split(",") if s.strip()]

    @property
    def gdelt_timespan(self) -> str:
        """GDELT API timespan string derived from lookback_days (e.g. '7d')."""
        return f"{self.lookback_days}d"

    @property
    def reddit_time_filter(self) -> str:
        """Reddit top-posts time filter mapped from lookback_days."""
        if self.lookback_days <= 1:
            return "day"
        if self.lookback_days <= 7:
            return "week"
        if self.lookback_days <= 30:
            return "month"
        if self.lookback_days <= 365:
            return "year"
        return "all"


def load_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
