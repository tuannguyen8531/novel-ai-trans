"""Context-scoped token usage and USD cost accumulation for LLM calls."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from src.domain.pricing import (
    TokenUsage,
    UsageSummary,
    calculate_cost_usd,
    extract_reported_cost_usd,
    extract_token_usage,
    summary_from_call,
)
from src.services.llm.pricing import resolve_model_pricing


class UsageAccumulator:
    """Thread-safe accumulator for LLM usage within an execution scope."""

    def __init__(self, parent: UsageAccumulator | None = None) -> None:
        self._parent = parent
        self._lock = threading.Lock()
        self._prompt_tokens = 0
        self._completion_tokens = 0
        self._cached_tokens = 0
        self._reasoning_tokens = 0
        self._total_tokens = 0
        self._calls = 0
        self._cost_usd = 0.0
        self._has_priced = False
        self._unpriced_calls = 0

    def add(self, summary: UsageSummary) -> None:
        """Add *summary* to this accumulator and propagate to any parent scope."""
        if summary.is_empty:
            return
        with self._lock:
            self._prompt_tokens += summary.prompt_tokens
            self._completion_tokens += summary.completion_tokens
            self._cached_tokens += summary.cached_tokens
            self._reasoning_tokens += summary.reasoning_tokens
            self._total_tokens += summary.total_tokens
            self._calls += summary.calls
            self._unpriced_calls += summary.unpriced_calls
            if summary.cost_usd is not None:
                self._cost_usd += summary.cost_usd
                self._has_priced = True
        if self._parent is not None:
            self._parent.add(summary)

    def snapshot(self) -> UsageSummary:
        """Return an immutable snapshot of accumulated usage so far."""
        with self._lock:
            return UsageSummary(
                prompt_tokens=self._prompt_tokens,
                completion_tokens=self._completion_tokens,
                cached_tokens=self._cached_tokens,
                reasoning_tokens=self._reasoning_tokens,
                total_tokens=self._total_tokens,
                calls=self._calls,
                cost_usd=self._cost_usd if self._has_priced else None,
                unpriced_calls=self._unpriced_calls,
            )


_USAGE_ACCUMULATOR: ContextVar[UsageAccumulator | None] = ContextVar("llm_usage_accumulator", default=None)


def current_usage_accumulator() -> UsageAccumulator | None:
    """Return the active usage accumulator for the current context, if any."""
    return _USAGE_ACCUMULATOR.get()


@contextmanager
def usage_scope(*, propagate: bool = True) -> Iterator[UsageAccumulator]:
    """Bind a scoped UsageAccumulator to the current context."""
    parent = _USAGE_ACCUMULATOR.get() if propagate else None
    accumulator = UsageAccumulator(parent=parent)
    token = _USAGE_ACCUMULATOR.set(accumulator)
    try:
        yield accumulator
    finally:
        _USAGE_ACCUMULATOR.reset(token)


def record_response_usage(
    *,
    provider: str,
    model: str,
    response_body: dict[str, Any] | Any,
    base_url: str = "",
) -> UsageSummary | None:
    """Record token usage and USD cost for a single LLM API response when a scope is active."""
    accumulator = _USAGE_ACCUMULATOR.get()
    if accumulator is None:
        return None

    token_usage = extract_token_usage(response_body)
    cost_usd = extract_reported_cost_usd(response_body)
    if token_usage is None:
        if cost_usd is None:
            return None
        token_usage = TokenUsage()
    if cost_usd is None:
        pricing = resolve_model_pricing(provider=provider, model=model, base_url=base_url)
        if pricing is not None:
            cost_usd = calculate_cost_usd(token_usage, pricing)

    call_summary = summary_from_call(token_usage, cost_usd)
    accumulator.add(call_summary)
    return call_summary
