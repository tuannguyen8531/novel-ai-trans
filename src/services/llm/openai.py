"""OpenAI-compatible provider — works with OpenAI, TokenRouter, DeepSeek, Groq, and custom gateways."""

import time
from typing import Any
from urllib.parse import urlparse

from src.config import get_active_config
from src.services.llm.base import STRUCTURED_JSON_CALL_TYPES, BaseProvider


def normalize_openai_base_url(base_url: str) -> str:
    """Return a clean OpenAI-compatible base URL without trailing slash or endpoint suffix."""
    cleaned = base_url.strip().rstrip("/")
    if cleaned.endswith("/chat/completions"):
        cleaned = cleaned[: -len("/chat/completions")]
    return cleaned.rstrip("/")


def openai_chat_url(base_url: str) -> str:
    """Build the ``/chat/completions`` URL from an OpenAI-compatible base URL."""
    return f"{normalize_openai_base_url(base_url)}/chat/completions"


def openai_models_url(base_url: str) -> str:
    """Build the ``/models`` URL from an OpenAI-compatible base URL."""
    return f"{normalize_openai_base_url(base_url)}/models"


def _is_ollama_openai_endpoint(url: str) -> bool:
    """Return whether *url* targets an Ollama OpenAI-compatible endpoint."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    return host in {"ollama.com", "www.ollama.com"} or parsed.port == 11434


class OpenAIProvider(BaseProvider):
    @property
    def provider_name(self) -> str:
        return "openai"

    def _do_generate(self, system_prompt: str, user_prompt: str, call_type: str) -> str:
        config = get_active_config()
        if not config.openai_base_url or not config.openai_base_url.strip():
            raise ValueError("OPENAI_BASE_URL is not configured")
        if not config.openai_api_key:
            raise ValueError("OPENAI_API_KEY is not set in .env")

        url = openai_chat_url(config.openai_base_url)
        payload: dict[str, Any] = {
            "model": config.openai_model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": self.generation_temperature(call_type),
            "max_tokens": self.generation_max_tokens(call_type),
            "stream": False,
        }
        if call_type in STRUCTURED_JSON_CALL_TYPES and _is_ollama_openai_endpoint(url):
            payload["response_format"] = {"type": "json_object"}
            payload["reasoning_effort"] = "none"
        start = time.monotonic()
        call_id = self._log_request_sent(call_type=call_type, url=url, request_body=payload)
        response = self._client_instance.post(
            url,
            json=payload,
            headers={"Authorization": f"Bearer {config.openai_api_key}"},
        )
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
        )

        choices = data.get("choices", [])
        content = choices[0].get("message", {}).get("content") if choices else None
        return self._extract_text_content(content)
