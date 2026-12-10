"""
LLM Service — Abstract base class for provider implementations.

All providers inherit from this class and implement `_do_generate()`.
Shared logic (HTTP client, retry, logging) lives here.
"""

import logging
import re
import time
from abc import ABC, abstractmethod
from typing import Any

import httpx2 as httpx

from src.config import config
from src.services.llm.cancellation import check_cancelled, wait_for_retry
from src.services.llm.usage import record_response_usage
from src.services.logger import log_api_request_received, log_api_request_sent, log_error

STRUCTURED_JSON_CALL_TYPES = {"learn", "address", "review", "localize"}
TRANSLATION_CALL_TYPES = {"translate", "summarize", "localize"}
JOB_LOGGER_NAME = "novel_ai_trans.job"
_job_logger = logging.getLogger(JOB_LOGGER_NAME)
_job_logger.setLevel(logging.INFO)
_RETRYABLE_ERROR_MARKERS = (
    "429",
    "503",
    "500",
    "rate",
    "resource_exhausted",
    "internal",
    "timeout",
    "timed out",
    "connect",
    "connection",
    "network",
    "degraded",
)
_BACKOFF_DELAYS: tuple[float, ...] = (5, 10, 20)
_RETRY_IN_SECONDS_RE = re.compile(r"retry in (\d+(?:\.\d+)?)s", re.IGNORECASE)
_THINK_TAG_RE = re.compile(r"^<think>.*?</think>\s*", re.DOTALL)


def strip_reasoning_prefix(content: str) -> str:
    """Strip inline thought blocks emitted by some reasoning models in ``content``."""
    cleaned = content.strip()
    if cleaned.startswith("<|channel>thought") and "<channel|>" in cleaned:
        cleaned = cleaned.partition("<channel|>")[2].strip()
    if cleaned.startswith("<think>"):
        cleaned = _THINK_TAG_RE.sub("", cleaned).strip()
    return cleaned


class _RateLimitError(RuntimeError):
    """HTTP 429 error carrying an optional server-suggested retry delay."""

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


def _parse_retry_after(response: httpx.Response, error_msg: str) -> float | None:
    """Extract a bounded retry delay in seconds from headers or error text."""
    header = response.headers.get("Retry-After") if hasattr(response, "headers") else None
    raw_seconds: float | None = None
    if isinstance(header, str) and header.strip():
        try:
            raw_seconds = float(header.strip())
        except ValueError:
            raw_seconds = None
    if raw_seconds is None:
        match = _RETRY_IN_SECONDS_RE.search(error_msg)
        if match is not None:
            raw_seconds = float(match.group(1))
    if raw_seconds is None or raw_seconds <= 0:
        return None
    return min(max(raw_seconds + 1.0, 1.0), 120.0)


def response_error_message(response: httpx.Response) -> str:
    """Read OpenAI errors and NVIDIA problem details, with a plain-text fallback."""
    try:
        data = response.json()
    except ValueError:
        return response.text.strip()[:500] or response.reason_phrase
    if isinstance(data, dict):
        error = data.get("error")
        message = error.get("message") if isinstance(error, dict) else error
        message = message or data.get("detail") or data.get("message") or data.get("title")
        if message:
            return str(message)[:500]
    return str(data)[:500]


class BaseProvider(ABC):
    """Base class for LLM providers."""

    _RATE_LIMIT_BACKOFF_DELAYS: tuple[float, ...] = _BACKOFF_DELAYS

    def __init__(
        self,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ):
        # Explicit constructor values are useful for one-off providers and tests.
        # Normal factory-created providers choose a profile for every call below.
        self._temperature_override = temperature
        self._max_tokens_override = max_tokens
        self.temperature = temperature if temperature is not None else config.translation_temperature
        self.max_tokens = max_tokens if max_tokens is not None else config.translation_max_tokens
        self._client: httpx.Client | None = None

    def generation_temperature(self, call_type: str) -> float:
        """Return the temperature for the purpose of this LLM call."""
        if self._temperature_override is not None:
            return self._temperature_override
        if call_type in TRANSLATION_CALL_TYPES:
            return config.translation_temperature
        return config.llm_temperature

    def generation_max_tokens(self, call_type: str) -> int:
        """Return the output-token limit for the purpose of this LLM call."""
        if self._max_tokens_override is not None:
            return self._max_tokens_override
        if call_type in TRANSLATION_CALL_TYPES:
            return config.translation_max_tokens
        return config.llm_max_tokens

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Provider identifier (e.g., 'ollama', 'gemini')."""
        ...

    @property
    def _client_instance(self) -> httpx.Client:
        """Lazy-init HTTP client."""
        if self._client is None:
            self._client = httpx.Client(timeout=300.0)
        return self._client

    def generate(self, system_prompt: str, user_prompt: str, call_type: str) -> str:
        """Generate text with auto-retry on rate limits."""
        max_retries = config.max_retries

        for attempt in range(max_retries + 1):
            check_cancelled()
            try:
                message = f"Calling {self.provider_name} ({call_type})..."
                _job_logger.info(
                    message,
                    extra={
                        "presentation_event": "llm_call_started",
                        "provider": self.provider_name,
                        "call_type": call_type,
                    },
                )
                started = time.monotonic()
                result = self._do_generate(system_prompt, user_prompt, call_type)
                _job_logger.info(
                    "Done %s (%s) in %.1fs",
                    self.provider_name,
                    call_type,
                    time.monotonic() - started,
                    extra={
                        "presentation_event": "llm_call_completed",
                        "provider": self.provider_name,
                        "call_type": call_type,
                    },
                )
                return result
            except (RuntimeError, httpx.HTTPError) as e:
                error_msg = self._format_generation_error(e)
                log_error(
                    context=f"LLM API Error (provider: {self.provider_name}, type: {call_type})",
                    error=e,
                    attempt=attempt + 1,
                    max_retries=max_retries,
                )
                is_retryable = self._is_retryable_generation_error(e, error_msg)

                if is_retryable and attempt < max_retries:
                    delay = self._retry_delay(e, error_msg, attempt)
                    _job_logger.info(
                        "%s (%s) failed: %s. Retrying in %ss (%s/%s)...",
                        self.provider_name,
                        call_type,
                        error_msg,
                        delay,
                        attempt + 1,
                        max_retries,
                        extra={
                            "presentation_event": "llm_retry",
                            "provider": self.provider_name,
                            "delay": delay,
                            "attempt": attempt + 1,
                            "max_retries": max_retries,
                        },
                    )
                    wait_for_retry(delay)
                    continue
                if isinstance(e, httpx.HTTPError):
                    raise RuntimeError(f"{self.provider_name} API error ({call_type}): {error_msg}") from e
                raise

        raise RuntimeError(f"{self.provider_name} API error: exhausted retries without a response")

    def _format_generation_error(self, error: RuntimeError | httpx.HTTPError) -> str:
        message = str(error).strip()
        if isinstance(error, httpx.TimeoutException):
            return f"{type(error).__name__}: request timed out"
        if isinstance(error, httpx.HTTPError):
            return f"{type(error).__name__}: {message or 'request failed'}"
        return message or type(error).__name__

    def _is_retryable_generation_error(self, error: RuntimeError | httpx.HTTPError, error_msg: str) -> bool:
        if isinstance(error, httpx.HTTPError):
            return True
        lowered = error_msg.lower()
        return any(marker in lowered for marker in _RETRYABLE_ERROR_MARKERS)

    def _retry_delay(self, error: RuntimeError | httpx.HTTPError, error_msg: str, attempt: int) -> float:
        if isinstance(error, _RateLimitError) and error.retry_after is not None:
            return error.retry_after
        lowered = error_msg.lower()
        is_rate_limit = isinstance(error, _RateLimitError) or any(
            marker in lowered for marker in ("429", "rate", "resource_exhausted")
        )
        delays = self._RATE_LIMIT_BACKOFF_DELAYS if is_rate_limit else _BACKOFF_DELAYS
        return delays[min(attempt, len(delays) - 1)]

    @abstractmethod
    def _do_generate(self, system_prompt: str, user_prompt: str, call_type: str) -> str:
        """Make the actual API call. Must be implemented by subclasses."""
        ...

    def _log_request_sent(
        self,
        call_type: str,
        url: str,
        request_body: dict,
    ) -> str:
        """Log the API request immediately when sent. Returns call_id."""
        return log_api_request_sent(
            call_type=call_type,
            provider=self.provider_name,
            url=url,
            request_body=request_body,
        )

    def _log_request_received(
        self,
        call_id: str,
        call_type: str,
        url: str,
        response_body: dict,
        status_code: int,
        duration_ms: float,
        *,
        model: str = "",
        base_url: str = "",
    ):
        """Log the API response after it arrives and record token/cost usage."""
        log_api_request_received(
            call_id=call_id,
            call_type=call_type,
            provider=self.provider_name,
            url=url,
            response_body=response_body,
            status_code=status_code,
            duration_ms=duration_ms,
        )
        record_response_usage(
            provider=self.provider_name,
            model=model,
            base_url=base_url,
            response_body=response_body,
        )

    def _extract_text_content(self, content: Any) -> str:
        """Validate, strip inline reasoning, and return non-empty response text."""
        if not isinstance(content, str) or not content.strip():
            raise RuntimeError(f"{self.provider_name} returned no content")
        cleaned = strip_reasoning_prefix(content)
        if not cleaned:
            raise RuntimeError(f"{self.provider_name} returned no content")
        return cleaned

    def _check_response(self, response: httpx.Response):
        """Check HTTP response and raise a readable error if it failed."""
        if response.is_success:
            return

        error_msg = response_error_message(response)
        message = f"{self.provider_name} API error ({response.status_code}): {error_msg}"
        if response.status_code == 429:
            raise _RateLimitError(message, retry_after=_parse_retry_after(response, error_msg))
        raise RuntimeError(message)

    def close(self):
        """Close the HTTP client."""
        if self._client is not None:
            self._client.close()
            self._client = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
