"""OpenAI-compatible endpoint profiles and request options."""

import json
from typing import Any, Literal, get_args
from urllib.parse import urlsplit

type Thinking = Literal["auto", "enabled", "disabled"]
type Style = Literal["auto", "deepseek", "openrouter", "openai", "groq", "vllm", "siliconflow", "custom"]

# Only select a dialect automatically for known gateway/model combinations.
# The settings API exposes these same rules to the UI.
GATEWAYS: dict[str, tuple[str, dict[str, str]]] = {
    "api.vilao.ai": ("Vilao", {}),
    "api.tokenrouter.com": ("TokenRouter", {"deepseek/deepseek-v4.1-flash-1017-free": "deepseek"}),
    "integrate.api.nvidia.com": ("NVIDIA NIM", {}),
    "api.deepseek.com": ("DeepSeek", {"deepseek-v4-flash": "deepseek", "deepseek-v4-pro": "deepseek"}),
    "api.openai.com": ("OpenAI", {"gpt-5.1": "openai", "gpt-5.2": "openai"}),
    "api.siliconflow.cn": (
        "SiliconFlow",
        dict.fromkeys(
            (
                "qwen/qwen3-8b",
                "qwen/qwen3-14b",
                "qwen/qwen3-32b",
                "qwen/qwen3-235b-a22b",
                "deepseek-ai/deepseek-v3.1",
                "deepseek-ai/deepseek-v3.1-terminus",
                "deepseek-ai/deepseek-v3.2-exp",
            ),
            "siliconflow",
        ),
    ),
    "api.groq.com": ("Groq", {"qwen/qwen3-32b": "groq"}),
    "api.together.ai": ("Together AI", {"qwen/qwen3.5-9b": "openrouter"}),
    "api.fireworks.ai": ("Fireworks AI", {}),
    "api.deepinfra.com": (
        "DeepInfra",
        {"deepseek-ai/deepseek-v4-flash-0731": "openai", "deepseek-ai/deepseek-v4-pro-0813": "openai"},
    ),
}

_RESERVED = {
    "model",
    "messages",
    "stream",
    "temperature",
    "max_tokens",
    "max_completion_tokens",
    "n",
    "api_key",
    "authorization",
    "headers",
    "base_url",
}


def parse_extra_body(raw: str) -> dict[str, Any]:
    if not isinstance(raw, str):
        raise ValueError("Extra body must be a JSON object.")
    try:
        body = json.loads(raw.strip() or "{}")
        json.dumps(body, allow_nan=False)
    except (ValueError, RecursionError) as error:
        raise ValueError("Extra body must be valid JSON.") from error
    if not isinstance(body, dict):
        raise ValueError("Extra body must be a JSON object.")
    if any(key.lower() in _RESERVED for key in body):
        raise ValueError("Extra body cannot override core request fields or credentials.")
    return body


def validate_thinking(mode: Thinking, style: Style, raw: str) -> dict[str, Any]:
    if mode not in get_args(Thinking.__value__) or style not in get_args(Style.__value__):
        raise ValueError("Invalid thinking mode or style.")
    body = parse_extra_body(raw)
    if style == "custom" and mode != "auto" and not body:
        raise ValueError("Enter a custom JSON body for this thinking mode.")
    return body


def apply_thinking(payload: dict[str, Any], url: str, mode: Thinking, style: Style, raw: str) -> None:
    """Apply the selected dialect, then explicit overrides. Leave unknown models unchanged."""
    extra = validate_thinking(mode, style, raw)
    host = urlsplit(url.strip()).hostname or ""
    model = payload["model"].strip().lower()
    profile = GATEWAYS.get(host)
    style_name = profile[1].get(model) if style == "auto" and profile else style
    if mode != "auto":
        enabled = mode == "enabled"
        match style_name:
            case "deepseek":
                payload["thinking"] = {"type": mode}
            case "openrouter":
                payload["reasoning"] = {"enabled": enabled}
            case "openai":
                payload["reasoning_effort"] = "medium" if enabled else "none"
            case "groq":
                payload["reasoning_effort"] = "default" if enabled else "none"
            case "vllm":
                payload["chat_template_kwargs"] = {"enable_thinking": enabled}
            case "siliconflow":
                payload["enable_thinking"] = enabled
    payload.update(extra)
    if host == "api.openai.com" and model.startswith("gpt-5") and "reasoning_effort" in payload:
        payload["max_completion_tokens"] = payload.pop("max_tokens")
        if payload["reasoning_effort"] != "none":
            payload.pop("temperature", None)
