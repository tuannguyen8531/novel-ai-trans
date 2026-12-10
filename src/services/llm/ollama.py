"""Ollama provider — local LLM via HTTP API."""

import time

from src.config import config
from src.services.llm.base import STRUCTURED_JSON_CALL_TYPES, BaseProvider


class OllamaProvider(BaseProvider):
    @property
    def provider_name(self) -> str:
        return "ollama"

    def _do_generate(self, system_prompt: str, user_prompt: str, call_type: str) -> str:
        url = f"{config.ollama_base_url}/api/chat"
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
            base_url=config.ollama_base_url,
        )

        return self._extract_text_content(data.get("message", {}).get("content"))
