"""Application-level helpers for combining and formatting token usage and USD cost."""

from __future__ import annotations

from typing import Any

from src.domain.pricing import UsageSummary, format_usd, merge_usage_summaries
from src.services.exchange import ExchangeRate, get_usd_vnd_rate


def get_exchange_rate(*, allow_network: bool = True) -> ExchangeRate | None:
    """Return the cached USD -> VND exchange rate."""
    return get_usd_vnd_rate(allow_network=allow_network)


def coerce_usage(value: UsageSummary | dict[str, Any] | None) -> UsageSummary | None:
    """Normalize a UsageSummary instance or serialized dict."""
    if isinstance(value, UsageSummary):
        return value
    if isinstance(value, dict):
        return UsageSummary.from_dict(value)
    return None


def combine_usage(*items: UsageSummary | dict[str, Any] | None) -> UsageSummary | None:
    """Merge multiple usage summaries or dicts; returns None if total is empty."""
    coerced = [coerce_usage(item) for item in items]
    merged = merge_usage_summaries(*coerced)
    return None if merged.is_empty else merged


def format_usage_line(value: UsageSummary | dict[str, Any] | None) -> str:
    """Format token count and USD cost cleanly for logs and notifications."""
    summary = coerce_usage(value)
    if summary is None or summary.is_empty:
        return ""
    token_label = f"{summary.total_tokens:,} tokens"
    if summary.cost_usd is None:
        return token_label
    cost_label = format_usd(summary.cost_usd, unpriced_calls=summary.unpriced_calls)
    return f"{token_label} ({cost_label})"


__all__ = [
    "ExchangeRate",
    "UsageSummary",
    "coerce_usage",
    "combine_usage",
    "format_usage_line",
    "format_usd",
    "get_exchange_rate",
]
