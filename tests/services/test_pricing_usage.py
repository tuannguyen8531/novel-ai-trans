"""Unit tests for models.dev pricing cache resolution and LLM usage scope."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import httpx2 as httpx
import pytest

from src import paths
from src.services.llm import pricing, usage

SAMPLE_CATALOG = {
    "ollama-cloud": {
        "id": "ollama-cloud",
        "api": "https://ollama.com/v1",
        "models": {
            "gemma4:31b": {
                "cost": {"input": 0.14, "output": 0.40, "cache_read": 0.05},
            }
        },
    },
    "google": {
        "id": "google",
        "models": {
            "gemma-4-31b-it": {"cost": {"input": 0, "output": 0}},
            "gemini-2.5-flash": {"cost": {"input": 0.30, "output": 2.50, "cache_read": 0.03}},
        },
    },
    "openrouter": {
        "id": "openrouter",
        "api": "https://openrouter.ai/api/v1",
        "models": {
            "google/gemini-2.5-flash": {"cost": {"input": 0.30, "output": 2.50}},
        },
    },
}


@pytest.fixture(autouse=True)
def isolated_pricing_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(paths, "CACHE_DIR", tmp_path / "cache")
    pricing.clear_pricing_cache(remove_file=True)


def test_resolve_model_pricing_local_free_and_catalog() -> None:
    # Local ollama (non-:cloud) -> $0
    local_ollama = pricing.resolve_model_pricing(
        provider="ollama",
        model="gemma4:31b",
        base_url="http://localhost:11434",
        catalog=SAMPLE_CATALOG,
        allow_network=False,
    )
    assert local_ollama is not None
    assert local_ollama.input_per_million == 0.0
    assert local_ollama.output_per_million == 0.0

    # Ollama native :cloud -> matches ollama-cloud entry
    cloud_ollama = pricing.resolve_model_pricing(
        provider="ollama",
        model="gemma4:31b:cloud",
        base_url="http://localhost:11434",
        catalog=SAMPLE_CATALOG,
        allow_network=False,
    )
    assert cloud_ollama is not None
    assert cloud_ollama.input_per_million == 0.14
    assert cloud_ollama.output_per_million == 0.40
    assert cloud_ollama.cache_read_per_million == 0.05

    # OpenAI provider pointing at ollama.com/v1 -> matches ollama-cloud by URL
    openai_ollama = pricing.resolve_model_pricing(
        provider="openai",
        model="gemma4:31b",
        base_url="https://ollama.com/v1/",
        catalog=SAMPLE_CATALOG,
        allow_network=False,
    )
    assert openai_ollama is not None
    assert openai_ollama.input_per_million == 0.14

    # OpenAI local loopback server is NOT assumed free (could be a paid proxy)
    local_unknown = pricing.resolve_model_pricing(
        provider="openai",
        model="custom-local",
        base_url="http://127.0.0.1:8000/v1",
        catalog=SAMPLE_CATALOG,
        allow_network=False,
    )
    assert local_unknown is None

    # Localhost proxy matching a catalog entry uses catalog pricing instead of $0
    proxy_catalog = {
        "local-proxy": {
            "api": "http://127.0.0.1:4000/v1",
            "models": {"paid-model": {"cost": {"input": 1.0, "output": 4.0}}},
        }
    }
    local_proxy = pricing.resolve_model_pricing(
        provider="openai",
        model="paid-model",
        base_url="http://127.0.0.1:4000/v1",
        catalog=proxy_catalog,
        allow_network=False,
    )
    assert local_proxy is not None
    assert local_proxy.output_per_million == 4.0

    # :free and -free model tags -> $0
    free_or = pricing.resolve_model_pricing(
        provider="openrouter",
        model="google/gemma-3-27b:free",
        catalog=SAMPLE_CATALOG,
        allow_network=False,
    )
    assert free_or is not None
    assert free_or.output_per_million == 0.0

    free_dash = pricing.resolve_model_pricing(
        provider="openai",
        model="deepseek/deepseek-v4.1-flash-1017-free",
        base_url="https://api.tokenrouter.com/v1",
        catalog=SAMPLE_CATALOG,
        allow_network=False,
    )
    assert free_dash is not None
    assert free_dash.output_per_million == 0.0

    # Gemini paid & free models
    gemma_free = pricing.resolve_model_pricing(
        provider="gemini",
        model="models/gemma-4-31b-it",
        catalog=SAMPLE_CATALOG,
        allow_network=False,
    )
    assert gemma_free is not None
    assert gemma_free.input_per_million == 0.0

    flash = pricing.resolve_model_pricing(
        provider="gemini",
        model="gemini-2.5-flash",
        catalog=SAMPLE_CATALOG,
        allow_network=False,
    )
    assert flash is not None
    assert flash.output_per_million == 2.50


def test_get_modelsdev_catalog_caches_and_falls_back_on_error(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    def fake_fetch(*, timeout: float = 15.0) -> dict:
        nonlocal calls
        calls += 1
        return SAMPLE_CATALOG

    monkeypatch.setattr(pricing, "fetch_modelsdev_catalog", fake_fetch)

    first = pricing.get_modelsdev_catalog()
    assert first == SAMPLE_CATALOG
    assert calls == 1
    assert pricing.catalog_cache_path().exists()

    # Subsequent calls hit memory/disk cache without network
    pricing.clear_pricing_cache(remove_file=False)
    second = pricing.get_modelsdev_catalog()
    assert second == SAMPLE_CATALOG
    assert calls == 1

    # Make disk cache stale and fail network -> gracefully return stale disk catalog
    stale_time = time.time() - 48 * 3600
    os.utime(pricing.catalog_cache_path(), (stale_time, stale_time))
    pricing.clear_pricing_cache(remove_file=False)

    def failing_fetch(*, timeout: float = 15.0) -> dict:
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(pricing, "fetch_modelsdev_catalog", failing_fetch)
    fallback = pricing.get_modelsdev_catalog()
    assert fallback == SAMPLE_CATALOG


def test_usage_scope_propagates_and_prefers_reported_cost(monkeypatch: pytest.MonkeyPatch) -> None:
    # Seed fresh disk catalog so no network calls occur
    cache_path = pricing.catalog_cache_path()
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(SAMPLE_CATALOG), encoding="utf-8")

    # Recording outside scope is a silent no-op
    outside = usage.record_response_usage(
        provider="openai",
        model="gemma4:31b",
        base_url="https://ollama.com/v1",
        response_body={"usage": {"prompt_tokens": 100, "completion_tokens": 50}},
    )
    assert outside is None

    with usage.usage_scope(propagate=False) as outer:
        with usage.usage_scope() as inner:
            # 1) Uses catalog pricing (ollama-cloud gemma4:31b: in 0.14, out 0.40)
            usage.record_response_usage(
                provider="openai",
                model="gemma4:31b",
                base_url="https://ollama.com/v1",
                response_body={"usage": {"prompt_tokens": 1_000_000, "completion_tokens": 1_000_000}},
            )
            # 2) Uses provider-reported usage.cost directly
            usage.record_response_usage(
                provider="openrouter",
                model="some/model",
                response_body={"usage": {"prompt_tokens": 1000, "completion_tokens": 500, "cost": 0.0123}},
            )
            # 3) Unknown model still records tokens and marks unpriced_calls
            monkeypatch.setattr(pricing, "fetch_modelsdev_catalog", lambda *, timeout=15.0: {})
            usage.record_response_usage(
                provider="openai",
                model="unknown-model-xyz",
                base_url="https://unknown.example.com/v1",
                response_body={"usage": {"prompt_tokens": 500, "completion_tokens": 200}},
            )
            inner_snap = inner.snapshot()

        outer_snap = outer.snapshot()

    assert inner_snap == outer_snap
    assert outer_snap.calls == 3
    assert outer_snap.unpriced_calls == 1
    assert outer_snap.prompt_tokens == 1_001_500
    assert outer_snap.completion_tokens == 1_000_700
    assert outer_snap.cost_usd is not None
    assert abs(outer_snap.cost_usd - (0.54 + 0.0123)) < 1e-9


@pytest.mark.parametrize("cost", [0, 0.02])
def test_reported_cost_without_token_counts(cost: float) -> None:
    with usage.usage_scope() as accumulator:
        usage.record_response_usage(provider="openrouter", model="test", response_body={"usage": {"cost": cost}})
    summary = accumulator.snapshot()
    assert (summary.calls, summary.total_tokens, summary.cost_usd, summary.unpriced_calls) == (1, 0, cost, 0)
