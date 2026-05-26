"""Anthropic Claude analyzer — synthesizes TrendItems into a Digest."""

import json
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

import anthropic
import structlog
from pydantic import ValidationError

from trend_digest.models import Digest, TrendingTopic, TrendItem

log = structlog.get_logger(__name__)

_MAX_INPUT_CHARS = 80_000
_MAX_OUTPUT_TOKENS = 2048
_SNIPPET_MAX_CHARS = 150

# Pricing per million tokens (input_price, output_price) keyed by model prefix
_MODEL_PRICING: dict[str, tuple[float, float]] = {
    "claude-haiku-4-5": (0.80, 4.00),
    "claude-haiku-3": (0.25, 1.25),
    "claude-sonnet-4-6": (3.00, 15.00),
    "claude-sonnet-3": (3.00, 15.00),
    "claude-opus-4-7": (15.00, 75.00),
    "claude-opus-4": (15.00, 75.00),
}

_SOURCE_LABELS: dict[str, str] = {
    "youtube": "YouTube",
    "gdelt": "GDELT News",
    "google_trends": "Google Trends",
    "reddit": "Reddit",
}

_SYSTEM_PROMPT_TEMPLATE = """\
You are a trend analyst for the {region} region. Active sources: {sources}.
Data covers the past {lookback_days} day(s).

Task: identify exactly 15 distinct trending topics ranked by cross-platform significance.
- Cluster overlapping items across sources; prioritize multi-source signals.
- No duplicates or near-duplicates; merge related items.
- Each title: max 60 chars. Each description: 2-3 sentences.
- sources field: only list which of {source_values} actually contributed.

Return ONLY a raw JSON object — no markdown, no explanation:
{{"generated_at":"<ISO 8601>","region":"{region}","topics":[{{"rank":<1-15>,"title":"<≤60 chars>","description":"<2-3 sentences>","sources":<list from {source_values}>}}]}}

The topics array must have exactly 15 entries.\
"""


def _build_system_prompt(active_sources: Sequence[str], region: str, lookback_days: int) -> str:
    source_values = json.dumps(list(active_sources))
    return _SYSTEM_PROMPT_TEMPLATE.format(
        region=region,
        sources=", ".join(active_sources),
        source_values=source_values,
        lookback_days=lookback_days,
    )


def _build_user_prompt(items: list[TrendItem], region: str, now: datetime, lookback_days: int = 7) -> str:
    by_source: dict[str, list[TrendItem]] = {}
    for item in items:
        by_source.setdefault(item.source, []).append(item)

    def format_group(source: str, source_items: list[TrendItem]) -> str:
        label = _SOURCE_LABELS.get(source, source)
        lines = [f"\n## {label}"]
        for idx, item in enumerate(source_items, 1):
            snippet = item.snippet[:_SNIPPET_MAX_CHARS].replace("\n", " ")
            lines.append(f"{idx}. [{item.engagement:,}] {item.title} — {snippet}")
        return "\n".join(lines)

    start = now - timedelta(days=lookback_days)
    header = f"Region: {region} | Period: {start.strftime('%Y-%m-%d')} to {now.strftime('%Y-%m-%d')} ({lookback_days} days)\n"
    sections = "".join(
        format_group(src, src_items) for src, src_items in sorted(by_source.items())
    )
    content = header + sections

    if len(content) > _MAX_INPUT_CHARS:
        sorted_items = sorted(items, key=lambda x: x.engagement, reverse=True)
        trimmed = sorted_items[: len(sorted_items) // 2]
        trimmed_by_source: dict[str, list[TrendItem]] = {}
        for item in trimmed:
            trimmed_by_source.setdefault(item.source, []).append(item)
        sections = "".join(
            format_group(src, src_items)
            for src, src_items in sorted(trimmed_by_source.items())
        )
        content = (
            header
            + f"[Truncated to top {len(trimmed)} items by engagement]\n"
            + sections
        )

    return content


def _strip_code_fence(raw: str) -> str:
    stripped = raw.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        # drop opening fence line and closing fence (if present)
        inner = lines[1:]
        if inner and inner[-1].strip() == "```":
            inner = inner[:-1]
        return "\n".join(inner).strip()
    return stripped


def _parse_digest_json(raw: str, region: str, now: datetime) -> Digest:
    data = json.loads(_strip_code_fence(raw))
    data["generated_at"] = now.isoformat()
    data["region"] = region
    return Digest.model_validate(data)


def _model_price(model: str) -> tuple[float, float]:
    """Return (input_price, output_price) per million tokens for the given model."""
    for prefix, price in _MODEL_PRICING.items():
        if model.startswith(prefix):
            return price
    return (15.00, 75.00)  # conservative fallback for unknown models


def _estimate_cost_usd(input_tokens: int, output_tokens: int, model: str) -> float:
    in_price, out_price = _model_price(model)
    return (input_tokens * in_price + output_tokens * out_price) / 1_000_000


def _cached_system(text: str) -> list[dict[str, object]]:
    return [{"type": "text", "text": text, "cache_control": {"type": "ephemeral"}}]


class BudgetExceededError(Exception):
    """Raised when the estimated API call cost exceeds the configured budget."""


class Analyzer:
    def __init__(self, api_key: str, model: str, budget_usd: float = 1.0) -> None:
        self._client = anthropic.Anthropic(api_key=api_key)
        self._model = model
        self._budget_usd = budget_usd

    def _check_budget(
        self,
        system_prompt: str,
        messages: list[dict[str, object]],
        label: str = "call",
    ) -> int:
        count = self._client.messages.count_tokens(
            model=self._model,
            system=system_prompt,
            messages=messages,  # type: ignore[arg-type]
        )
        input_tokens = count.input_tokens
        estimated = _estimate_cost_usd(input_tokens, _MAX_OUTPUT_TOKENS, self._model)
        log.info(
            "analyzer.budget_check",
            label=label,
            input_tokens=input_tokens,
            estimated_usd=round(estimated, 4),
            budget_usd=self._budget_usd,
        )
        if estimated > self._budget_usd:
            raise BudgetExceededError(
                f"Estimated cost ${estimated:.4f} exceeds budget ${self._budget_usd:.2f} "
                f"({input_tokens:,} input + {_MAX_OUTPUT_TOKENS} max output tokens, model={self._model})"
            )
        return input_tokens

    def _log_usage(self, usage: object) -> None:
        in_tok = getattr(usage, "input_tokens", 0)
        out_tok = getattr(usage, "output_tokens", 0)
        cache_read = getattr(usage, "cache_read_input_tokens", 0)
        cache_write = getattr(usage, "cache_creation_input_tokens", 0)
        actual_cost = _estimate_cost_usd(in_tok, out_tok, self._model)
        log.info(
            "analyzer.api_usage",
            input_tokens=in_tok,
            output_tokens=out_tok,
            cache_read_tokens=cache_read,
            cache_write_tokens=cache_write,
            actual_cost_usd=round(actual_cost, 4),
        )

    def analyze(self, items: list[TrendItem], region: str, lookback_days: int = 7) -> Digest:
        now = datetime.now(UTC)
        active_sources = sorted({item.source for item in items})
        system_prompt = _build_system_prompt(active_sources, region, lookback_days)
        user_prompt = _build_user_prompt(items, region, now, lookback_days)
        user_messages: list[dict[str, object]] = [{"role": "user", "content": user_prompt}]

        log.info(
            "analyzer.starting",
            model=self._model,
            items=len(items),
            sources=active_sources,
            budget_usd=self._budget_usd,
        )

        self._check_budget(system_prompt, user_messages)
        raw = self._call_api(system_prompt, user_messages)

        try:
            digest = _parse_digest_json(raw, region, now)
        except (json.JSONDecodeError, ValidationError, KeyError) as exc:
            log.warning("analyzer.parse_failed_retrying", error=str(exc))
            raw = self._retry_call(system_prompt, user_messages, raw)
            digest = _parse_digest_json(raw, region, now)

        log.info("analyzer.complete", topics=len(digest.topics))
        return digest

    def _call_api(
        self, system_prompt: str, messages: list[dict[str, object]]
    ) -> str:
        message = self._client.messages.create(
            model=self._model,
            max_tokens=_MAX_OUTPUT_TOKENS,
            system=_cached_system(system_prompt),  # type: ignore[arg-type]
            messages=messages,  # type: ignore[arg-type]
        )
        self._log_usage(message.usage)
        return message.content[0].text  # type: ignore[union-attr]

    def _retry_call(
        self,
        system_prompt: str,
        original_messages: list[dict[str, object]],
        bad_response: str,
    ) -> str:
        # Re-use the original conversation; appending the bad response as the
        # assistant turn and asking for a correction avoids re-sending the full
        # user prompt, saving its tokens entirely.
        retry_messages: list[dict[str, object]] = [
            *original_messages,
            {"role": "assistant", "content": bad_response},
            {
                "role": "user",
                "content": (
                    "Your response was not valid JSON or did not match the required schema. "
                    "Return ONLY the corrected raw JSON object — no markdown, no explanation."
                ),
            },
        ]
        self._check_budget(system_prompt, retry_messages, label="retry")
        message = self._client.messages.create(
            model=self._model,
            max_tokens=_MAX_OUTPUT_TOKENS,
            system=_cached_system(system_prompt),  # type: ignore[arg-type]
            messages=retry_messages,  # type: ignore[arg-type]
        )
        self._log_usage(message.usage)
        return message.content[0].text  # type: ignore[union-attr]


__all__ = ["Analyzer", "BudgetExceededError", "Digest", "TrendingTopic"]
