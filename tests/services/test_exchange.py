"""Unit tests for USD-to-VND exchange rate caching and fallback."""

from __future__ import annotations

import os
import time
from pathlib import Path

import httpx2 as httpx
import pytest

from src import paths
from src.services import exchange


@pytest.fixture(autouse=True)
def isolated_exchange_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(paths, "CACHE_DIR", tmp_path / "cache")
    exchange.clear_exchange_cache(remove_file=True)


def test_exchange_rate_caches_24h_and_uses_stale_cache_when_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    def fake_fetch(*, timeout: float = 10.0) -> exchange.ExchangeRate:
        nonlocal calls
        calls += 1
        return exchange.ExchangeRate(usd_vnd=25950.0, source="open.er-api.com", updated_at="2026-12-10")

    monkeypatch.setattr(exchange, "fetch_usd_vnd_rate", fake_fetch)

    first = exchange.get_usd_vnd_rate()
    assert first is not None
    assert first.usd_vnd == 25950.0
    assert calls == 1
    assert exchange.exchange_cache_path().exists()

    # Fresh disk cache skips network
    exchange.clear_exchange_cache(remove_file=False)
    second = exchange.get_usd_vnd_rate()
    assert second is not None
    assert second.usd_vnd == 25950.0
    assert calls == 1

    # Stale cache falls back gracefully if offline
    stale_time = time.time() - 48 * 3600
    os.utime(exchange.exchange_cache_path(), (stale_time, stale_time))
    exchange.clear_exchange_cache(remove_file=False)

    def failing_fetch(*, timeout: float = 10.0) -> exchange.ExchangeRate:
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(exchange, "fetch_usd_vnd_rate", failing_fetch)
    fallback = exchange.get_usd_vnd_rate()
    assert fallback is not None
    assert fallback.usd_vnd == 25950.0
