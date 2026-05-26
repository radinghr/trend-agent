"""Pytest configuration and shared fixtures."""

import os

# aiohttp (used by asyncpraw) crashes at import time on Windows when SSLKEYLOGFILE
# points to a path it cannot create (e.g. a sandboxed virtual device path).
# Clear it here before any test module is imported.
os.environ.pop("SSLKEYLOGFILE", None)

from trend_digest.config import Settings


def make_settings(**overrides: object) -> Settings:
    """Create a minimal Settings with all required fields, applying any overrides."""
    defaults: dict[str, object] = {
        "enable_youtube": False,
        "enable_gdelt": False,
        "enable_google_trends": False,
        "enable_reddit": False,
        "region_code": "US",
        "youtube_api_key": None,
        "reddit_client_id": None,
        "reddit_client_secret": None,
        "reddit_user_agent": None,
        "anthropic_api_key": "test-anth-key",
        "telegram_bot_token": "999:test",
        "telegram_channel_id": "@testchan",
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]
