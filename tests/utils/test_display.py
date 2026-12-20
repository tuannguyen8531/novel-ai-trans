"""Tests for CLI provider connectivity display helper."""

from __future__ import annotations

from unittest.mock import Mock, patch

from src.config import Config
from src.utils.display import check_provider


def test_check_provider_ollama_local_normalizes_url_and_omits_auth_header() -> None:
    tags_resp = Mock(status_code=200)
    tags_resp.json.return_value = {"models": [{"name": "qwen3:8b"}]}
    config = Config(
        llm_provider="ollama",
        ollama_mode="local",
        ollama_base_url="http://localhost:11434/api",
        ollama_api_key="saved-cloud-key",
        ollama_model="qwen3:8b",
    )

    with patch("httpx2.get", return_value=tags_resp) as get, patch("httpx2.post") as post:
        assert check_provider(config) is True

    post.assert_not_called()
    get.assert_called_once_with("http://localhost:11434/api/tags", timeout=5.0)


def test_cloud_http_is_rejected_before_sending_credentials() -> None:
    config = Config(llm_provider="ollama", ollama_mode="cloud", ollama_base_url="http://proxy.example.com", ollama_api_key="key")
    with patch("httpx2.get") as get, patch("httpx2.post") as post:
        assert check_provider(config) is False
    post.assert_not_called()
    get.assert_not_called()


def test_check_provider_ollama_cloud_requires_api_key() -> None:
    config = Config(
        llm_provider="ollama",
        ollama_mode="cloud",
        ollama_base_url="https://ollama.com",
        ollama_api_key="",
        ollama_model="gemma4:31b",
    )

    with patch("httpx2.get") as get, patch("httpx2.post") as post:
        assert check_provider(config) is False

    get.assert_not_called()
    post.assert_not_called()


def test_check_provider_ollama_cloud_verifies_key_via_me_and_checks_tags() -> None:
    me_resp = Mock(status_code=200)
    tags_resp = Mock(status_code=200)
    tags_resp.json.return_value = {"models": [{"name": "gemma4:31b"}]}
    config = Config(
        llm_provider="ollama",
        ollama_mode="cloud",
        ollama_base_url="https://ollama.com/v1",
        ollama_api_key="cloud-secret",
        ollama_model="gemma4:31b",
    )

    with patch("httpx2.post", return_value=me_resp) as post, patch("httpx2.get", return_value=tags_resp) as get:
        assert check_provider(config) is True

    post.assert_called_once_with(
        "https://ollama.com/api/me",
        headers={"Authorization": "Bearer cloud-secret"},
        timeout=10.0,
    )
    get.assert_called_once_with(
        "https://ollama.com/api/tags",
        headers={"Authorization": "Bearer cloud-secret"},
        timeout=10.0,
    )


def test_check_provider_ollama_cloud_rejects_unauthorized_key() -> None:
    me_resp = Mock(status_code=401)
    config = Config(
        llm_provider="ollama",
        ollama_mode="cloud",
        ollama_base_url="https://ollama.com",
        ollama_api_key="bad-key",
        ollama_model="gemma4:31b",
    )

    with patch("httpx2.post", return_value=me_resp), patch("httpx2.get") as get:
        assert check_provider(config) is False

    get.assert_not_called()
