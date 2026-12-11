"""Telegram notification helper.

Notifications are enabled only when ``TELEGRAM_ENABLED`` is true and both
``TELEGRAM_BOT_TOKEN`` and ``TELEGRAM_CHAT_ID`` are configured. Callers can
invoke ``send()`` unconditionally; disabled notifications are a no-op. All
network errors are swallowed and logged at warning level.
"""

from __future__ import annotations

import html
import os
import time
from datetime import datetime
from typing import Any

import httpx2 as httpx

from src.config import config
from src.utils.logging import get_logger

_logger = get_logger()

_SEND_MESSAGE_PATH = "/bot{token}/sendMessage"
_DEFAULT_TIMEOUT_SECONDS = 10.0


def format_status(status: str) -> str:
    """Render run status as a compact Telegram-friendly icon."""
    return {"Success": "✔️", "Failed": "❌"}.get(status, status)


def format_run_footer(started_at: float) -> str:
    """Build the trailing timestamp + runtime block for run notifications.

    Format: ``Start: YYYY-MM-DD HH:MM\\nFinish: YYYY-MM-DD HH:MM\\nRuntime: <duration>``.
    """
    now = time.time()
    start_timestamp = datetime.fromtimestamp(started_at).strftime("%Y-%m-%d %H:%M")
    finish_timestamp = datetime.fromtimestamp(now).strftime("%Y-%m-%d %H:%M")
    runtime = max(0, int(now - started_at))
    return f"Start: {start_timestamp}\nFinish: {finish_timestamp}\nRuntime: {_format_runtime(runtime)}"


def _format_runtime(seconds: int) -> str:
    """Format a duration using only non-zero units, down to seconds."""
    days, remainder = divmod(seconds, 24 * 60 * 60)
    hours, remainder = divmod(remainder, 60 * 60)
    minutes, seconds = divmod(remainder, 60)
    parts = [
        f"{days}d" if days else "",
        f"{hours}h" if hours else "",
        f"{minutes}m" if minutes else "",
        f"{seconds}s" if seconds or not (days or hours or minutes) else "",
    ]
    return " ".join(part for part in parts if part)


def send_run_notification(
    *,
    status: str,
    task: str,
    novel: str,
    detail: str,
    started_at: float,
    stats: str | None = None,
    usage: str | None = None,
) -> bool:
    """Send the shared plain-text completion message used by background jobs."""
    notifier = get_notifier()
    lines = [
        f"Status: {format_status(status)}",
        f"Task: {task}",
        f"Novel: {notifier.escape(novel or 'novel')}",
        f"Detail: {notifier.escape(detail)}",
    ]
    if stats:
        lines.append(f"Stats: {stats}")
    if usage:
        lines.append(f"Usage: {notifier.escape(usage)}")
    lines.append(format_run_footer(started_at))
    return notifier.send("\n".join(lines))


class TelegramNotifier:
    """Send plain-text or HTML messages to a single Telegram chat."""

    def __init__(
        self,
        *,
        bot_token: str,
        chat_id: str,
        api_base: str = "https://api.telegram.org",
        parse_mode: str = "HTML",
        silent: bool = False,
        timeout_seconds: float = _DEFAULT_TIMEOUT_SECONDS,
        client: httpx.Client | None = None,
    ) -> None:
        if not bot_token or not chat_id:
            raise ValueError("TelegramNotifier requires both bot_token and chat_id.")
        self._bot_token = bot_token
        self._chat_id = chat_id
        self._api_base = api_base.rstrip("/")
        self._parse_mode = parse_mode or ""
        self._silent = silent
        self._timeout_seconds = timeout_seconds
        self._client = client

    @property
    def is_configured(self) -> bool:
        return True

    def send(self, message: str, *, silent: bool | None = None) -> bool:
        """Post ``message`` to the configured chat. Returns True on success.

        Never raises: any HTTP, network, or serialisation error is logged
        at warning level and the method returns False.
        """
        if not message:
            return False
        if os.getenv("PYTEST_CURRENT_TEST") and self._client is None:
            _logger.info("Telegram notification suppressed during pytest.")
            return False

        url = f"{self._api_base}{_SEND_MESSAGE_PATH.format(token=self._bot_token)}"
        payload: dict[str, Any] = {
            "chat_id": self._chat_id,
            "text": message,
            "disable_web_page_preview": True,
        }
        if self._parse_mode:
            payload["parse_mode"] = self._parse_mode
        effective_silent = self._silent if silent is None else silent
        if effective_silent:
            payload["disable_notification"] = True

        try:
            if self._client is not None:
                response = self._client.post(url, json=payload, timeout=self._timeout_seconds)
            else:
                with httpx.Client(timeout=self._timeout_seconds) as client:
                    response = client.post(url, json=payload)
        except httpx.HTTPError as exc:
            _logger.warning("Telegram notification failed (network error): %s", exc)
            return False
        except Exception as exc:  # noqa: BLE001 - defensive: never crash the caller
            _logger.warning("Telegram notification failed (unexpected error): %s", exc)
            return False

        if response.status_code >= 400:
            _logger.warning(
                "Telegram API returned %s: %s",
                response.status_code,
                _safe_truncate(response.text, 200),
            )
            return False
        return True

    @staticmethod
    def escape(text: str) -> str:
        """Escape user text for Telegram's HTML parse mode."""
        return html.escape(text, quote=False)


class _NullNotifier:
    """Stand-in used when Telegram is not configured. All sends are no-ops."""

    @property
    def is_configured(self) -> bool:
        return False

    def send(self, message: str, *, silent: bool | None = None) -> bool:
        return False

    @staticmethod
    def escape(text: str) -> str:
        return text


_NOTIFIER: TelegramNotifier | _NullNotifier | None = None
_NOTIFIER_CONFIG_ID: int | None = None


def get_notifier() -> TelegramNotifier | _NullNotifier:
    """Return a notifier cached for the active configuration snapshot."""
    from src.config import get_active_config

    global _NOTIFIER, _NOTIFIER_CONFIG_ID
    cache_key = id(get_active_config()) if config.__class__.__name__ == "_ConfigProxy" else id(config)
    if _NOTIFIER is not None and cache_key == _NOTIFIER_CONFIG_ID:
        return _NOTIFIER
    if config.telegram_enabled and config.telegram_bot_token and config.telegram_chat_id:
        _NOTIFIER = TelegramNotifier(
            bot_token=config.telegram_bot_token,
            chat_id=config.telegram_chat_id,
            api_base=config.telegram_api_base,
            parse_mode=config.telegram_parse_mode,
            silent=config.telegram_silent,
            timeout_seconds=config.telegram_timeout_seconds,
        )
    else:
        _NOTIFIER = _NullNotifier()
    _NOTIFIER_CONFIG_ID = cache_key
    return _NOTIFIER


def reset_notifier_cache() -> None:
    """Drop the cached notifier (used by tests to pick up env changes)."""
    global _NOTIFIER, _NOTIFIER_CONFIG_ID
    _NOTIFIER = None
    _NOTIFIER_CONFIG_ID = None


def _safe_truncate(text: str, limit: int) -> str:
    text = text or ""
    if len(text) <= limit:
        return text
    return text[:limit] + "…"
