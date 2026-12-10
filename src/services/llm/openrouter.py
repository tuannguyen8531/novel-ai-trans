"""OpenRouter provider — OpenAI-compatible model routing API."""

from src.services.llm.openai import OpenAIProvider


class OpenRouterProvider(OpenAIProvider):
    _provider_name = "openrouter"
    _fixed_base_url = "https://openrouter.ai/api/v1"
    _api_key_attr = "openrouter_api_key"
    _model_attr = "openrouter_model"
    _api_key_env = "OPENROUTER_API_KEY"
