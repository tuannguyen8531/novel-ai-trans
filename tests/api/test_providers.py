"""Tests for provider metadata helpers."""

from unittest.mock import Mock, patch

import httpx2 as httpx
import pytest

from src.api.errors import ExternalServiceError
from src.api.services.providers import check_provider_runtime, get_ollama_account, list_provider_models, list_providers
from src.application.config import config_scope
from src.config import Config


def test_get_ollama_account_returns_signed_in_username() -> None:
    response = Mock(status_code=200)
    response.json.return_value = {"name": "firedragon8531"}

    with config_scope(Config()), patch("src.api.services.providers.httpx.post", return_value=response) as post:
        result = get_ollama_account()

    assert result.signed_in is True
    assert result.username == "firedragon8531"
    assert result.detail is None
    assert post.call_args.args[0].endswith("/api/me")


def test_get_ollama_account_handles_signed_out_daemon() -> None:
    response = Mock(status_code=401)

    with config_scope(Config()), patch("src.api.services.providers.httpx.post", return_value=response):
        result = get_ollama_account()

    assert result.signed_in is False
    assert result.username is None
    assert result.detail == "Not signed in"


def test_check_ollama_confirms_signed_in_account() -> None:
    response = Mock(status_code=200)
    response.json.return_value = {"name": "firedragon8531"}

    with config_scope(Config()), patch("src.api.services.providers.httpx.post", return_value=response):
        result = check_provider_runtime("ollama")

    assert result.ok is True
    assert result.detail is None


def test_check_ollama_rejects_signed_out_daemon() -> None:
    response = Mock(status_code=401)

    with (
        config_scope(Config()),
        patch("src.api.services.providers.httpx.post", return_value=response),
        pytest.raises(ExternalServiceError, match="not signed in"),
    ):
        check_provider_runtime("ollama")


def test_check_ollama_reports_unreachable_daemon() -> None:
    with (
        config_scope(Config()),
        patch("src.api.services.providers.httpx.post", side_effect=OSError("connection refused")),
        pytest.raises(ExternalServiceError, match="Ollama is unreachable: connection refused"),
    ):
        check_provider_runtime("ollama")


def test_ollama_cloud_discovery_and_configured_state() -> None:
    with config_scope(Config(ollama_base_url="https://ollama.com", ollama_api_key="")):
        info = next(item for item in list_providers().providers if item.name == "ollama")
        assert info.configured is False
        assert list_provider_models("ollama").models == []
        account = get_ollama_account()
        assert account.signed_in is False
        assert account.detail == "Ollama API key is not configured"

    tags_response = Mock()
    tags_response.json.return_value = {"models": [{"name": "gemma4:31b"}, {"name": "qwen3:8b"}]}
    me_response = Mock(status_code=200)
    me_response.json.return_value = {"Name": "firedragon8531", "Email": "test@example.com"}
    with (
        config_scope(Config(ollama_base_url="https://ollama.com/v1", ollama_api_key="ollama-key")),
        patch("src.api.services.providers.httpx.get", return_value=tags_response) as get,
        patch("src.api.services.providers.httpx.post", return_value=me_response) as post,
    ):
        info = next(item for item in list_providers().providers if item.name == "ollama")
        assert info.configured is True
        assert list_provider_models("ollama").models == ["gemma4:31b", "qwen3:8b"]
        account = get_ollama_account()
        assert account.signed_in is True
        assert account.username == "firedragon8531"
    get.assert_called_once_with(
        "https://ollama.com/api/tags",
        headers={"Authorization": "Bearer ollama-key"},
        timeout=10.0,
    )
    post.assert_called_once_with(
        "https://ollama.com/api/me",
        headers={"Authorization": "Bearer ollama-key"},
        timeout=10.0,
    )


def test_get_ollama_account_local_override_ignores_saved_cloud_key() -> None:
    with (
        config_scope(Config(ollama_mode="cloud", ollama_base_url="https://ollama.com", ollama_api_key="cloud-key")),
        patch("src.api.services.providers.httpx.post", side_effect=OSError("connection refused")) as post,
    ):
        account = get_ollama_account(ollama_base_url="http://localhost:11434", ollama_mode="local")

    assert account.signed_in is False
    assert account.username is None
    assert "connection refused" in (account.detail or "")
    post.assert_called_once_with("http://localhost:11434/api/me", timeout=5.0)


def test_check_ollama_api_key_verifies_via_me_without_consuming_tokens() -> None:
    with (
        config_scope(Config(ollama_base_url="https://ollama.com", ollama_api_key="")),
        pytest.raises(ExternalServiceError, match="Ollama API key is not configured"),
    ):
        check_provider_runtime("ollama")

    ok_response = Mock(status_code=200)
    ok_response.json.return_value = {"Name": "firedragon8531"}
    with (
        config_scope(Config(ollama_base_url="http://localhost:11434")),
        patch("src.api.services.providers.httpx.post", return_value=ok_response) as post,
    ):
        res = check_provider_runtime(
            "ollama",
            ollama_base_url="https://ollama.com/api",
            ollama_api_key="new-ollama-key",
        )
        assert res.ok is True
    post.assert_called_once_with(
        "https://ollama.com/api/me",
        headers={"Authorization": "Bearer new-ollama-key"},
        timeout=10.0,
    )

    unauthorized = Mock(status_code=401)
    with (
        config_scope(Config(ollama_base_url="https://ollama.com", ollama_api_key="bad-ollama-key")),
        patch("src.api.services.providers.httpx.post", return_value=unauthorized),
        pytest.raises(ExternalServiceError, match="Ollama API key is invalid"),
    ):
        check_provider_runtime("ollama")

    failed_response = httpx.Response(
        500,
        json={"error": "upstream error: bad-ollama-key"},
        request=httpx.Request("POST", "https://ollama.com/api/me"),
    )
    with (
        config_scope(Config(ollama_base_url="https://ollama.com", ollama_api_key="bad-ollama-key")),
        patch("src.api.services.providers.httpx.post", return_value=failed_response),
        pytest.raises(ExternalServiceError) as caught,
    ):
        check_provider_runtime("ollama")
    assert "HTTP 500" in caught.value.message
    assert "[redacted]" in caught.value.message
    assert "bad-ollama-key" not in caught.value.message

    not_found = Mock(status_code=404)
    tags_ok = Mock(status_code=200)
    with (
        config_scope(Config(ollama_mode="cloud", ollama_base_url="https://ollama.example.com", ollama_api_key="proxy-key")),
        patch("src.api.services.providers.httpx.post", return_value=not_found),
        patch("src.api.services.providers.httpx.get", return_value=tags_ok) as get,
    ):
        assert check_provider_runtime("ollama").ok is True
    get.assert_called_once_with(
        "https://ollama.example.com/api/tags",
        headers={"Authorization": "Bearer proxy-key"},
        timeout=10.0,
    )


def test_saved_ollama_api_key_is_never_sent_to_untrusted_or_insecure_hosts() -> None:
    with (
        config_scope(Config(ollama_mode="cloud", ollama_base_url="https://ollama.com", ollama_api_key="secret-key")),
        patch("src.api.services.providers.httpx.post") as post,
    ):
        with pytest.raises(ExternalServiceError, match="different or non-HTTPS host"):
            check_provider_runtime("ollama", ollama_mode="cloud", ollama_base_url="https://evil.example.com")
        with pytest.raises(ExternalServiceError, match="different or non-HTTPS host"):
            check_provider_runtime("ollama", ollama_mode="cloud", ollama_base_url="http://ollama.com")
        with pytest.raises(ExternalServiceError, match="requires HTTPS"):
            check_provider_runtime(
                "ollama",
                ollama_mode="cloud",
                ollama_base_url="http://ollama.com",
                ollama_api_key="explicit-key",
            )
        with pytest.raises(ExternalServiceError, match="requires HTTPS"):
            check_provider_runtime(
                "ollama", ollama_mode="cloud", ollama_base_url="http://proxy.example.com", ollama_api_key="explicit-key"
            )
        account = get_ollama_account(ollama_mode="cloud", ollama_base_url="https://evil.example.com")
        assert account.signed_in is False
        assert "configured HTTPS host" in (account.detail or "")
    post.assert_not_called()

    # Switching from saved local mode to trusted HTTPS https://ollama.com can still reuse the stored key.
    ok_response = Mock(status_code=200)
    ok_response.json.return_value = {"Name": "firedragon8531"}
    with (
        config_scope(Config(ollama_mode="local", ollama_base_url="http://localhost:11434", ollama_api_key="secret-key")),
        patch("src.api.services.providers.httpx.post", return_value=ok_response) as post,
    ):
        assert check_provider_runtime("ollama", ollama_mode="cloud", ollama_base_url="https://ollama.com").ok is True
    post.assert_called_once_with(
        "https://ollama.com/api/me",
        headers={"Authorization": "Bearer secret-key"},
        timeout=10.0,
    )


@pytest.mark.parametrize("provider", ["openai", "openrouter", "ollama", "gemini"])
@pytest.mark.parametrize("payload", [None, {"data": None, "models": None}, {"data": 1, "models": 1}])
def test_model_discovery_handles_invalid_lists(provider, payload):
    response = Mock()
    response.json.return_value = payload
    with (
        config_scope(Config(openai_api_key="key", openrouter_api_key="key", gemini_api_key="key")),
        patch("src.api.services.providers.httpx.get", return_value=response) as get,
    ):
        assert list_provider_models(provider).models == []
        get.assert_called_once()


def test_openai_discovery_uses_saved_key_and_deduplicates_models():
    response = Mock()
    response.json.return_value = {"data": [{"id": "z/model"}, {"id": "google/gemma-4-31b-it"}, {"id": "z/model"}, {}]}
    with (
        config_scope(
            Config(
                openai_base_url="https://integrate.api.nvidia.com/v1",
                openai_api_key="saved-key",
                openai_model="google/gemma-4-31b-it",
            )
        ),
        patch("src.api.services.providers.httpx.get", return_value=response) as get,
    ):
        info = next(item for item in list_providers().providers if item.name == "openai")
        assert info.configured is True
        assert info.default_model == "google/gemma-4-31b-it"
        assert list_provider_models("openai").models == ["google/gemma-4-31b-it", "z/model"]
    get.assert_called_once_with(
        "https://integrate.api.nvidia.com/v1/models",
        headers={"Authorization": "Bearer saved-key"},
        timeout=10.0,
    )


def test_openai_discovery_returns_empty_on_network_failure():
    with config_scope(Config(openai_api_key="key")), patch("src.api.services.providers.httpx.get", side_effect=OSError):
        assert list_provider_models("openai").models == []


def test_openai_check_verifies_unsaved_key_url_and_model_with_inference():
    with (
        config_scope(Config(openai_api_key="saved-key")),
        patch("src.api.services.providers.httpx.post", return_value=Mock()) as post,
    ):
        assert (
            check_provider_runtime(
                "openai",
                openai_base_url="https://api.tokenrouter.com/v1",
                openai_api_key="new-key",
                openai_thinking="disabled",
                openai_thinking_style="deepseek",
                openai_extra_body='{"top_p":0.8}',
                openai_model="custom/model",
            ).ok
            is True
        )
    assert post.call_args.args[0] == "https://api.tokenrouter.com/v1/chat/completions"
    assert post.call_args.kwargs["headers"] == {"Authorization": "Bearer new-key"}
    assert post.call_args.kwargs["json"]["model"] == "custom/model"
    assert post.call_args.kwargs["json"]["max_tokens"] == 1
    assert post.call_args.kwargs["json"]["thinking"] == {"type": "disabled"}
    assert post.call_args.kwargs["json"]["top_p"] == 0.8


def test_openai_check_rejects_missing_and_invalid_keys():
    with config_scope(Config()), pytest.raises(ExternalServiceError, match="API key is not configured"):
        check_provider_runtime("openai")
    response = httpx.Response(401, request=httpx.Request("POST", "https://api.openai.com/v1/chat/completions"))
    with (
        config_scope(Config(openai_api_key="invalid")),
        patch("src.api.services.providers.httpx.post", return_value=response),
        pytest.raises(ExternalServiceError, match="OpenAI-compatible check failed"),
    ):
        check_provider_runtime("openai")


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        (
            {"status": 400, "detail": "Function id 'example': DEGRADED function cannot be invoked"},
            "temporarily unavailable (DEGRADED)",
        ),
        ({"status": 400, "detail": "max_tokens is invalid"}, "max_tokens is invalid"),
        ({"error": {"message": "Invalid API key"}}, "Invalid API key"),
        ({"message": "Request rejected"}, "Request rejected"),
        ({"detail": "Invalid API key: sk-test-key"}, "Invalid API key: [redacted]"),
    ],
)
def test_openai_check_shows_upstream_error_details(payload, expected):
    response = httpx.Response(
        400,
        json=payload,
        request=httpx.Request("POST", "https://api.openai.com/v1/chat/completions"),
    )
    with (
        config_scope(Config(openai_api_key="sk-test-key")),
        patch("src.api.services.providers.httpx.post", return_value=response),
        pytest.raises(ExternalServiceError) as caught,
    ):
        check_provider_runtime("openai")
    assert "HTTP 400" in caught.value.message
    assert expected in caught.value.message


def test_provider_model_pricing_endpoint_returns_rates_and_unpriced():
    import asyncio

    from src.api.auth import Principal
    from src.api.routes.system import get_provider_model_pricing
    from src.domain.pricing import ModelPricing

    principal = Principal(authenticated=True, source="local")
    sample = ModelPricing(input_per_million=0.14, output_per_million=0.40, cache_read_per_million=0.05)
    with patch("src.api.routes.system.get_model_pricing", return_value=sample) as mock_resolve:
        priced = asyncio.run(get_provider_model_pricing("ollama", "gemma4:31b-cloud", principal))
    assert priced.priced is True
    assert priced.input_per_million == 0.14
    assert priced.output_per_million == 0.40
    assert priced.cache_read_per_million == 0.05
    mock_resolve.assert_called_once()

    with patch("src.api.routes.system.get_model_pricing", return_value=None):
        unpriced = asyncio.run(
            get_provider_model_pricing("openai", "unknown/model", principal, base_url="http://localhost:8000/v1")
        )
    assert unpriced.priced is False
    assert unpriced.input_per_million is None


@pytest.mark.parametrize(
    ("status", "issue"),
    [
        (401, "unauthorized"),
        (403, "forbidden"),
        (404, "unsupported"),
        (429, "rate_limited"),
        (503, "gateway"),
        (400, "unavailable"),
    ],
)
def test_openai_discovery_reports_http_failure(status, issue):
    response = httpx.Response(status, request=httpx.Request("GET", "https://example.org/models"))
    with config_scope(Config(openai_api_key="key")), patch("src.api.services.providers.httpx.get", return_value=response):
        result = list_provider_models("openai")
        assert result.models == []
        assert result.issue == issue


def test_empty_model_list_allows_manual_connection_check():
    response = Mock()
    response.json.return_value = {"data": None}
    with (
        config_scope(Config(openai_api_key="key", openai_model="saved")),
        patch("src.api.services.providers.httpx.get", return_value=response),
        patch("src.api.services.providers.httpx.post") as post,
    ):
        assert list_provider_models("openai").issue == "empty"
        assert check_provider_runtime("openai", openai_model="manual").ok
        assert post.call_args.kwargs["json"]["model"] == "manual"
