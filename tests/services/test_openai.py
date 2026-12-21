"""OpenAI-compatible provider request contract and configuration snapshot coverage."""

import json
from unittest.mock import Mock

import httpx2 as httpx
import pytest

from src.application.config import config_scope
from src.config import Config
from src.services.llm import get_llm, reset_llm
from src.services.llm.fallback import FallbackProvider
from src.services.llm.openai import OpenAIProvider, normalize_openai_base_url, openai_chat_url, openai_models_url


@pytest.fixture
def provider(monkeypatch):
    monkeypatch.setattr("src.services.llm.base.log_api_request_sent", Mock(return_value="call"))
    monkeypatch.setattr("src.services.llm.base.log_api_request_received", Mock())
    monkeypatch.setattr("src.services.llm.base.log_error", Mock())
    with OpenAIProvider() as service:
        yield service


@pytest.mark.parametrize(
    ("raw", "expected_base", "expected_chat", "expected_models"),
    [
        (
            "https://api.tokenrouter.com/v1",
            "https://api.tokenrouter.com/v1",
            "https://api.tokenrouter.com/v1/chat/completions",
            "https://api.tokenrouter.com/v1/models",
        ),
        (
            "https://api.tokenrouter.com/v1/",
            "https://api.tokenrouter.com/v1",
            "https://api.tokenrouter.com/v1/chat/completions",
            "https://api.tokenrouter.com/v1/models",
        ),
        (
            "https://api.tokenrouter.com/v1/chat/completions",
            "https://api.tokenrouter.com/v1",
            "https://api.tokenrouter.com/v1/chat/completions",
            "https://api.tokenrouter.com/v1/models",
        ),
    ],
)
def test_openai_url_normalization(raw, expected_base, expected_chat, expected_models):
    assert normalize_openai_base_url(raw) == expected_base
    assert openai_chat_url(raw) == expected_chat
    assert openai_models_url(raw) == expected_models


@pytest.mark.parametrize(("call_type", "temperature", "max_tokens"), [("translate", 0.3, 8192), ("learn", 0.0, 4096)])
def test_openai_uses_active_snapshot_and_generation_profile(provider, call_type, temperature, max_tokens):
    def respond(request):
        assert str(request.url) == "https://api.tokenrouter.com/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer tr_test_key"
        assert json.loads(request.content) == {
            "model": "deepseek/deepseek-v4.1-flash-1017-free",
            "messages": [{"role": "system", "content": "system"}, {"role": "user", "content": "user"}],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        return httpx.Response(200, json={"choices": [{"message": {"content": " translated "}}]})

    provider._client = httpx.Client(transport=httpx.MockTransport(respond))
    with config_scope(
        Config(
            llm_provider="openai",
            openai_base_url="https://api.tokenrouter.com/v1",
            openai_api_key="tr_test_key",
            openai_thinking="auto",
            openai_model="deepseek/deepseek-v4.1-flash-1017-free",
        )
    ):
        assert provider.generate("system", "user", call_type) == "translated"


@pytest.mark.parametrize(
    "content",
    [
        "<think>reasoning</think>\ntranslated",
        "<|channel>thought\nreasoning<channel|>translated",
    ],
)
def test_openai_strips_inline_reasoning_blocks(provider, content):
    provider._client = httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json={"choices": [{"message": {"content": content}}]}))
    )
    with config_scope(Config(openai_api_key="key")):
        assert provider.generate("system", "user", "translate") == "translated"


@pytest.mark.parametrize(
    "payload",
    [
        {"choices": []},
        {"choices": [{"message": {"content": None}}]},
        {"choices": [{"message": {"content": "<think>only thought</think>"}}]},
    ],
)
def test_openai_rejects_missing_final_content(provider, payload):
    provider._client = httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload)))
    with config_scope(Config(openai_api_key="key", max_retries=0)), pytest.raises(RuntimeError, match="no content"):
        provider.generate("system", "user", "translate")


def test_openai_missing_key_or_base_url_fails_before_http_request(provider):
    with config_scope(Config()), pytest.raises(ValueError, match="OPENAI_API_KEY"):
        provider.generate("system", "user", "translate")
    with config_scope(Config(openai_base_url=" ", openai_api_key="key")), pytest.raises(ValueError, match="OPENAI_BASE_URL"):
        provider.generate("system", "user", "translate")
    assert provider._client is None


def test_openai_service_failure_retries_then_falls_back(provider, monkeypatch):
    request = Mock(return_value=httpx.Response(429, json={"error": {"message": "rate limited"}}))
    provider._client = httpx.Client(transport=httpx.MockTransport(request))
    wait = Mock()
    monkeypatch.setattr("src.services.llm.base.wait_for_retry", wait)
    fallback = Mock()
    fallback.provider_name = "ollama"
    fallback.generate.return_value = "fallback text"
    with config_scope(Config(openai_api_key="key", max_retries=1)):
        assert FallbackProvider(provider, fallback).generate("system", "user", "translate") == "fallback text"
    assert request.call_count == 2
    wait.assert_called_once_with(5)
    fallback.generate.assert_called_once_with("system", "user", "translate")


@pytest.mark.parametrize(("primary", "fallback"), [("openai", ""), ("openai", "ollama"), ("ollama", "openai")])
def test_factory_accepts_openai_as_primary_and_fallback(primary, fallback):
    reset_llm()
    try:
        with config_scope(Config(llm_provider=primary, fallback_provider=fallback)):
            service = get_llm()
            assert service.provider_name == (f"{primary}+{fallback}" if fallback else primary)
    finally:
        reset_llm()


@pytest.mark.parametrize(
    ("host", "model", "style", "expected"),
    [
        ("api.tokenrouter.com", "deepseek/deepseek-v4.1-flash-1017-free", "auto", {"thinking": {"type": "disabled"}}),
        ("api.tokenrouter.com", "deepseek/other", "auto", {}),
        ("API.DEEPSEEK.COM", "deepseek-v4-flash", "auto", {"thinking": {"type": "disabled"}}),
        ("api.groq.com", "qwen/qwen3-32b", "auto", {"reasoning_effort": "none"}),
        ("api.openai.com", "gpt-5.1", "auto", {"reasoning_effort": "none", "max_completion_tokens": 8192}),
        ("api.siliconflow.cn", "Qwen/Qwen3-32B", "auto", {"enable_thinking": False}),
        ("api.together.ai", "Qwen/Qwen3.5-9B", "auto", {"reasoning": {"enabled": False}}),
        ("api.deepinfra.com", "deepseek-ai/DeepSeek-V4-Flash-0731", "auto", {"reasoning_effort": "none"}),
        ("api.vilao.ai", "model", "vllm", {"chat_template_kwargs": {"enable_thinking": False}}),
        ("api.deepseek.com", "deepseek-v4-pro", "openrouter", {"reasoning": {"enabled": False}}),
        ("api.deepseek.com.example.org", "deepseek-v4-flash", "auto", {}),
        ("api.deepseek.com", "other", "auto", {}),
        ("api.vilao.ai", "deepseek-v4-flash", "auto", {}),
    ],
)
def test_gateway_thinking(provider, host, model, style, expected):
    def respond(request):
        body = json.loads(request.content)
        assert {
            k: v for k, v in body.items() if k not in {"model", "messages", "stream", "temperature", "max_tokens"}
        } == expected
        assert ("max_tokens" in body) == ("max_completion_tokens" not in expected)
        return httpx.Response(200, json={"choices": [{"message": {"content": "done"}}]})

    provider._client = httpx.Client(transport=httpx.MockTransport(respond))
    with config_scope(
        Config(
            openai_api_key="key",
            openai_base_url=f"https://{host}/v1/chat/completions",
            openai_model=model,
            openai_thinking_style=style,
            openrouter_thinking="enabled",
            max_retries=0,
        )
    ):
        assert provider.generate("system", "user", "translate") == "done"


def test_thinking_snapshot_switch_and_overrides(provider):
    sent = []

    def respond(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "done"}}]})

    provider._client = httpx.Client(transport=httpx.MockTransport(respond))
    cfg = Config(openai_api_key="key", openai_model="gpt-5.2", openai_thinking="enabled")
    with config_scope(cfg):
        provider.generate("system", "user", "translate")
    assert sent[0]["reasoning_effort"] == "medium"
    assert "temperature" not in sent[0]
    with config_scope(cfg.clone(openai_extra_body='{"reasoning_effort":"none"}')):
        provider.generate("system", "user", "translate")
    assert sent[1]["reasoning_effort"] == "none"
    with config_scope(cfg.clone(openai_thinking_style="custom", openai_extra_body='{"think":true}')):
        provider.generate("system", "user", "translate")
    assert sent[2]["think"] is True
    assert "reasoning_effort" not in sent[2]


@pytest.mark.parametrize(
    "body", ["bad", "[]", "null", '{"messages":[]}', '{"api_key":"secret"}', '{"max_tokens":1}', '{"x":NaN}']
)
def test_invalid_openai_extra_body(body):
    with pytest.raises(ValueError, match="Extra body"):
        Config(openai_extra_body=body)
