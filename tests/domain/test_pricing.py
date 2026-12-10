"""Unit tests for pure domain pricing and token-usage extraction helpers."""

from __future__ import annotations

from src.domain.pricing import (
    ModelPricing,
    TokenUsage,
    UsageSummary,
    calculate_cost_usd,
    extract_reported_cost_usd,
    extract_token_usage,
    format_usd,
    merge_usage_summaries,
    summary_from_call,
)


def test_extract_token_usage_openai_with_cached_and_reasoning() -> None:
    payload = {
        "usage": {
            "prompt_tokens": 1200,
            "completion_tokens": 450,
            "total_tokens": 1650,
            "prompt_tokens_details": {"cached_tokens": 300},
            "completion_tokens_details": {"reasoning_tokens": 120},
        }
    }
    usage = extract_token_usage(payload)
    assert usage == TokenUsage(
        prompt_tokens=1200,
        completion_tokens=450,
        cached_tokens=300,
        reasoning_tokens=120,
        total_tokens=1650,
    )


def test_extract_token_usage_gemini_includes_thoughts_in_completion() -> None:
    payload = {
        "usageMetadata": {
            "promptTokenCount": 1000,
            "candidatesTokenCount": 400,
            "thoughtsTokenCount": 150,
            "cachedContentTokenCount": 200,
            "totalTokenCount": 1550,
        }
    }
    usage = extract_token_usage(payload)
    assert usage == TokenUsage(
        prompt_tokens=1000,
        completion_tokens=550,
        cached_tokens=200,
        reasoning_tokens=150,
        total_tokens=1550,
    )


def test_extract_token_usage_ollama_native() -> None:
    payload = {"prompt_eval_count": 800, "eval_count": 250}
    usage = extract_token_usage(payload)
    assert usage == TokenUsage(
        prompt_tokens=800,
        completion_tokens=250,
        cached_tokens=0,
        reasoning_tokens=0,
        total_tokens=1050,
    )


def test_extract_reported_cost_usd() -> None:
    assert extract_reported_cost_usd({"usage": {"cost": 0.00245}}) == 0.00245
    assert extract_reported_cost_usd({"usage": {"total_cost": 0}}) == 0.0
    assert extract_reported_cost_usd({"usage": {"cost": -1}}) is None
    assert extract_reported_cost_usd({}) is None


def test_calculate_cost_usd_with_cache_rate_and_fallback() -> None:
    usage = TokenUsage(prompt_tokens=1_000_000, completion_tokens=500_000, cached_tokens=400_000, total_tokens=1_500_000)
    pricing_with_cache = ModelPricing(input_per_million=0.30, output_per_million=2.50, cache_read_per_million=0.03)
    # 600k uncached * 0.30 + 400k cached * 0.03 + 500k output * 2.50 = 0.18 + 0.012 + 1.25 = 1.442
    assert abs(calculate_cost_usd(usage, pricing_with_cache) - 1.442) < 1e-9

    pricing_without_cache = ModelPricing(input_per_million=0.30, output_per_million=2.50)
    # 1M * 0.30 + 500k * 2.50 = 1.55
    assert abs(calculate_cost_usd(usage, pricing_without_cache) - 1.55) < 1e-9


def test_merge_usage_summaries_tracks_partial_unpriced_calls() -> None:
    priced = summary_from_call(TokenUsage(prompt_tokens=100, completion_tokens=50, total_tokens=150), 0.0015)
    unpriced = summary_from_call(TokenUsage(prompt_tokens=200, completion_tokens=80, total_tokens=280), None)
    merged = merge_usage_summaries(priced, unpriced)

    assert merged.prompt_tokens == 300
    assert merged.completion_tokens == 130
    assert merged.total_tokens == 430
    assert merged.calls == 2
    assert merged.cost_usd == 0.0015
    assert merged.unpriced_calls == 1
    assert format_usd(merged.cost_usd, unpriced_calls=merged.unpriced_calls) == "~$0.0015"

    restored = UsageSummary.from_dict(merged.to_dict())
    assert restored is not None
    assert restored.calls == 2
    assert restored.unpriced_calls == 1


def test_extract_token_usage_deepseek_prompt_cache_hit_tokens() -> None:
    payload = {
        "usage": {
            "prompt_tokens": 3514,
            "completion_tokens": 8933,
            "total_tokens": 12447,
            "prompt_cache_hit_tokens": 2000,
            "completion_tokens_details": {"reasoning_tokens": 5781},
        }
    }
    usage = extract_token_usage(payload)
    assert usage == TokenUsage(
        prompt_tokens=3514,
        completion_tokens=8933,
        cached_tokens=2000,
        reasoning_tokens=5781,
        total_tokens=12447,
    )


def test_format_usd_tiers() -> None:
    assert format_usd(None) == "N/A"
    assert format_usd(0.0) == "$0.00"
    assert format_usd(0.0, unpriced_calls=1) == "~$0.00"
    assert format_usd(0.000045) == "$0.000045"
    assert format_usd(0.0018) == "$0.0018"
    assert format_usd(0.145) == "$0.145"
    assert format_usd(12.3456) == "$12.35"


def test_cache_writes_have_a_separate_input_rate() -> None:
    usage = extract_token_usage(
        {"usage": {"prompt_tokens": 1000, "prompt_tokens_details": {"cached_tokens": 200, "cache_write_tokens": 300}}}
    )
    assert usage is not None
    assert calculate_cost_usd(usage, ModelPricing(2, 10, 1, 4)) == 0.0024
    assert calculate_cost_usd(usage, ModelPricing(2, 10, 1)) == 0.0018
