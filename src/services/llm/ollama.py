"""Ollama provider — local daemon or Ollama Cloud via native HTTP API."""

import time
from typing import Any
from urllib.parse import urlparse

from src.config import config
from src.services.llm.base import STRUCTURED_JSON_CALL_TYPES, BaseProvider

_OLLAMA_API_SUFFIXES = ("/api/chat", "/api/tags", "/api/me", "/api")


def is_ollama_cloud_host(base_url: str) -> bool:
    """Return whether *base_url* targets Ollama's hosted cloud API."""
    host = (urlparse(base_url.strip()).hostname or "").lower()
    return host == "ollama.com" or host.endswith(".ollama.com")


def is_ollama_cloud_mode(mode: Any, base_url: str = "") -> bool:
    """Return whether Ollama should authenticate with ``OLLAMA_API_KEY``."""
    normalized = mode.strip().lower() if isinstance(mode, str) else ""
    if normalized == "cloud":
        return True
    return is_ollama_cloud_host(base_url)


def normalize_ollama_base_url(base_url: str) -> str:
    """Return a clean Ollama base URL without trailing slash or API path suffix."""
    cleaned = base_url.strip().rstrip("/")
    lowered = cleaned.lower()
    for suffix in _OLLAMA_API_SUFFIXES:
        if lowered.endswith(suffix):
            cleaned = cleaned[: -len(suffix)].rstrip("/")
            lowered = cleaned.lower()
            break
    if is_ollama_cloud_host(cleaned) and lowered.endswith("/v1"):
        cleaned = cleaned[: -len("/v1")].rstrip("/")
    return cleaned


def ollama_api_url(base_url: str, endpoint: str) -> str:
    """Build a native ``/api/<endpoint>`` URL from an Ollama base URL."""
    return f"{normalize_ollama_base_url(base_url)}/api/{endpoint.lstrip('/')}"


def is_secure_ollama_url(base_url: str) -> bool:
    parsed = urlparse(base_url.strip())
    return bool(
        parsed.scheme == "https" and parsed.hostname and parsed.username is None and not parsed.query and not parsed.fragment
    )


def can_reuse_ollama_key(target: str, saved_url: str, saved_mode: str) -> bool:
    if not is_secure_ollama_url(target):
        return False
    normalized = normalize_ollama_base_url(target)
    if is_ollama_cloud_mode(saved_mode, saved_url):
        return normalized == normalize_ollama_base_url(saved_url)
    # Local daemons do not establish trust for a custom cloud proxy.
    return normalized == "https://ollama.com"


def ollama_auth_headers(api_key: Any, base_url: str) -> dict[str, str]:
    """Return Bearer auth headers when a non-empty string *api_key* is provided."""
    key = api_key.strip() if isinstance(api_key, str) else ""
    if key and not is_secure_ollama_url(base_url):
        raise ValueError("Ollama Cloud requires HTTPS.")
    return {"Authorization": f"Bearer {key}"} if key else {}


class OllamaProvider(BaseProvider):
    @property
    def provider_name(self) -> str:
        return "ollama"

    def _do_generate(self, system_prompt: str, user_prompt: str, call_type: str) -> str:
        base_url = config.ollama_base_url.strip() if isinstance(config.ollama_base_url, str) else ""
        if not base_url:
            raise ValueError("OLLAMA_BASE_URL is not configured")
        cloud_mode = is_ollama_cloud_mode(config.ollama_mode, base_url)
        headers = ollama_auth_headers(config.ollama_api_key, base_url) if cloud_mode else {}
        if cloud_mode and not headers:
            raise ValueError("OLLAMA_API_KEY is not set in .env")

        url = ollama_api_url(base_url, "chat")
        payload = {
            "model": config.ollama_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "stream": False,
            "options": {
                "temperature": self.generation_temperature(call_type),
                "num_predict": self.generation_max_tokens(call_type),
            },
        }
        if call_type in STRUCTURED_JSON_CALL_TYPES:
            payload["format"] = "json"
            payload["think"] = False

        start = time.monotonic()
        call_id = self._log_request_sent(
            call_type=call_type,
            url=url,
            request_body=payload,
        )
        if headers:
            response = self._client_instance.post(url, json=payload, headers=headers)
        else:
            response = self._client_instance.post(url, json=payload)
        duration = (time.monotonic() - start) * 1000
        self._check_response(response)
        data = response.json()

        self._log_request_received(
            call_id=call_id,
            call_type=call_type,
            url=url,
            response_body=data,
            status_code=response.status_code,
            duration_ms=duration,
            model=config.ollama_model,
            base_url=base_url,
        )

        return self._extract_text_content(data.get("message", {}).get("content"))
