"""Cached USD-to-VND exchange rate lookup backed by public JSON endpoints."""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx2 as httpx

from src import paths

_logger = logging.getLogger(__name__)

_PRIMARY_EXCHANGE_URL = "https://open.er-api.com/v6/latest/USD"
_FALLBACK_EXCHANGE_URL = "https://cdn.jsdelivr.net/npm/@fawazahmed0/currency-api@latest/v1/currencies/usd.json"
_CACHE_FILENAME = "exchange.json"
_CACHE_TTL_SECONDS = 24 * 3600
_FAILED_FETCH_RETRY_SECONDS = 300.0
_REQUEST_TIMEOUT_SECONDS = 10.0

_lock = threading.Lock()
_memory_rate: ExchangeRate | None = None
_memory_loaded_at: float = 0.0
_last_fetch_failure_at: float = 0.0


@dataclass(frozen=True)
class ExchangeRate:
    """Cached USD -> VND conversion rate."""

    usd_vnd: float
    source: str
    updated_at: str | None = None


def exchange_cache_path() -> Path:
    """Return the local cache path for the USD-to-VND rate."""
    return paths.CACHE_DIR / _CACHE_FILENAME


def clear_exchange_cache(*, remove_file: bool = False) -> None:
    """Reset in-memory exchange-rate cache (used primarily in tests)."""
    global _memory_rate, _memory_loaded_at, _last_fetch_failure_at
    with _lock:
        _memory_rate = None
        _memory_loaded_at = 0.0
        _last_fetch_failure_at = 0.0
        if remove_file:
            path = exchange_cache_path()
            if path.exists():
                path.unlink()


def _is_fresh(mtime: float, now: float, ttl_seconds: float) -> bool:
    return (now - mtime) < ttl_seconds


def _load_disk_rate(path: Path) -> tuple[ExchangeRate, float] | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return None
        raw_rate = data.get("usd_vnd")
        if not isinstance(raw_rate, int | float) or isinstance(raw_rate, bool) or raw_rate <= 0:
            return None
        source = data.get("source")
        updated_at = data.get("updated_at")
        rate = ExchangeRate(
            usd_vnd=float(raw_rate),
            source=source if isinstance(source, str) and source else "cache",
            updated_at=updated_at if isinstance(updated_at, str) and updated_at else None,
        )
        return rate, path.stat().st_mtime
    except OSError, ValueError:
        return None


def _save_disk_rate(path: Path, rate: ExchangeRate) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(f"{path.suffix}.{os.getpid()}.tmp")
    payload: dict[str, Any] = {
        "usd_vnd": rate.usd_vnd,
        "source": rate.source,
        "updated_at": rate.updated_at,
    }
    tmp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmp_path.replace(path)


def fetch_usd_vnd_rate(*, timeout: float = _REQUEST_TIMEOUT_SECONDS) -> ExchangeRate:
    """Fetch the latest USD -> VND exchange rate from public no-key endpoints."""
    last_error: Exception | None = None

    try:
        response = httpx.get(_PRIMARY_EXCHANGE_URL, timeout=timeout, follow_redirects=True)
        response.raise_for_status()
        payload = response.json()
        rates = payload.get("rates") if isinstance(payload, dict) else None
        raw_vnd = rates.get("VND") if isinstance(rates, dict) else None
        if isinstance(raw_vnd, int | float) and not isinstance(raw_vnd, bool) and raw_vnd > 0:
            updated_at = payload.get("time_last_update_utc") if isinstance(payload, dict) else None
            return ExchangeRate(
                usd_vnd=float(raw_vnd),
                source="open.er-api.com",
                updated_at=updated_at if isinstance(updated_at, str) else None,
            )
    except (httpx.HTTPError, ValueError, OSError) as exc:
        last_error = exc

    try:
        response = httpx.get(_FALLBACK_EXCHANGE_URL, timeout=timeout, follow_redirects=True)
        response.raise_for_status()
        payload = response.json()
        usd_map = payload.get("usd") if isinstance(payload, dict) else None
        raw_vnd = usd_map.get("vnd") if isinstance(usd_map, dict) else None
        if isinstance(raw_vnd, int | float) and not isinstance(raw_vnd, bool) and raw_vnd > 0:
            updated_at = payload.get("date") if isinstance(payload, dict) else None
            return ExchangeRate(
                usd_vnd=float(raw_vnd),
                source="currency-api",
                updated_at=updated_at if isinstance(updated_at, str) else None,
            )
    except (httpx.HTTPError, ValueError, OSError) as exc:
        last_error = exc

    raise ValueError(f"Could not extract VND rate: {last_error}")


def get_usd_vnd_rate(
    *,
    allow_network: bool = True,
    ttl_seconds: float = _CACHE_TTL_SECONDS,
) -> ExchangeRate | None:
    """Return the cached USD -> VND exchange rate, refreshing when older than 24 hours."""
    global _memory_rate, _memory_loaded_at, _last_fetch_failure_at

    now = time.time()
    path = exchange_cache_path()

    with _lock:
        if _memory_rate is not None and _is_fresh(_memory_loaded_at, now, ttl_seconds):
            return _memory_rate

        disk_entry = _load_disk_rate(path)
        if disk_entry is not None:
            disk_rate, disk_mtime = disk_entry
            _memory_rate = disk_rate
            _memory_loaded_at = disk_mtime
            if _is_fresh(disk_mtime, now, ttl_seconds):
                return _memory_rate

        if not allow_network or (now - _last_fetch_failure_at) < _FAILED_FETCH_RETRY_SECONDS:
            return _memory_rate

    try:
        fetched = fetch_usd_vnd_rate()
    except (httpx.HTTPError, ValueError, OSError) as exc:
        _logger.debug("Could not refresh USD/VND exchange rate: %s", exc)
        with _lock:
            _last_fetch_failure_at = time.time()
            return _memory_rate

    with _lock:
        _memory_rate = fetched
        _memory_loaded_at = time.time()
        _last_fetch_failure_at = 0.0
        try:
            _save_disk_rate(path, fetched)
        except OSError as exc:
            _logger.debug("Could not persist USD/VND exchange rate cache: %s", exc)
        return _memory_rate
