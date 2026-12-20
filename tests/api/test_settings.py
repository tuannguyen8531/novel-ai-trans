"""Tests for API settings and settings.json persistence."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.api.auth import Principal
from src.api.routes.system import persist_provider_settings
from src.api.schemas import ProviderSettingsPatch
from src.api.services.settings import config_to_settings_dict, persist_config_to_settings
from src.application import config as app_config
from src.application.errors import ApplicationValidationError
from src.config import Config


def test_settings_dict_excludes_secrets():
    values = config_to_settings_dict(
        Config(ollama_api_key="ollama-secret", gemini_api_key="secret", openai_api_key="sk-secret", telegram_bot_token="token")
    )
    assert "ollama_api_key" not in values
    assert "gemini_api_key" not in values
    assert "openai_api_key" not in values
    assert "telegram_bot_token" not in values
    assert values["target_language"] == "vi"


def test_persist_settings_writes_atomically_and_preserves_unknown_keys(tmp_path: Path):
    path = tmp_path / "settings.json"
    path.write_text('{"custom": "preserved", "target_language": "vi"}\n', encoding="utf-8")

    changed = persist_config_to_settings(Config(target_language="en"), path)

    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["custom"] == "preserved"
    assert data["target_language"] == "en"
    assert "target_language" in changed
    assert not list(tmp_path.glob(".*.tmp"))


def test_persist_settings_can_limit_fields(tmp_path: Path):
    path = tmp_path / "settings.json"
    persist_config_to_settings(
        Config(target_language="en", chunk_size=2200),
        path,
        field_names={"target_language"},
    )
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data == {"target_language": "en"}


def test_provider_persistence_keeps_openai_secret_out_of_json_and_preserves_blank_key(tmp_path, monkeypatch):
    settings_path = tmp_path / "settings.json"
    env_path = tmp_path / ".env"
    monkeypatch.setattr("src.api.routes.system.DEFAULT_SETTINGS_PATH", settings_path)
    monkeypatch.setattr("src.api.routes.system.DEFAULT_ENV_PATH", env_path)
    original = app_config.get_config()
    app_config.set_default(Config())
    try:
        principal = Principal(authenticated=True, source="local")
        payload = ProviderSettingsPatch(
            llm_provider="openai",
            fallback_provider="ollama",
            ollama_base_url="http://localhost:11434",
            ollama_model="qwen3:8b",
            gemini_model="gemini-2.5-flash",
            openrouter_model="qwen/qwen3-8b",
            openai_base_url="https://api.tokenrouter.com/v1",
            openai_model="custom/model",
            openai_api_key="sk-secret",
            openrouter_thinking="enabled",
            openai_thinking="disabled",
            openai_thinking_style="deepseek",
            openai_extra_body='{"top_p":0.8}',
        )
        persist_provider_settings(payload, principal)
        assert app_config.get_config().openai_api_key == "sk-secret"
        assert json.loads(settings_path.read_text())["openai_base_url"] == "https://api.tokenrouter.com/v1"
        assert json.loads(settings_path.read_text())["openai_model"] == "custom/model"
        assert "sk-secret" not in settings_path.read_text()
        assert "OPENAI_API_KEY=sk-secret" in env_path.read_text()
        saved = Config.from_env(settings_path)
        assert saved.openrouter_thinking == "enabled"
        assert saved.openai_thinking == "disabled"
        assert saved.openai_thinking_style == "deepseek"
        assert saved.openai_extra_body == '{"top_p":0.8}'
        assert "gateways" not in json.loads(settings_path.read_text())
        payload.openai_api_key = ""
        persist_provider_settings(payload, principal)
        assert app_config.get_config().openai_api_key == "sk-secret"
    finally:
        app_config.set_default(original)


def test_provider_persistence_handles_ollama_mode_and_preserves_api_key(tmp_path, monkeypatch):
    settings_path = tmp_path / "settings.json"
    env_path = tmp_path / ".env"
    monkeypatch.setattr("src.api.routes.system.DEFAULT_SETTINGS_PATH", settings_path)
    monkeypatch.setattr("src.api.routes.system.DEFAULT_ENV_PATH", env_path)
    original = app_config.get_config()
    app_config.set_default(Config())
    try:
        principal = Principal(authenticated=True, source="local")
        payload = ProviderSettingsPatch(
            llm_provider="ollama",
            fallback_provider="",
            ollama_mode="cloud",
            ollama_base_url="https://ollama.com",
            ollama_model="gemma4:31b",
            ollama_api_key="ollama-secret",
            gemini_model="gemini-2.5-flash",
            openrouter_model="qwen/qwen3-8b",
        )
        persist_provider_settings(payload, principal)
        assert app_config.get_config().ollama_mode == "cloud"
        assert app_config.get_config().ollama_api_key == "ollama-secret"
        assert json.loads(settings_path.read_text())["ollama_mode"] == "cloud"
        assert "ollama-secret" not in settings_path.read_text()
        assert "OLLAMA_API_KEY=ollama-secret" in env_path.read_text()

        payload.ollama_base_url = "https://proxy.example.com"
        payload.ollama_api_key = " "
        with pytest.raises(ApplicationValidationError, match="new cloud URL"):
            persist_provider_settings(payload, principal)
        assert app_config.get_config().ollama_base_url == "https://ollama.com"
        assert json.loads(settings_path.read_text())["ollama_base_url"] == "https://ollama.com"
        payload.ollama_base_url = "http://proxy.example.com"
        payload.ollama_api_key = "replacement"
        with pytest.raises(ApplicationValidationError, match="HTTPS"):
            persist_provider_settings(payload, principal)
        assert "replacement" not in env_path.read_text()

        # Switching back to local persists ollama_mode="local" while preserving OLLAMA_API_KEY in memory and .env.
        payload.ollama_mode = "local"
        payload.ollama_base_url = "http://localhost:11434"
        payload.ollama_api_key = ""
        persist_provider_settings(payload, principal)
        assert app_config.get_config().ollama_mode == "local"
        assert app_config.get_config().ollama_api_key == "ollama-secret"
        assert json.loads(settings_path.read_text())["ollama_mode"] == "local"
        assert "OLLAMA_API_KEY=ollama-secret" in env_path.read_text()
    finally:
        app_config.set_default(original)
