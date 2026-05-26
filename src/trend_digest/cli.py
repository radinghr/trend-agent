"""Click CLI entry point for trend-digest."""

import asyncio
import json
import sys
from pathlib import Path

import click
import structlog

from trend_digest.config import Settings, load_settings
from trend_digest.models import TrendItem
from trend_digest.pipeline import ConfigError, build_fetchers, fetch_only, run_pipeline
from trend_digest.telegram import TelegramPublisher

log = structlog.get_logger(__name__)


def _configure_logging() -> None:
    structlog.configure(
        processors=[
            structlog.stdlib.add_log_level,
            structlog.stdlib.add_logger_name,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.stdlib.BoundLogger,
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
    )


@click.group(invoke_without_command=True)
@click.pass_context
@click.option("--region", default=None, help="Override REGION_CODE env var")
def main(ctx: click.Context, region: str | None) -> None:
    """trend-digest: Daily trending topics digest."""
    _configure_logging()
    if ctx.invoked_subcommand is None:
        ctx.invoke(run, region=region)


@main.command()
@click.option("--region", default=None, help="Override REGION_CODE env var")
def run(region: str | None) -> None:
    """Fetch, analyze, and post the daily digest (default command)."""
    settings = _load_with_region_override(region)
    try:
        asyncio.run(run_pipeline(settings))
    except (ConfigError, RuntimeError) as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)
    except Exception as exc:
        log.error("run.failed", error=str(exc))
        sys.exit(1)


@main.command("fetch-only")
@click.option("--region", default=None, help="Override REGION_CODE env var")
def fetch_only_cmd(region: str | None) -> None:
    """Fetch raw items and print as JSON (no analysis, no posting)."""
    settings = _load_with_region_override(region)
    try:
        items: list[TrendItem] = asyncio.run(fetch_only(settings))
    except ConfigError as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)
    click.echo(json.dumps([item.model_dump() for item in items], indent=2, default=str))


@main.command("analyze-only")
@click.option("--input", "input_file", required=True, help="JSON file with TrendItems")
@click.option("--region", default=None, help="Override REGION_CODE env var")
def analyze_only_cmd(input_file: str, region: str | None) -> None:
    """Read items from a JSON file, analyze, and print digest as JSON."""
    from trend_digest.analyzer import Analyzer

    settings = _load_with_region_override(region)
    raw = Path(input_file).read_text(encoding="utf-8")
    data = json.loads(raw)
    items = [TrendItem.model_validate(d) for d in data]

    analyzer = Analyzer(api_key=settings.anthropic_api_key, model=settings.anthropic_model)
    digest = analyzer.analyze(items, region=settings.region_label)
    click.echo(digest.model_dump_json(indent=2))


@main.command("test-telegram")
@click.option("--region", default=None, help="Override REGION_CODE env var")
def test_telegram_cmd(region: str | None) -> None:
    """Send a test message to verify Telegram configuration."""
    settings = _load_with_region_override(region)
    publisher = TelegramPublisher(
        bot_token=settings.telegram_bot_token,
        channel_id=settings.telegram_channel_id,
    )
    try:
        asyncio.run(publisher.send_test_message())
        click.echo("Test message sent successfully.")
    except Exception as exc:
        log.error("test_telegram.failed", error=str(exc))
        sys.exit(1)


@main.command("list-sources")
def list_sources_cmd() -> None:
    """Print which sources are currently enabled and their configured parameters."""
    settings = load_settings()

    click.echo(f"Region:  {settings.region_label}  (countries: {', '.join(settings.region_countries)})")
    click.echo("")

    rows = [
        ("YouTube", settings.enable_youtube, f"max_results={settings.youtube_max_results}, api_key={'set' if settings.youtube_api_key else 'NOT SET'}"),
        ("GDELT", settings.enable_gdelt, f"max_records={settings.gdelt_max_records}, timespan={settings.gdelt_timespan}"),
        ("Google Trends", settings.enable_google_trends, f"max_terms={settings.google_trends_max_terms}, lang={settings.google_trends_language}"),
        ("Reddit", settings.enable_reddit, f"subreddits={len(settings.subreddit_list)}, posts_per_sub={settings.reddit_posts_per_sub}"),
    ]

    for name, enabled, params in rows:
        status = "ENABLED " if enabled else "disabled"
        click.echo(f"  [{status}] {name:<16} {params}")

    click.echo("")
    try:
        active = build_fetchers(settings)
        click.echo(f"Active fetchers: {len(active)}")
    except ConfigError as exc:
        click.echo(f"WARNING: {exc}", err=True)


def _load_with_region_override(region: str | None) -> Settings:
    settings = load_settings()
    if region:
        return settings.model_copy(update={"region_code": region})
    return settings
