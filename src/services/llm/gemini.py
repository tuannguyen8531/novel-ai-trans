"""Gemini provider — Google AI API via HTTP."""

import time
from typing import Any

from src.config import config
from src.services.llm.base import STRUCTURED_JSON_CALL_TYPES, BaseProvider
from src.services.llm.cancellation import wait_for_retry

BLOCKED_CATEGORIES = [
    "HARM_CATEGORY_HATE_SPEECH",
    "HARM_CATEGORY_DANGEROUS_CONTENT",
    "HARM_CATEGORY_HARASSMENT",
    "HARM_CATEGORY_SEXUALLY_EXPLICIT",
]
_GEMMA4_MIN_INTERVAL_SECONDS = 4.2


def _is_gemma4_model(model: str) -> bool:
    """Return whether *model* belongs to the Gemma 4 family."""
    normalized = model.strip().lower().removeprefix("models/")
    return normalized.startswith("gemma-4")


class GeminiProvider(BaseProvider):
    _RATE_LIMIT_BACKOFF_DELAYS: tuple[float, ...] = (20.0, 40.0, 60.0)

    def __init__(self, temperature: float | None = None, max_tokens: int | None = None) -> None:
        super().__init__(temperature=temperature, max_tokens=max_tokens)
        self._last_request_at: float | None = None

    @property
    def provider_name(self) -> str:
        return "gemini"

    def _do_generate(self, system_prompt: str, user_prompt: str, call_type: str) -> str:
        if not config.gemini_api_key:
            raise ValueError("GEMINI_API_KEY is not set in .env")

        is_gemma4 = _is_gemma4_model(config.gemini_model)
        if is_gemma4 and self._last_request_at is not None:
            remaining = _GEMMA4_MIN_INTERVAL_SECONDS - (time.monotonic() - self._last_request_at)
            if remaining > 0:
                wait_for_retry(remaining)

        url = (
            f"https://generativelanguage.googleapis.com/v1beta/"
            f"models/{config.gemini_model}:generateContent"
            f"?key={config.gemini_api_key}"
        )
        generation_config: dict[str, Any] = {
            "temperature": self.generation_temperature(call_type),
            "maxOutputTokens": self.generation_max_tokens(call_type),
        }
        if call_type in STRUCTURED_JSON_CALL_TYPES:
            generation_config["responseMimeType"] = "application/json"
        if is_gemma4:
            # Suppress Gemma 4's default thought-token generation so free-tier calls stay fast.
            generation_config["thinkingConfig"] = {"thinkingLevel": "MINIMAL"}

        payload = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"parts": [{"text": user_prompt}]}],
            "generationConfig": generation_config,
            "safetySettings": [{"category": cat, "threshold": "BLOCK_NONE"} for cat in BLOCKED_CATEGORIES],
        }

        start = time.monotonic()
        self._last_request_at = start
        call_id = self._log_request_sent(
            call_type=call_type,
            url=url.split("?")[0],
            request_body=payload,
        )
        response = self._client_instance.post(url, json=payload)
        duration = (time.monotonic() - start) * 1000
        self._check_response(response)
        data = response.json()

        self._log_request_received(
            call_id=call_id,
            call_type=call_type,
            url=url.split("?")[0],
            response_body=data,
            status_code=response.status_code,
            duration_ms=duration,
            model=config.gemini_model,
        )

        candidates = data.get("candidates", [])
        if not candidates:
            block_reason = data.get("promptFeedback", {}).get("blockReason", "")
            if block_reason:
                raise RuntimeError(f"Gemini blocked: {block_reason}")
            raise RuntimeError(f"Gemini returned no candidates: {data}")
        parts = candidates[0].get("content", {}).get("parts", [])
        raw_text = "".join(p.get("text", "") for p in parts if not p.get("thought", False))
        return self._extract_text_content(raw_text)
