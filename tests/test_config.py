"""Tests for Settings configuration and region helpers."""

import pytest
from pydantic import ValidationError

from tests.conftest import make_settings
from trend_digest.config import Settings


class TestRegionCountries:
    def test_dach_returns_three_countries(self) -> None:
        s = make_settings(region_code="DACH")
        assert s.region_countries == ["DE", "AT", "CH"]

    def test_dach_lowercase(self) -> None:
        s = make_settings(region_code="dach")
        assert s.region_countries == ["DE", "AT", "CH"]

    def test_single_country(self) -> None:
        s = make_settings(region_code="DE")
        assert s.region_countries == ["DE"]

    def test_single_country_lowercase_normalized(self) -> None:
        s = make_settings(region_code="us")
        assert s.region_countries == ["US"]

    def test_region_label_dach(self) -> None:
        s = make_settings(region_code="DACH")
        assert s.region_label == "DACH"

    def test_region_label_single(self) -> None:
        s = make_settings(region_code="DE")
        assert s.region_label == "DE"

    def test_region_label_lowercase_normalized(self) -> None:
        s = make_settings(region_code="at")
        assert s.region_label == "AT"


class TestSourceToggles:
    def test_default_toggles(self) -> None:
        # Defaults: youtube=True, gdelt=True, google_trends=True, reddit=False
        # But we need youtube_api_key set if enable_youtube=True
        s = Settings(
            enable_youtube=False,
            enable_gdelt=True,
            enable_google_trends=True,
            enable_reddit=False,
            anthropic_api_key="x",
            telegram_bot_token="x",
            telegram_channel_id="x",
        )
        assert s.enable_gdelt is True
        assert s.enable_google_trends is True
        assert s.enable_reddit is False

    def test_youtube_requires_api_key_when_enabled(self) -> None:
        with pytest.raises(ValidationError, match="YOUTUBE_API_KEY"):
            make_settings(enable_youtube=True, youtube_api_key=None)

    def test_youtube_succeeds_with_api_key(self) -> None:
        s = make_settings(enable_youtube=True, youtube_api_key="yt-key")
        assert s.youtube_api_key == "yt-key"

    def test_reddit_requires_credentials_when_enabled(self) -> None:
        with pytest.raises(ValidationError, match="REDDIT_CLIENT_ID"):
            make_settings(enable_reddit=True)

    def test_reddit_requires_all_three_credentials(self) -> None:
        with pytest.raises(ValidationError, match="missing credentials"):
            make_settings(
                enable_reddit=True,
                reddit_client_id="cid",
                reddit_client_secret="csec",
                # missing reddit_user_agent
            )

    def test_reddit_disabled_missing_creds_ok(self) -> None:
        s = make_settings(enable_reddit=False)
        assert s.reddit_client_id is None

    def test_reddit_enabled_with_all_creds(self) -> None:
        s = make_settings(
            enable_reddit=True,
            reddit_client_id="cid",
            reddit_client_secret="csec",
            reddit_user_agent="agent",
        )
        assert s.enable_reddit is True


class TestSubredditList:
    def test_parses_comma_separated(self) -> None:
        s = make_settings(reddit_subreddits="de,Austria,germany")
        assert s.subreddit_list == ["de", "Austria", "germany"]

    def test_strips_whitespace(self) -> None:
        s = make_settings(reddit_subreddits=" de , Austria ")
        assert s.subreddit_list == ["de", "Austria"]


class TestLookbackDays:
    def test_default_is_7(self) -> None:
        s = make_settings()
        assert s.lookback_days == 7

    def test_custom_value(self) -> None:
        s = make_settings(lookback_days=14)
        assert s.lookback_days == 14

    def test_gdelt_timespan_uses_lookback_days(self) -> None:
        s = make_settings(lookback_days=14)
        assert s.gdelt_timespan == "14d"

    def test_gdelt_timespan_default(self) -> None:
        s = make_settings()
        assert s.gdelt_timespan == "7d"

    def test_reddit_time_filter_day(self) -> None:
        s = make_settings(lookback_days=1)
        assert s.reddit_time_filter == "day"

    def test_reddit_time_filter_week_at_boundary(self) -> None:
        s = make_settings(lookback_days=7)
        assert s.reddit_time_filter == "week"

    def test_reddit_time_filter_week_between(self) -> None:
        s = make_settings(lookback_days=3)
        assert s.reddit_time_filter == "week"

    def test_reddit_time_filter_month(self) -> None:
        s = make_settings(lookback_days=30)
        assert s.reddit_time_filter == "month"

    def test_reddit_time_filter_year(self) -> None:
        s = make_settings(lookback_days=365)
        assert s.reddit_time_filter == "year"

    def test_reddit_time_filter_all_beyond_year(self) -> None:
        s = make_settings(lookback_days=366)
        assert s.reddit_time_filter == "all"
