"""Provider listing and runtime check helpers."""

from __future__ import annotations

import httpx2 as httpx

from src.api.errors import ExternalServiceError
from src.api.schemas import (
    OllamaAccountResponse,
    ProviderCheckResponse,
    ProviderInfo,
    ProviderModelsResponse,
    ProvidersResponse,
)
from src.application import config as app_config
from src.gateways import Style, Thinking, apply_thinking
from src.services.llm.base import response_error_message
from src.services.llm.ollama import (
    can_reuse_ollama_key,
    is_ollama_cloud_host,
    is_ollama_cloud_mode,
    is_secure_ollama_url,
    ollama_api_url,
    ollama_auth_headers,
)
from src.services.llm.openai import openai_chat_url, openai_models_url


def list_providers() -> ProvidersResponse:
    config = app_config.get_config()
    ollama_cloud = is_ollama_cloud_mode(config.ollama_mode, config.ollama_base_url)
    ollama_configured = bool(config.ollama_base_url.strip()) and (
        bool(config.ollama_api_key.strip()) and is_secure_ollama_url(config.ollama_base_url) if ollama_cloud else True
    )
    providers = [
        ProviderInfo(
            name="ollama",
            configured=ollama_configured,
            default_model=config.ollama_model,
        ),
        ProviderInfo(
            name="gemini",
            configured=bool(config.gemini_api_key),
            default_model=config.gemini_model,
        ),
        ProviderInfo(
            name="openrouter",
            configured=bool(config.openrouter_api_key),
            default_model=config.openrouter_model,
        ),
        ProviderInfo(
            name="openai",
            configured=bool(config.openai_api_key and config.openai_base_url.strip()),
            default_model=config.openai_model,
        ),
    ]
    return ProvidersResponse(providers=providers, default_provider=config.llm_provider)


def _extract_ollama_username(payload: object) -> str:
    if not isinstance(payload, dict):
        return ""
    for key in ("name", "Name", "email", "Email"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def get_ollama_account(
    *,
    ollama_base_url: str | None = None,
    ollama_mode: str | None = None,
) -> OllamaAccountResponse:
    """Return the account authenticated by the configured Ollama daemon or API key."""
    config = app_config.get_config()
    base_url = (ollama_base_url if ollama_base_url is not None else config.ollama_base_url).strip()
    if not base_url:
        return OllamaAccountResponse(
            signed_in=False,
            detail="Ollama base URL is not configured",
        )
    mode = ollama_mode if ollama_mode is not None else config.ollama_mode
    cloud_mode = is_ollama_cloud_mode(mode, base_url)
    can_reuse_saved_key = can_reuse_ollama_key(base_url, config.ollama_base_url, config.ollama_mode)
    if cloud_mode and not can_reuse_saved_key:
        return OllamaAccountResponse(
            signed_in=False,
            detail="Use the configured HTTPS host to reuse the saved Ollama API key.",
        )
    headers = ollama_auth_headers(config.ollama_api_key, base_url) if cloud_mode else {}
    if cloud_mode and not headers:
        return OllamaAccountResponse(
            signed_in=False,
            detail="Ollama API key is not configured",
        )
    try:
        me_url = ollama_api_url(base_url, "me")
        response = httpx.post(me_url, headers=headers, timeout=10.0) if headers else httpx.post(me_url, timeout=5.0)
        if response.status_code in {401, 403}:
            return OllamaAccountResponse(
                signed_in=False,
                detail="Invalid API key" if headers else "Not signed in",
            )
        response.raise_for_status()
        username = _extract_ollama_username(response.json())
        if not username:
            return OllamaAccountResponse(
                signed_in=False,
                detail="Ollama did not return an account name",
            )
        return OllamaAccountResponse(signed_in=True, username=username)
    except (httpx.HTTPError, OSError, ValueError) as error:
        return OllamaAccountResponse(
            signed_in=False,
            detail=f"Account unavailable: {error}",
        )


def _model_items(payload: object, key: str) -> list[object]:
    items = payload.get(key) if isinstance(payload, dict) else None
    return items if isinstance(items, list) else []


def list_provider_models(provider: str) -> ProviderModelsResponse:
    """Return the list of available model ids for *provider*.

    Ollama: pulled from ``/api/tags`` on the configured base URL.
    Gemini: ``GET /v1beta/models`` (requires the API key).
    OpenRouter: ``GET /api/v1/models`` (requires the API key).
    OpenAI-compatible: ``GET <openai_base_url>/models``.

    On any network/parse failure we return an empty list rather than
    raising — the GUI can still let the user type a model name manually.
    """
    config = app_config.get_config()
    provider = provider.lower().strip()
    try:
        if provider == "ollama":
            base_url = config.ollama_base_url.strip()
            if not base_url:
                return ProviderModelsResponse(provider="ollama", models=[])
            cloud_mode = is_ollama_cloud_mode(config.ollama_mode, base_url)
            headers = ollama_auth_headers(config.ollama_api_key, base_url) if cloud_mode else {}
            if cloud_mode and not headers:
                return ProviderModelsResponse(provider="ollama", models=[])
            tags_url = ollama_api_url(base_url, "tags")
            response = httpx.get(tags_url, headers=headers, timeout=10.0) if headers else httpx.get(tags_url, timeout=5.0)
            response.raise_for_status()
            payload = response.json()
            return ProviderModelsResponse(
                provider="ollama",
                models=sorted(
                    {
                        str(item.get("name", "")).strip()
                        for item in _model_items(payload, "models")
                        if isinstance(item, dict) and item.get("name")
                    }
                ),
            )
        if provider == "gemini":
            if not config.gemini_api_key:
                return ProviderModelsResponse(provider="gemini", models=[])
            response = httpx.get(
                "https://generativelanguage.googleapis.com/v1beta/models",
                params={"key": config.gemini_api_key},
                timeout=10.0,
            )
            response.raise_for_status()
            payload = response.json()
            return ProviderModelsResponse(
                provider="gemini",
                models=sorted(
                    {
                        str(item.get("name", "")).replace("models/", "").strip()
                        for item in _model_items(payload, "models")
                        if isinstance(item, dict) and item.get("name")
                    }
                ),
            )
        if provider in {"openrouter", "openai"}:
            api_key = getattr(config, f"{provider}_api_key")
            if not api_key:
                return ProviderModelsResponse(provider=provider, models=[], issue="unconfigured")
            if provider == "openrouter":
                models_url = "https://openrouter.ai/api/v1/models"
            else:
                if not config.openai_base_url.strip():
                    return ProviderModelsResponse(provider=provider, models=[], issue="unconfigured")
                models_url = openai_models_url(config.openai_base_url)
            response = httpx.get(
                models_url,
                headers={"Authorization": f"Bearer {api_key}"},
                timeout=10.0,
            )
            response.raise_for_status()
            payload = response.json()
            models = sorted(
                {
                    item["id"].strip()
                    for item in _model_items(payload, "data")
                    if isinstance(item, dict) and isinstance(item.get("id"), str) and item["id"].strip()
                }
            )
            return ProviderModelsResponse(provider=provider, models=models, issue=None if models else "empty")
    except httpx.HTTPStatusError as error:
        result = ProviderModelsResponse(provider=provider, models=[])
        match error.response.status_code:
            case 401:
                result.issue = "unauthorized"
            case 403:
                result.issue = "forbidden"
            case 404:
                result.issue = "unsupported"
            case 429:
                result.issue = "rate_limited"
            case status if 500 <= status < 600:
                result.issue = "gateway"
            case _:
                result.issue = "unavailable"
        return result
    except httpx.HTTPError, OSError, ValueError:
        return ProviderModelsResponse(provider=provider, models=[], issue="unavailable")
    return ProviderModelsResponse(provider=provider, models=[])


def check_provider_runtime(
    provider: str,
    *,
    ollama_mode: str | None = None,
    ollama_base_url: str | None = None,
    ollama_api_key: str | None = None,
    gemini_api_key: str | None = None,
    openrouter_api_key: str | None = None,
    openai_base_url: str | None = None,
    openai_api_key: str | None = None,
    openai_model: str | None = None,
    openai_thinking: Thinking | None = None,
    openai_thinking_style: Style | None = None,
    openai_extra_body: str | None = None,
) -> ProviderCheckResponse:
    """Synchronously verify a provider is reachable."""
    config = app_config.get_config()
    provider = provider.lower().strip()
    if provider == "ollama":
        base_url = (ollama_base_url if ollama_base_url is not None else config.ollama_base_url).strip()
        if not base_url:
            raise ExternalServiceError("Ollama base URL is not configured.")
        mode = ollama_mode if ollama_mode is not None else config.ollama_mode
        cloud_mode = is_ollama_cloud_mode(mode, base_url)
        explicit_api_key = ollama_api_key.strip() if ollama_api_key is not None else ""
        if cloud_mode:
            if explicit_api_key:
                if not is_secure_ollama_url(base_url):
                    raise ExternalServiceError("Ollama Cloud requires HTTPS.")
                api_key = explicit_api_key
            elif config.ollama_api_key.strip():
                if not can_reuse_ollama_key(base_url, config.ollama_base_url, config.ollama_mode):
                    raise ExternalServiceError("Enter an Ollama API key to test a different or non-HTTPS host.")
                api_key = config.ollama_api_key.strip()
            else:
                raise ExternalServiceError("Ollama API key is not configured.")
        else:
            api_key = ""
        headers = ollama_auth_headers(api_key, base_url)
        me_url = ollama_api_url(base_url, "me")
        try:
            response = httpx.post(me_url, headers=headers, timeout=10.0) if headers else httpx.post(me_url, timeout=5.0)
            if response.status_code in {401, 403}:
                if headers:
                    raise ExternalServiceError("Ollama API key is invalid.")
                raise ExternalServiceError("Ollama is not signed in.")
            if headers and response.status_code in {404, 405} and not is_ollama_cloud_host(base_url):
                tags_response = httpx.get(ollama_api_url(base_url, "tags"), headers=headers, timeout=10.0)
                tags_response.raise_for_status()
                return ProviderCheckResponse(provider=provider, ok=True)
            response.raise_for_status()
            username = _extract_ollama_username(response.json())
            if not username:
                raise ExternalServiceError("Ollama did not return an account name.")
        except ExternalServiceError:
            raise
        except httpx.HTTPStatusError as error:
            detail = response_error_message(error.response)
            if api_key:
                detail = detail.replace(api_key, "[redacted]")
            raise ExternalServiceError(f"Ollama check failed (HTTP {error.response.status_code}): {detail}") from error
        except (httpx.HTTPError, OSError, ValueError) as error:
            prefix = "Ollama check failed" if headers else "Ollama is unreachable"
            raise ExternalServiceError(f"{prefix}: {error}") from error
        return ProviderCheckResponse(provider=provider, ok=True)
    if provider == "gemini":
        api_key = gemini_api_key or config.gemini_api_key
        if not api_key:
            raise ExternalServiceError("Gemini API key is not configured.")
        try:
            response = httpx.get(
                "https://generativelanguage.googleapis.com/v1beta/models",
                params={"key": api_key},
                timeout=10.0,
            )
            response.raise_for_status()
        except (httpx.HTTPError, OSError) as error:
            raise ExternalServiceError(f"Gemini check failed: {error}") from error
        return ProviderCheckResponse(provider=provider, ok=True)
    if provider == "openrouter":
        api_key = openrouter_api_key or config.openrouter_api_key
        if not api_key:
            raise ExternalServiceError("OpenRouter API key is not configured.")
        try:
            response = httpx.get(
                "https://openrouter.ai/api/v1/key",
                headers={"Authorization": f"Bearer {api_key}"},
                timeout=10.0,
            )
            response.raise_for_status()
        except (httpx.HTTPError, OSError) as error:
            raise ExternalServiceError(f"OpenRouter check failed: {error}") from error
        return ProviderCheckResponse(provider=provider, ok=True)
    if provider == "openai":
        base_url = (openai_base_url or config.openai_base_url).strip()
        api_key = openai_api_key or config.openai_api_key
        model = openai_model or config.openai_model
        if not base_url:
            raise ExternalServiceError("OpenAI-compatible base URL is not configured.")
        if not api_key:
            raise ExternalServiceError("OpenAI-compatible API key is not configured.")
        payload = {"model": model, "messages": [{"role": "user", "content": "Hi"}], "max_tokens": 1, "stream": False}
        try:
            apply_thinking(
                payload,
                base_url,
                openai_thinking or config.openai_thinking,
                openai_thinking_style or config.openai_thinking_style,
                config.openai_extra_body if openai_extra_body is None else openai_extra_body,
            )
        except ValueError as error:
            raise ExternalServiceError(str(error)) from error
        try:
            response = httpx.post(
                openai_chat_url(base_url),
                headers={"Authorization": f"Bearer {api_key}"},
                json=payload,
                timeout=30.0,
            )
            response.raise_for_status()
        except httpx.HTTPStatusError as error:
            detail = response_error_message(error.response).replace(api_key, "[redacted]")
            if "degraded" in detail.lower():
                detail = f"Model '{model}' is temporarily unavailable (DEGRADED). Choose another model or try again later."
            raise ExternalServiceError(f"OpenAI-compatible check failed (HTTP {error.response.status_code}): {detail}") from error
        except (httpx.HTTPError, OSError) as error:
            raise ExternalServiceError(f"OpenAI-compatible check failed: {error}") from error
        return ProviderCheckResponse(provider=provider, ok=True)
    raise ExternalServiceError(f"Unknown provider: {provider}")
