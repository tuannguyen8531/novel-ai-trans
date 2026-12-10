"""Automatic model pricing resolution backed by a cached models.dev catalog."""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from src import paths
from src.domain.pricing import ModelPricing

_logger = logging.getLogger(__name__)

MODELS_DEV_API_URL = "https://models.dev/api.json"
_CATALOG_FILENAME = "modelsdev.json"
_CATALOG_TTL_SECONDS = 24 * 3600
_FAILED_FETCH_RETRY_SECONDS = 300.0
_REQUEST_TIMEOUT_SECONDS = 15.0

_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "0.0.0.0"})
_STATIC_PROVIDER_MAP: dict[str, tuple[str, ...]] = {
    "gemini": ("google",),
    "openrouter": ("openrouter",),
    "ollama": ("ollama-cloud",),
}
_HOST_PROVIDER_ALIASES: dict[str, tuple[str, ...]] = {
    "api.openai.com": ("openai",),
    "openrouter.ai": ("openrouter",),
    "ollama.com": ("ollama-cloud",),
    "generativelanguage.googleapis.com": ("google",),
    "api.anthropic.com": ("anthropic",),
    "api.deepseek.com": ("deepseek",),
    "api.mistral.ai": ("mistral",),
    "api.groq.com": ("groq",),
    "api.together.xyz": ("togetherai",),
    "api.x.ai": ("xai",),
    "dashscope-intl.aliyuncs.com": ("alibaba",),
    "dashscope.aliyuncs.com": ("alibaba-cn",),
}

_lock = threading.Lock()
_memory_catalog: dict[str, Any] | None = None
_memory_catalog_loaded_at: float = 0.0
_last_fetch_failure_at: float = 0.0


def catalog_cache_path() -> Path:
    """Return the local cache path for the models.dev API catalog."""
    return paths.CACHE_DIR / _CATALOG_FILENAME


def clear_pricing_cache(*, remove_file: bool = False) -> None:
    """Reset in-memory pricing cache (used primarily in tests)."""
    global _memory_catalog, _memory_catalog_loaded_at, _last_fetch_failure_at
    with _lock:
        _memory_catalog = None
        _memory_catalog_loaded_at = 0.0
        _last_fetch_failure_at = 0.0
        if remove_file:
            path = catalog_cache_path()
            if path.exists():
                path.unlink()


def _is_fresh(mtime: float, now: float, ttl_seconds: float) -> bool:
    return (now - mtime) < ttl_seconds


def _load_disk_catalog(path: Path) -> tuple[dict[str, Any], float] | None:
    if not path.exists():
        return None
    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)
        if not isinstance(data, dict):
            return None
        mtime = path.stat().st_mtime
        return data, mtime
    except OSError, ValueError:
        return None


def _save_disk_catalog(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(f"{path.suffix}.{os.getpid()}.tmp")
    tmp_path.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    tmp_path.replace(path)


def fetch_modelsdev_catalog(*, timeout: float = _REQUEST_TIMEOUT_SECONDS) -> dict[str, Any]:
    """Download the models.dev provider/model catalog JSON."""
    response = httpx.get(MODELS_DEV_API_URL, timeout=timeout, follow_redirects=True)
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise ValueError("models.dev response was not a JSON object")
    return payload


def get_modelsdev_catalog(*, allow_network: bool = True, ttl_seconds: float = _CATALOG_TTL_SECONDS) -> dict[str, Any] | None:
    """Return the cached models.dev catalog, refreshing from network when stale."""
    global _memory_catalog, _memory_catalog_loaded_at, _last_fetch_failure_at

    now = time.time()
    path = catalog_cache_path()

    with _lock:
        if _memory_catalog is not None and _is_fresh(_memory_catalog_loaded_at, now, ttl_seconds):
            return _memory_catalog

        disk_entry = _load_disk_catalog(path)
        if disk_entry is not None:
            disk_data, disk_mtime = disk_entry
            _memory_catalog = disk_data
            _memory_catalog_loaded_at = disk_mtime
            if _is_fresh(disk_mtime, now, ttl_seconds):
                return _memory_catalog

        if not allow_network or (now - _last_fetch_failure_at) < _FAILED_FETCH_RETRY_SECONDS:
            return _memory_catalog

    # Perform network fetch outside the lock so concurrent callers do not block disk readers.
    try:
        fetched = fetch_modelsdev_catalog()
    except (httpx.HTTPError, ValueError, OSError) as exc:
        _logger.debug("Could not refresh models.dev pricing catalog: %s", exc)
        with _lock:
            _last_fetch_failure_at = time.time()
            return _memory_catalog

    with _lock:
        _memory_catalog = fetched
        _memory_catalog_loaded_at = time.time()
        _last_fetch_failure_at = 0.0
        try:
            _save_disk_catalog(path, fetched)
        except OSError as exc:
            _logger.debug("Could not persist models.dev pricing catalog: %s", exc)
        return _memory_catalog


def _normalize_url(url: str) -> str:
    return url.strip().rstrip("/").lower()


def _extract_host(url: str) -> str:
    parsed = urlparse(url.strip())
    return (parsed.hostname or "").lower()


def _is_local_url(url: str) -> bool:
    host = _extract_host(url)
    return host in _LOCAL_HOSTS


def _is_ollama_cloud_model(model: str) -> bool:
    lowered = model.strip().lower()
    return lowered.endswith(":cloud") or lowered.endswith("-cloud")


def _candidate_provider_ids(provider: str, base_url: str, catalog: dict[str, Any]) -> list[str]:
    candidates: list[str] = []
    if provider == "openai" and base_url:
        normalized_target = _normalize_url(base_url)
        target_host = _extract_host(base_url)
        exact_matches: list[str] = []
        host_matches: list[str] = []
        for provider_id, entry in catalog.items():
            if not isinstance(entry, dict):
                continue
            api_url = entry.get("api")
            if not isinstance(api_url, str) or not api_url:
                continue
            normalized_api = _normalize_url(api_url)
            if normalized_api == normalized_target:
                exact_matches.append(provider_id)
            elif target_host and _extract_host(api_url) == target_host:
                host_matches.append(provider_id)
        candidates.extend(exact_matches)
        candidates.extend(_HOST_PROVIDER_ALIASES.get(target_host, ()))
        candidates.extend(host_matches)
        if not candidates and target_host == "api.openai.com":
            candidates.append("openai")
        return list(dict.fromkeys(candidates))

    if provider in _STATIC_PROVIDER_MAP:
        return list(_STATIC_PROVIDER_MAP[provider])
    return [provider]


def _model_lookup_keys(model: str) -> list[str]:
    cleaned = model.strip()
    if cleaned.lower().startswith("models/"):
        cleaned = cleaned[len("models/") :]
    keys = [cleaned]
    for suffix in (":cloud", "-cloud", ":free"):
        if cleaned.lower().endswith(suffix):
            keys.append(cleaned[: -len(suffix)])
    return list(dict.fromkeys(key for key in keys if key))


def _find_model_entry(models_map: dict[str, Any], model: str) -> dict[str, Any] | None:
    keys = _model_lookup_keys(model)
    for key in keys:
        entry = models_map.get(key)
        if isinstance(entry, dict):
            return entry

    lowered_map = {str(k).lower(): v for k, v in models_map.items() if isinstance(v, dict)}
    for key in keys:
        entry = lowered_map.get(key.lower())
        if isinstance(entry, dict):
            return entry
    return None


def _pricing_from_entry(entry: dict[str, Any]) -> ModelPricing | None:
    cost = entry.get("cost")
    if not isinstance(cost, dict):
        return None
    raw_input = cost.get("input")
    raw_output = cost.get("output")
    if (
        not isinstance(raw_input, int | float)
        or isinstance(raw_input, bool)
        or not isinstance(raw_output, int | float)
        or isinstance(raw_output, bool)
    ):
        return None
    raw_cache_read = cost.get("cache_read")
    cache_read = (
        float(raw_cache_read) if isinstance(raw_cache_read, int | float) and not isinstance(raw_cache_read, bool) else None
    )
    raw_cache_write = cost.get("cache_write")
    cache_write = (
        float(raw_cache_write) if isinstance(raw_cache_write, int | float) and not isinstance(raw_cache_write, bool) else None
    )
    return ModelPricing(
        input_per_million=max(0.0, float(raw_input)),
        output_per_million=max(0.0, float(raw_output)),
        cache_read_per_million=max(0.0, cache_read) if cache_read is not None else None,
        cache_write_per_million=max(0.0, cache_write) if cache_write is not None else None,
    )


def resolve_model_pricing(
    *,
    provider: str,
    model: str,
    base_url: str = "",
    catalog: dict[str, Any] | None = None,
    allow_network: bool = True,
) -> ModelPricing | None:
    """Resolve USD pricing per 1M tokens for an active provider + model."""
    normalized_provider = provider.strip().lower()
    normalized_model = model.strip()
    if not normalized_provider or not normalized_model:
        return None

    # Local or explicitly free model tags cost $0.00.
    if normalized_model.lower().endswith(":free"):
        return ModelPricing(input_per_million=0.0, output_per_million=0.0, cache_read_per_million=0.0)

    if normalized_provider == "ollama":
        is_cloud = _is_ollama_cloud_model(normalized_model) or _extract_host(base_url) == "ollama.com"
        if not is_cloud:
            return ModelPricing(input_per_million=0.0, output_per_million=0.0, cache_read_per_million=0.0)
    elif normalized_provider == "openai" and base_url and _is_local_url(base_url):
        return ModelPricing(input_per_million=0.0, output_per_million=0.0, cache_read_per_million=0.0)

    active_catalog = catalog if catalog is not None else get_modelsdev_catalog(allow_network=allow_network)
    if not isinstance(active_catalog, dict):
        return None

    for provider_id in _candidate_provider_ids(normalized_provider, base_url, active_catalog):
        provider_entry = active_catalog.get(provider_id)
        if not isinstance(provider_entry, dict):
            continue
        models_map = provider_entry.get("models")
        if not isinstance(models_map, dict):
            continue
        model_entry = _find_model_entry(models_map, normalized_model)
        if model_entry is None:
            continue
        pricing = _pricing_from_entry(model_entry)
        if pricing is not None:
            return pricing

    return None
