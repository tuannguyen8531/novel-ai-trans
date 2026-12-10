"""Pure token-usage extraction and USD cost calculation helpers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class TokenUsage:
    """Normalized token counts reported by a single LLM response."""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int = 0
    reasoning_tokens: int = 0
    total_tokens: int = 0
    cache_write_tokens: int = 0


@dataclass(frozen=True)
class ModelPricing:
    """USD pricing per 1M tokens for a model."""

    input_per_million: float
    output_per_million: float
    cache_read_per_million: float | None = None
    cache_write_per_million: float | None = None


@dataclass(frozen=True)
class UsageSummary:
    """Aggregated token usage and USD cost across one or more LLM calls."""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int = 0
    reasoning_tokens: int = 0
    total_tokens: int = 0
    calls: int = 0
    cost_usd: float | None = None
    unpriced_calls: int = 0

    @property
    def is_empty(self) -> bool:
        return self.calls == 0 and self.total_tokens == 0 and self.prompt_tokens == 0 and self.completion_tokens == 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "cached_tokens": self.cached_tokens,
            "reasoning_tokens": self.reasoning_tokens,
            "total_tokens": self.total_tokens,
            "calls": self.calls,
            "cost_usd": round(self.cost_usd, 8) if self.cost_usd is not None else None,
            "unpriced_calls": self.unpriced_calls,
        }

    @classmethod
    def from_dict(cls, data: Any) -> UsageSummary | None:
        if not isinstance(data, dict):
            return None
        prompt_tokens = _non_neg_int(data.get("prompt_tokens"))
        completion_tokens = _non_neg_int(data.get("completion_tokens"))
        cached_tokens = _non_neg_int(data.get("cached_tokens"))
        reasoning_tokens = _non_neg_int(data.get("reasoning_tokens"))
        total_tokens = _non_neg_int(data.get("total_tokens"))
        calls = _non_neg_int(data.get("calls"))
        unpriced_calls = _non_neg_int(data.get("unpriced_calls"))
        raw_cost = data.get("cost_usd")
        cost_usd = (
            float(raw_cost) if isinstance(raw_cost, int | float) and not isinstance(raw_cost, bool) and raw_cost >= 0 else None
        )
        if total_tokens == 0 and (prompt_tokens > 0 or completion_tokens > 0):
            total_tokens = prompt_tokens + completion_tokens
        return cls(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cached_tokens=cached_tokens,
            reasoning_tokens=reasoning_tokens,
            total_tokens=total_tokens,
            calls=calls,
            cost_usd=cost_usd,
            unpriced_calls=unpriced_calls,
        )


def _non_neg_int(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return max(0, value)
    if isinstance(value, float):
        return max(0, int(value))
    return 0


def _non_neg_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float) and value >= 0:
        return float(value)
    return None


def extract_token_usage(response_body: dict[str, Any] | Any) -> TokenUsage | None:
    """Extract normalized token counts from OpenAI, Gemini, or Ollama responses."""
    if not isinstance(response_body, dict):
        return None

    # OpenAI / OpenRouter / Ollama-compatible OpenAI endpoint
    usage = response_body.get("usage")
    if isinstance(usage, dict):
        prompt = _non_neg_int(usage.get("prompt_tokens") if "prompt_tokens" in usage else usage.get("input_tokens"))
        completion = _non_neg_int(usage.get("completion_tokens") if "completion_tokens" in usage else usage.get("output_tokens"))
        prompt_details = usage.get("prompt_tokens_details") or usage.get("input_tokens_details")
        cached = _non_neg_int(prompt_details.get("cached_tokens")) if isinstance(prompt_details, dict) else 0
        if cached == 0:
            cached = _non_neg_int(usage.get("prompt_cache_hit_tokens"))
        completion_details = usage.get("completion_tokens_details") or usage.get("output_tokens_details")
        reasoning = _non_neg_int(completion_details.get("reasoning_tokens")) if isinstance(completion_details, dict) else 0
        total = _non_neg_int(usage.get("total_tokens"))
        if total == 0:
            total = prompt + completion
        if prompt == 0 and completion == 0 and total == 0:
            return None
        return TokenUsage(
            prompt_tokens=prompt,
            completion_tokens=completion,
            cached_tokens=min(cached, prompt) if prompt > 0 else cached,
            cache_write_tokens=_non_neg_int(prompt_details.get("cache_write_tokens")) if isinstance(prompt_details, dict) else 0,
            reasoning_tokens=reasoning,
            total_tokens=total,
        )

    # Google Gemini API
    gemini_usage = response_body.get("usageMetadata")
    if isinstance(gemini_usage, dict):
        prompt = _non_neg_int(gemini_usage.get("promptTokenCount"))
        candidates = _non_neg_int(gemini_usage.get("candidatesTokenCount"))
        thoughts = _non_neg_int(gemini_usage.get("thoughtsTokenCount"))
        cached = _non_neg_int(gemini_usage.get("cachedContentTokenCount"))
        completion = candidates + thoughts
        total = _non_neg_int(gemini_usage.get("totalTokenCount"))
        if total == 0:
            total = prompt + completion
        if prompt == 0 and completion == 0 and total == 0:
            return None
        return TokenUsage(
            prompt_tokens=prompt,
            completion_tokens=completion,
            cached_tokens=min(cached, prompt) if prompt > 0 else cached,
            reasoning_tokens=thoughts,
            total_tokens=total,
        )

    # Native Ollama /api/chat response
    if "prompt_eval_count" in response_body or "eval_count" in response_body:
        prompt = _non_neg_int(response_body.get("prompt_eval_count"))
        completion = _non_neg_int(response_body.get("eval_count"))
        if prompt == 0 and completion == 0:
            return None
        return TokenUsage(
            prompt_tokens=prompt,
            completion_tokens=completion,
            cached_tokens=0,
            reasoning_tokens=0,
            total_tokens=prompt + completion,
        )

    return None


def extract_reported_cost_usd(response_body: dict[str, Any] | Any) -> float | None:
    """Return provider-reported USD cost when present (for example OpenRouter `usage.cost`)."""
    if not isinstance(response_body, dict):
        return None
    usage = response_body.get("usage")
    if not isinstance(usage, dict):
        return None
    for key in ("cost", "total_cost"):
        parsed = _non_neg_float(usage.get(key))
        if parsed is not None:
            return parsed
    return None


def calculate_cost_usd(usage: TokenUsage, pricing: ModelPricing) -> float:
    """Compute USD cost from token counts and per-1M-token rates."""
    prompt = max(0, usage.prompt_tokens)
    cached = max(0, min(usage.cached_tokens, prompt))
    written = min(max(0, usage.cache_write_tokens), prompt - cached)
    uncached = prompt - cached - written
    write_rate = pricing.cache_write_per_million if pricing.cache_write_per_million is not None else pricing.input_per_million
    completion = max(0, usage.completion_tokens)
    cache_rate = pricing.cache_read_per_million if pricing.cache_read_per_million is not None else pricing.input_per_million
    return (
        uncached * pricing.input_per_million
        + written * write_rate
        + cached * cache_rate
        + completion * pricing.output_per_million
    ) / 1_000_000.0


def summary_from_call(usage: TokenUsage, cost_usd: float | None) -> UsageSummary:
    """Build a single-call UsageSummary."""
    return UsageSummary(
        prompt_tokens=usage.prompt_tokens,
        completion_tokens=usage.completion_tokens,
        cached_tokens=usage.cached_tokens,
        reasoning_tokens=usage.reasoning_tokens,
        total_tokens=usage.total_tokens,
        calls=1,
        cost_usd=cost_usd,
        unpriced_calls=0 if cost_usd is not None else 1,
    )


def merge_usage_summaries(*summaries: UsageSummary | None) -> UsageSummary:
    """Combine multiple UsageSummary instances into one total."""
    prompt_tokens = 0
    completion_tokens = 0
    cached_tokens = 0
    reasoning_tokens = 0
    total_tokens = 0
    calls = 0
    unpriced_calls = 0
    total_cost = 0.0
    has_priced = False

    for summary in summaries:
        if summary is None:
            continue
        prompt_tokens += summary.prompt_tokens
        completion_tokens += summary.completion_tokens
        cached_tokens += summary.cached_tokens
        reasoning_tokens += summary.reasoning_tokens
        total_tokens += summary.total_tokens
        calls += summary.calls
        unpriced_calls += summary.unpriced_calls
        if summary.cost_usd is not None:
            total_cost += summary.cost_usd
            has_priced = True

    return UsageSummary(
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        cached_tokens=cached_tokens,
        reasoning_tokens=reasoning_tokens,
        total_tokens=total_tokens,
        calls=calls,
        cost_usd=total_cost if has_priced else None,
        unpriced_calls=unpriced_calls,
    )


def format_usd(cost_usd: float | None, *, unpriced_calls: int = 0) -> str:
    """Format a USD amount compactly for logs, notifications, and UI."""
    if cost_usd is None:
        return "N/A"
    prefix = "~" if unpriced_calls > 0 else ""
    if cost_usd == 0:
        formatted = "$0.00"
    elif cost_usd < 0.0001:
        formatted = f"${cost_usd:.6f}"
    elif cost_usd < 0.01:
        formatted = f"${cost_usd:.4f}"
    elif cost_usd < 1.0:
        formatted = f"${cost_usd:.3f}"
    else:
        formatted = f"${cost_usd:.2f}"
    return f"{prefix}{formatted}"
