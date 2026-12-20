"""OpenAI-compatible provider — works with OpenAI, OpenRouter, TokenRouter, DeepSeek, Groq, and custom gateways."""

import time
from typing import Any

from src.config import get_active_config
from src.gateways import apply_thinking
from src.services.llm.base import BaseProvider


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


class OpenAIProvider(BaseProvider):
    _provider_name: str = "openai"
    _fixed_base_url: str | None = None
    _api_key_attr: str = "openai_api_key"
    _model_attr: str = "openai_model"
    _api_key_env: str = "OPENAI_API_KEY"

    @property
    def provider_name(self) -> str:
        return self._provider_name

    def _do_generate(self, system_prompt: str, user_prompt: str, call_type: str) -> str:
        config = get_active_config()
        base_url = self._fixed_base_url if self._fixed_base_url is not None else config.openai_base_url
        if not base_url or not base_url.strip():
            raise ValueError("OPENAI_BASE_URL is not configured")
        api_key = getattr(config, self._api_key_attr)
        if not api_key:
            raise ValueError(f"{self._api_key_env} is not set in .env")
        model = getattr(config, self._model_attr)

        url = openai_chat_url(base_url)
        payload: dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": self.generation_temperature(call_type),
            "max_tokens": self.generation_max_tokens(call_type),
            "stream": False,
        }

        if self.provider_name == "openrouter":
            if config.openrouter_thinking != "auto":
                payload["reasoning"] = {"enabled": config.openrouter_thinking == "enabled"}
        else:
            apply_thinking(payload, base_url, config.openai_thinking, config.openai_thinking_style, config.openai_extra_body)

        start = time.monotonic()
        call_id = self._log_request_sent(call_type=call_type, url=url, request_body=payload)
        response = self._client_instance.post(
            url,
            json=payload,
            headers={"Authorization": f"Bearer {api_key}"},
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
            model=model,
            base_url=base_url,
        )

        choices = data.get("choices", [])
        content = choices[0].get("message", {}).get("content") if choices else None
        return self._extract_text_content(content)
