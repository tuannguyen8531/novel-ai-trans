"""Tests for LLM service."""

import logging
from contextlib import ExitStack
from threading import Event
from unittest.mock import MagicMock, patch

import httpx2 as httpx
import pytest

from src.application.config import config_scope
from src.config import Config
from src.services.llm import get_llm, reset_llm
from src.services.llm.base import JOB_LOGGER_NAME, BaseProvider
from src.services.llm.cancellation import GenerationCancelledError, cancellation_scope
from src.services.llm.fallback import FallbackProvider
from src.services.llm.gemini import GeminiProvider
from src.services.llm.ollama import OllamaProvider, normalize_ollama_base_url
from src.services.llm.openrouter import OpenRouterProvider


class TestLLMService:
    def test_provider_property_reads_config(self):
        with patch("src.services.llm.factory.config") as factory_config:
            factory_config.llm_provider = "gemini"
            factory_config.fallback_provider = "ollama"
            reset_llm()
            service = get_llm()
            assert isinstance(service, FallbackProvider)

            factory_config.llm_provider = "ollama"
            factory_config.fallback_provider = "gemini"
            reset_llm()
            service = get_llm()
            assert isinstance(service, FallbackProvider)

    def test_generate_unknown_provider(self):
        with patch("src.services.llm.factory.config") as factory_config:
            factory_config.llm_provider = "unknown"
            reset_llm()
            with pytest.raises(ValueError, match="Unknown LLM provider"):
                get_llm()

    def _mock_httpx_post(self, mock_config, provider, response_json):
        """Helper to mock HTTP responses for LLM providers."""
        provider_config_patch = ""
        provider_config_attrs = {}

        if provider == "ollama":
            mock_config.llm_provider = "ollama"
            mock_config.fallback_provider = "ollama"  # Same = no fallback wrapper
            mock_config.ollama_base_url = "http://localhost:11434"
            mock_config.ollama_model = "test-model"
            provider_config_patch = "src.services.llm.ollama.config"
            provider_config_attrs = {
                "ollama_base_url": "http://localhost:11434",
                "ollama_model": "test-model",
            }
        elif provider == "gemini":
            mock_config.llm_provider = "gemini"
            mock_config.fallback_provider = "gemini"
            mock_config.gemini_api_key = "test-key"
            mock_config.gemini_model = "gemini-test"
            provider_config_patch = "src.services.llm.gemini.config"
            provider_config_attrs = {
                "gemini_api_key": "test-key",
                "gemini_model": "gemini-test",
            }
        elif provider == "openrouter":
            mock_config.llm_provider = "openrouter"
            mock_config.fallback_provider = "openrouter"
            mock_config.openrouter_api_key = "test-key"
            mock_config.openrouter_model = "test-model"
            provider_config_patch = "src.services.llm.openai.get_active_config"
            provider_config_attrs = {
                "openrouter_api_key": "test-key",
                "openrouter_model": "test-model",
                "openrouter_thinking": "auto",
            }

        reset_llm()
        service = get_llm()
        mock_response = MagicMock()
        mock_response.is_success = True
        mock_response.status_code = 200
        mock_response.json.return_value = response_json

        with ExitStack() as stack:
            provider_config = stack.enter_context(patch(provider_config_patch))
            target = provider_config.return_value if provider_config_patch.endswith("get_active_config") else provider_config
            for key, value in provider_config_attrs.items():
                setattr(target, key, value)
            MockClient = stack.enter_context(patch("src.services.llm.base.httpx.Client"))
            MockClient.return_value.post.return_value = mock_response
            stack.enter_context(patch("src.services.llm.base.log_api_request_sent", return_value="test-call-id"))
            stack.enter_context(patch("src.services.llm.base.log_api_request_received"))
            return service.generate("system", "user", "translate")

    def test_ollama_generate(self):
        with patch("src.services.llm.factory.config") as mock_config:
            result = self._mock_httpx_post(mock_config, "ollama", {"message": {"content": "translated text"}})
            assert result == "translated text"

    def test_generate_logs_provider_call_for_job_ui(self, caplog):
        caplog.set_level(logging.INFO, logger=JOB_LOGGER_NAME)
        with patch("src.services.llm.factory.config") as mock_config:
            result = self._mock_httpx_post(mock_config, "ollama", {"message": {"content": "translated text"}})

        assert result == "translated text"
        assert "Calling ollama (translate)..." in [record.getMessage() for record in caplog.records]

    def _ollama_payload_for_call(self, call_type: str) -> dict:
        with (
            patch("src.services.llm.ollama.config") as provider_config,
            patch("src.services.llm.base.config") as base_config,
        ):
            provider_config.ollama_base_url = "http://localhost:11434"
            provider_config.ollama_model = "qwen3:14b"
            base_config.translation_temperature = 0.3
            base_config.translation_max_tokens = 8192
            base_config.llm_temperature = 0.0
            base_config.llm_max_tokens = 2048
            base_config.max_retries = 0
            provider = OllamaProvider()
            mock_response = MagicMock()
            mock_response.is_success = True
            mock_response.status_code = 200
            mock_response.json.return_value = {"message": {"content": "{}"}}

            with patch("src.services.llm.base.httpx.Client") as MockClient:
                MockClient.return_value.post.return_value = mock_response
                with (
                    patch("src.services.llm.base.log_api_request_sent", return_value="test-call-id"),
                    patch("src.services.llm.base.log_api_request_received"),
                ):
                    provider.generate("system", "user", call_type)

                return MockClient.return_value.post.call_args.kwargs["json"]

    def test_ollama_structured_calls_use_json_mode_and_disable_thinking(self):
        for call_type in ("learn", "address", "review", "localize"):
            payload = self._ollama_payload_for_call(call_type)

            assert payload["format"] == "json"
            assert payload["think"] is False

    def test_calls_choose_generation_settings_by_purpose(self):
        for call_type in ("translate", "summarize", "localize"):
            payload = self._ollama_payload_for_call(call_type)
            assert payload["options"] == {"temperature": 0.3, "num_predict": 8192}

        for call_type in ("learn", "address", "detect", "review", "gen_novel_info", "gen_config_toc"):
            payload = self._ollama_payload_for_call(call_type)
            assert payload["options"] == {"temperature": 0.0, "num_predict": 2048}

    def test_ollama_translate_does_not_use_json_mode(self):
        payload = self._ollama_payload_for_call("translate")

        assert "format" not in payload
        assert "think" not in payload
        assert payload["options"]["temperature"] == 0.3

    @pytest.mark.parametrize(
        ("raw_url", "expected"),
        [
            ("http://localhost:11434/", "http://localhost:11434"),
            ("https://ollama.com", "https://ollama.com"),
            ("https://ollama.com/api", "https://ollama.com"),
            ("https://ollama.com/api/chat", "https://ollama.com"),
            ("https://ollama.com/v1", "https://ollama.com"),
        ],
    )
    def test_normalize_ollama_base_url(self, raw_url, expected):
        assert normalize_ollama_base_url(raw_url) == expected

    def test_ollama_cloud_api_key_sends_bearer_header_and_preserves_json_mode(self):
        with config_scope(
            Config(
                llm_provider="ollama",
                ollama_base_url="https://ollama.com/v1",
                ollama_api_key="ollama-secret-key",
                ollama_model="gemma4:31b",
                max_retries=0,
            )
        ):
            provider = OllamaProvider()
            mock_response = MagicMock()
            mock_response.is_success = True
            mock_response.status_code = 200
            mock_response.json.return_value = {"message": {"content": '{"terms": {}}'}}
            with (
                patch("src.services.llm.base.httpx.Client") as mock_client,
                patch("src.services.llm.base.log_api_request_sent", return_value="test-call-id"),
                patch("src.services.llm.base.log_api_request_received"),
            ):
                mock_client.return_value.post.return_value = mock_response
                assert provider.generate("system", "user", "learn") == '{"terms": {}}'
                call_args = mock_client.return_value.post.call_args
                assert call_args.args[0] == "https://ollama.com/api/chat"
                assert call_args.kwargs["headers"] == {"Authorization": "Bearer ollama-secret-key"}
                assert call_args.kwargs["json"]["format"] == "json"
                assert call_args.kwargs["json"]["think"] is False

    def test_ollama_cloud_host_without_api_key_raises_value_error(self):
        with (
            config_scope(
                Config(
                    llm_provider="ollama",
                    ollama_mode="cloud",
                    ollama_base_url="https://ollama.com",
                    ollama_api_key="",
                    max_retries=0,
                )
            ),
            pytest.raises(ValueError, match="OLLAMA_API_KEY is not set"),
        ):
            OllamaProvider().generate("system", "user", "translate")

    def test_ollama_local_mode_ignores_saved_cloud_api_key(self):
        with config_scope(
            Config(
                llm_provider="ollama",
                ollama_mode="local",
                ollama_base_url="http://localhost:11434",
                ollama_api_key="saved-cloud-key",
                ollama_model="qwen3:8b",
                max_retries=0,
            )
        ):
            provider = OllamaProvider()
            mock_response = MagicMock()
            mock_response.is_success = True
            mock_response.status_code = 200
            mock_response.json.return_value = {"message": {"content": "translated"}}
            with (
                patch("src.services.llm.base.httpx.Client") as mock_client,
                patch("src.services.llm.base.log_api_request_sent", return_value="test-call-id"),
                patch("src.services.llm.base.log_api_request_received"),
            ):
                mock_client.return_value.post.return_value = mock_response
                assert provider.generate("system", "user", "translate") == "translated"
                call_args = mock_client.return_value.post.call_args
                assert call_args.args[0] == "http://localhost:11434/api/chat"
                assert "headers" not in call_args.kwargs

    def test_gemini_generate(self):
        with patch("src.services.llm.factory.config") as mock_config:
            result = self._mock_httpx_post(
                mock_config, "gemini", {"candidates": [{"content": {"parts": [{"text": "translated"}]}}]}
            )
            assert result == "translated"

    def test_gemini_gemma4_sets_minimal_thinking_level_and_gemini_omits_it(self):
        def payload_for_model(model_name: str) -> dict:
            with (
                patch("src.services.llm.gemini.config") as provider_config,
                patch("src.services.llm.base.config") as base_config,
            ):
                provider_config.gemini_api_key = "test-key"
                provider_config.gemini_model = model_name
                base_config.translation_temperature = 0.3
                base_config.translation_max_tokens = 8192
                base_config.max_retries = 0
                provider = GeminiProvider()
                mock_response = MagicMock()
                mock_response.is_success = True
                mock_response.status_code = 200
                mock_response.json.return_value = {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}
                with (
                    patch("src.services.llm.base.httpx.Client") as mock_client,
                    patch("src.services.llm.base.log_api_request_sent", return_value="test-call-id"),
                    patch("src.services.llm.base.log_api_request_received"),
                ):
                    mock_client.return_value.post.return_value = mock_response
                    provider.generate("system", "user", "translate")
                    return mock_client.return_value.post.call_args.kwargs["json"]

        gemma_dense = payload_for_model("gemma-4-31b-it")
        gemma_moe = payload_for_model("models/gemma-4-26b-a4b-it")
        gemini_payload = payload_for_model("gemini-2.5-flash")

        assert gemma_dense["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "MINIMAL"}
        assert gemma_moe["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "MINIMAL"}
        assert "thinkingConfig" not in gemini_payload["generationConfig"]

    def test_gemini_gemma4_paces_rapid_consecutive_requests(self):
        with (
            patch("src.services.llm.gemini.config") as provider_config,
            patch("src.services.llm.base.config") as base_config,
            patch("src.services.llm.base.httpx.Client") as mock_client,
            patch("src.services.llm.base.log_api_request_sent", return_value="test-call-id"),
            patch("src.services.llm.base.log_api_request_received"),
            patch("src.services.llm.gemini.wait_for_retry") as pace_wait,
            patch(
                "src.services.llm.gemini.time.monotonic",
                side_effect=[100.0, 100.5, 101.0, 101.2, 101.5, 101.5, 104.7, 105.0, 105.2],
            ),
        ):
            provider_config.gemini_api_key = "test-key"
            provider_config.gemini_model = "gemma-4-31b-it"
            base_config.translation_temperature = 0.3
            base_config.translation_max_tokens = 8192
            base_config.max_retries = 0
            mock_response = MagicMock()
            mock_response.is_success = True
            mock_response.status_code = 200
            mock_response.json.return_value = {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}
            mock_client.return_value.post.return_value = mock_response

            provider = GeminiProvider()
            provider.generate("system", "user", "translate")
            provider.generate("system", "user", "translate")

            pace_wait.assert_called_once()
            assert pace_wait.call_args.args[0] == pytest.approx(3.2)

    def test_rate_limit_429_respects_retry_after_and_uses_longer_backoff(self):
        def make_429(headers: dict[str, str], message: str) -> MagicMock:
            resp = MagicMock()
            resp.is_success = False
            resp.status_code = 429
            resp.headers = headers
            resp.json.return_value = {"error": {"message": message}}
            return resp

        ok_resp = MagicMock()
        ok_resp.is_success = True
        ok_resp.status_code = 200
        ok_resp.json.return_value = {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}

        with (
            patch("src.services.llm.gemini.config") as provider_config,
            patch("src.services.llm.base.config") as base_config,
            patch("src.services.llm.base.httpx.Client") as mock_client,
            patch("src.services.llm.base.log_api_request_sent", return_value="test-call-id"),
            patch("src.services.llm.base.log_api_request_received"),
            patch("src.services.llm.base.log_error"),
            patch("src.services.llm.base.time.sleep") as sleep,
        ):
            provider_config.gemini_api_key = "test-key"
            provider_config.gemini_model = "gemini-2.5-flash"
            base_config.translation_temperature = 0.3
            base_config.translation_max_tokens = 8192
            base_config.max_retries = 3
            mock_client.return_value.post.side_effect = [
                make_429({"Retry-After": "33"}, "Rate limit"),
                make_429({}, "Quota exceeded. Please retry in 12.5s."),
                make_429({}, "RESOURCE_EXHAUSTED"),
                ok_resp,
            ]

            provider = GeminiProvider()
            assert provider.generate("system", "user", "translate") == "ok"
            assert [call.args[0] for call in sleep.call_args_list] == [34.0, 13.5, 60.0]

    def test_gemini_missing_key(self):
        with patch("src.services.llm.gemini.config") as mock_config:
            mock_config.gemini_api_key = ""
            with patch("src.services.llm.factory.config") as factory_config:
                factory_config.llm_provider = "gemini"
                factory_config.fallback_provider = "gemini"
                reset_llm()
                service = get_llm()
                with pytest.raises(ValueError, match="GEMINI_API_KEY"):
                    service.generate("system", "user", "translate")

    def test_openrouter_generate(self):
        with patch("src.services.llm.factory.config") as mock_config:
            result = self._mock_httpx_post(mock_config, "openrouter", {"choices": [{"message": {"content": "translated"}}]})
            assert result == "translated"

    @pytest.mark.parametrize(
        ("provider", "response_json"),
        [
            ("ollama", {"message": {"content": "<|channel>thought\nplan<channel|>translated"}}),
            ("openrouter", {"choices": [{"message": {"content": "<think>plan</think>\ntranslated"}}]}),
            ("gemini", {"candidates": [{"content": {"parts": [{"text": "<think>plan</think>\ntranslated"}]}}]}),
        ],
    )
    def test_providers_strip_inline_reasoning_uniformly(self, provider, response_json):
        with patch("src.services.llm.factory.config") as mock_config:
            assert self._mock_httpx_post(mock_config, provider, response_json) == "translated"

    @pytest.mark.parametrize(
        ("provider", "response_json"),
        [
            ("ollama", {"message": {"content": None}}),
            ("openrouter", {"choices": [{"message": {"content": None}}]}),
            ("gemini", {"candidates": [{"content": {"parts": [{"text": "thinking", "thought": True}]}}]}),
        ],
    )
    def test_providers_reject_empty_or_thought_only_responses(self, provider, response_json):
        with (
            patch("src.services.llm.factory.config") as mock_config,
            pytest.raises(RuntimeError, match="returned no content"),
        ):
            self._mock_httpx_post(mock_config, provider, response_json)

    def test_gemini_structured_calls_set_json_mime_type(self):
        def payload_for_call(call_type: str) -> dict:
            with (
                patch("src.services.llm.gemini.config") as provider_config,
                patch("src.services.llm.base.config") as base_config,
            ):
                provider_config.gemini_api_key = "test-key"
                provider_config.gemini_model = "gemini-2.5-flash"
                base_config.translation_temperature = 0.3
                base_config.translation_max_tokens = 8192
                base_config.llm_temperature = 0.0
                base_config.llm_max_tokens = 4096
                base_config.max_retries = 0
                provider = GeminiProvider()
                mock_response = MagicMock()
                mock_response.is_success = True
                mock_response.status_code = 200
                mock_response.json.return_value = {"candidates": [{"content": {"parts": [{"text": "{}"}]}}]}
                with (
                    patch("src.services.llm.base.httpx.Client") as mock_client,
                    patch("src.services.llm.base.log_api_request_sent", return_value="test-call-id"),
                    patch("src.services.llm.base.log_api_request_received"),
                ):
                    mock_client.return_value.post.return_value = mock_response
                    provider.generate("system", "user", call_type)
                    return mock_client.return_value.post.call_args.kwargs["json"]

        for call_type in ("learn", "address", "review", "localize"):
            assert payload_for_call(call_type)["generationConfig"]["responseMimeType"] == "application/json"
        assert "responseMimeType" not in payload_for_call("translate")["generationConfig"]

    @pytest.mark.parametrize("mode", ["auto", "enabled", "disabled"])
    def test_openrouter_uses_openai_compatible_provider(self, mode):
        with config_scope(
            Config(
                llm_provider="openrouter",
                openrouter_api_key="test-key",
                openrouter_model="google/gemma-4-31b-it",
                openrouter_thinking=mode,
                openai_thinking="enabled",
                openai_thinking_style="deepseek",
                openai_extra_body='{"top_p":0.8}',
                max_retries=0,
            )
        ):
            provider = OpenRouterProvider()
            mock_response = MagicMock()
            mock_response.is_success = True
            mock_response.status_code = 200
            mock_response.json.return_value = {"choices": [{"message": {"content": "{}"}}]}
            with (
                patch("src.services.llm.base.httpx.Client") as mock_client,
                patch("src.services.llm.base.log_api_request_sent", return_value="test-call-id"),
                patch("src.services.llm.base.log_api_request_received"),
            ):
                mock_client.return_value.post.return_value = mock_response
                assert provider.generate("system", "user", "learn") == "{}"
                assert mock_client.return_value.post.call_args.args[0] == "https://openrouter.ai/api/v1/chat/completions"
                payload = mock_client.return_value.post.call_args.kwargs["json"]
                assert payload["model"] == "google/gemma-4-31b-it"
                assert "top_p" not in payload and "thinking" not in payload
                if mode == "auto":
                    assert "reasoning" not in payload
                else:
                    assert payload["reasoning"] == {"enabled": mode == "enabled"}

    def test_http_timeout_is_retried_then_wrapped(self):
        with patch("src.services.llm.factory.config") as mock_config:
            mock_config.llm_provider = "ollama"
            mock_config.fallback_provider = "ollama"
            reset_llm()
            service = get_llm()
            service_config = patch("src.services.llm.ollama.config")
            with (
                service_config as provider_config,
                patch("src.services.llm.base.config") as base_config,
                patch("src.services.llm.base.httpx.Client") as MockClient,
                patch("src.services.llm.base.log_api_request_sent", return_value="test-call-id"),
                patch("src.services.llm.base.log_error"),
                patch("src.services.llm.base.time.sleep") as sleep,
            ):
                provider_config.ollama_base_url = "http://localhost:11434"
                provider_config.ollama_model = "test-model"
                base_config.max_retries = 2
                MockClient.return_value.post.side_effect = httpx.TimeoutException("timed out")

                with pytest.raises(RuntimeError, match=r"ollama API error \(translate\): TimeoutException"):
                    service.generate("system", "user", "translate")

                assert MockClient.return_value.post.call_count == 3
                assert sleep.call_count == 2

    def test_cancellation_interrupts_retry_wait_before_another_provider_call(self):
        cancel_event = Event()

        def fail_and_cancel(*args, **kwargs):
            del args, kwargs
            cancel_event.set()
            raise httpx.TimeoutException("timed out")

        with (
            patch("src.services.llm.ollama.config") as provider_config,
            patch("src.services.llm.base.config") as base_config,
            patch("src.services.llm.base.httpx.Client") as mock_client,
            patch("src.services.llm.base.log_api_request_sent", return_value="test-call-id"),
            patch("src.services.llm.base.log_error"),
            cancellation_scope(cancel_event),
        ):
            provider_config.ollama_base_url = "http://localhost:11434"
            provider_config.ollama_model = "test-model"
            base_config.max_retries = 2
            mock_client.return_value.post.side_effect = fail_and_cancel
            provider = OllamaProvider()

            with pytest.raises(GenerationCancelledError, match="retry cancelled"):
                provider.generate("system", "user", "translate")

            assert mock_client.return_value.post.call_count == 1

    def test_check_response_error(self):
        with patch("src.services.llm.factory.config") as factory_config:
            factory_config.llm_provider = "ollama"
            factory_config.fallback_provider = "ollama"
            reset_llm()
            service = get_llm()
            mock_response = MagicMock()
            mock_response.is_success = False
            mock_response.status_code = 400
            mock_response.json.return_value = {"error": {"message": "bad request"}}

            with pytest.raises(RuntimeError, match="ollama API error \\(400\\)"):
                service._check_response(mock_response)

    def test_context_manager(self):
        with patch("src.services.llm.factory.config") as factory_config:
            factory_config.llm_provider = "ollama"
            factory_config.fallback_provider = "ollama"
            reset_llm()
            service = get_llm()
            with service as s:
                assert s is service
            assert service._client is None

    def test_get_llm_singleton(self):
        with patch("src.services.llm.factory.config") as factory_config:
            factory_config.llm_provider = "ollama"
            factory_config.fallback_provider = "ollama"
            reset_llm()
            llm1 = get_llm()
            llm2 = get_llm()
            assert llm1 is llm2

    def test_reset_llm(self):
        with patch("src.services.llm.factory.config") as factory_config:
            factory_config.llm_provider = "ollama"
            factory_config.fallback_provider = "ollama"
            reset_llm()
            llm1 = get_llm()
            reset_llm()
            llm2 = get_llm()
            assert llm1 is not llm2


class TestFallbackProvider:
    def test_fallback_on_content_block(self):
        primary = MagicMock(spec=BaseProvider)
        primary.provider_name = "gemini"
        primary.temperature = 0.3
        primary.max_tokens = 4096
        primary.generate.side_effect = RuntimeError("PROHIBITED CONTENT")

        fallback = MagicMock(spec=BaseProvider)
        fallback.provider_name = "ollama"
        fallback.generate.return_value = "fallback result"

        wrapper = FallbackProvider(primary, fallback)
        result = wrapper.generate("sys", "user", "translate")

        assert result == "fallback result"
        fallback.generate.assert_called_once_with("sys", "user", "translate")

    def test_fallback_on_no_candidates(self):
        primary = MagicMock(spec=BaseProvider)
        primary.provider_name = "gemini"
        primary.temperature = 0.3
        primary.max_tokens = 4096
        primary.generate.side_effect = RuntimeError("Gemini returned no candidates")

        fallback = MagicMock(spec=BaseProvider)
        fallback.provider_name = "ollama"
        fallback.generate.return_value = "ok"

        wrapper = FallbackProvider(primary, fallback)
        result = wrapper.generate("sys", "user", "translate")

        assert result == "ok"

    def test_fallback_on_rate_limit(self):
        primary = MagicMock(spec=BaseProvider)
        primary.provider_name = "gemini"
        primary.temperature = 0.3
        primary.max_tokens = 4096
        primary.generate.side_effect = RuntimeError("429 rate limit")

        fallback = MagicMock(spec=BaseProvider)
        fallback.provider_name = "ollama"
        fallback.generate.return_value = "ok"

        wrapper = FallbackProvider(primary, fallback)
        result = wrapper.generate("sys", "user", "translate")

        assert result == "ok"

    def test_fallback_on_timeout(self):
        primary = MagicMock(spec=BaseProvider)
        primary.provider_name = "gemini"
        primary.temperature = 0.3
        primary.max_tokens = 4096
        primary.generate.side_effect = RuntimeError("gemini API error (translate): TimeoutException: request timed out")

        fallback = MagicMock(spec=BaseProvider)
        fallback.provider_name = "ollama"
        fallback.generate.return_value = "ok"

        wrapper = FallbackProvider(primary, fallback)
        result = wrapper.generate("sys", "user", "translate")

        assert result == "ok"
        fallback.generate.assert_called_once_with("sys", "user", "translate")

    def test_no_fallback_on_config_error(self):
        """Config errors (missing API key) should not trigger fallback."""
        primary = MagicMock(spec=BaseProvider)
        primary.provider_name = "gemini"
        primary.temperature = 0.3
        primary.max_tokens = 4096
        primary.generate.side_effect = ValueError("GEMINI_API_KEY is not set")

        fallback = MagicMock(spec=BaseProvider)

        wrapper = FallbackProvider(primary, fallback)
        with pytest.raises(ValueError, match="GEMINI_API_KEY"):
            wrapper.generate("sys", "user", "translate")

        fallback.generate.assert_not_called()

    def test_fallback_factory_integration(self):
        with patch("src.services.llm.factory.config") as factory_config:
            factory_config.llm_provider = "gemini"
            factory_config.fallback_provider = "ollama"
            factory_config.gemini_api_key = "test-key"
            factory_config.gemini_model = "test"
            factory_config.ollama_base_url = "http://localhost:11434"
            factory_config.ollama_model = "test"
            reset_llm()

            service = get_llm()
            assert isinstance(service, FallbackProvider)
