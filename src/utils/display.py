"""Display utilities — ANSI colors and provider connectivity check."""

RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"
CYAN = "\033[36m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
RED = "\033[31m"
MAGENTA = "\033[35m"


def check_provider(config) -> bool:
    """Verify the configured LLM provider is accessible."""
    provider = config.llm_provider

    if provider == "ollama":
        import httpx2 as httpx

        from src.services.llm.ollama import (
            is_ollama_cloud_host,
            is_ollama_cloud_mode,
            normalize_ollama_base_url,
            ollama_api_url,
            ollama_auth_headers,
        )

        base_url = config.ollama_base_url.strip() if isinstance(config.ollama_base_url, str) else ""
        if not base_url:
            print(f"{RED}✗ OLLAMA_BASE_URL not configured{RESET}")
            return False

        cloud_mode = is_ollama_cloud_mode(getattr(config, "ollama_mode", "local"), base_url)
        try:
            headers = ollama_auth_headers(getattr(config, "ollama_api_key", ""), base_url) if cloud_mode else {}
        except ValueError as error:
            print(f"{RED}{error}{RESET}")
            return False
        if cloud_mode and not headers:
            print(f"{RED}✗ OLLAMA_API_KEY not set in .env{RESET}")
            return False

        try:
            if cloud_mode:
                me_resp = httpx.post(ollama_api_url(base_url, "me"), headers=headers, timeout=10.0)
                if me_resp.status_code in {401, 403}:
                    print(f"{RED}✗ OLLAMA_API_KEY is invalid or unauthorized{RESET}")
                    return False
                if me_resp.status_code not in {404, 405} or is_ollama_cloud_host(base_url):
                    me_resp.raise_for_status()

            tags_url = ollama_api_url(base_url, "tags")
            resp = httpx.get(tags_url, headers=headers, timeout=10.0) if headers else httpx.get(tags_url, timeout=5.0)
            resp.raise_for_status()
            models = [m["name"] for m in resp.json().get("models", []) if isinstance(m, dict) and m.get("name")]
            if config.ollama_model not in models:
                model_base = config.ollama_model.split(":")[0]
                matching = [m for m in models if m.startswith(model_base)]
                if not matching:
                    print(f"{YELLOW}⚠ Model '{config.ollama_model}' not found. Available: {', '.join(models)}")
                    if cloud_mode:
                        print(f"  Check OLLAMA_MODEL in settings{RESET}")
                    else:
                        print(f"  Run: ollama pull {config.ollama_model}{RESET}")
                    return False
            label = "Ollama Cloud" if cloud_mode else "Ollama"
            print(f"{GREEN}✓ {label} connected ({normalize_ollama_base_url(base_url)}). Model: {config.ollama_model}{RESET}")
            return True
        except Exception:
            print(f"{RED}✗ Cannot connect to Ollama at {base_url}")
            if cloud_mode:
                print(f"  Check OLLAMA_BASE_URL and OLLAMA_API_KEY in .env{RESET}")
            else:
                print(f"  Make sure Ollama is running: ollama serve{RESET}")
            return False

    elif provider == "gemini":
        if not config.gemini_api_key:
            print(f"{RED}✗ GEMINI_API_KEY not set in .env{RESET}")
            return False
        print(f"{GREEN}✓ Gemini API configured. Model: {config.gemini_model}{RESET}")
        return True

    elif provider == "openrouter":
        if not config.openrouter_api_key:
            print(f"{RED}✗ OPENROUTER_API_KEY not set in .env{RESET}")
            return False
        print(f"{GREEN}✓ OpenRouter API configured. Model: {config.openrouter_model}{RESET}")
        return True

    elif provider == "openai":
        if not config.openai_base_url or not config.openai_base_url.strip():
            print(f"{RED}✗ OPENAI_BASE_URL not configured{RESET}")
            return False
        if not config.openai_api_key:
            print(f"{RED}✗ OPENAI_API_KEY not set in .env{RESET}")
            return False
        print(f"{GREEN}✓ OpenAI-compatible API configured ({config.openai_base_url}). Model: {config.openai_model}{RESET}")
        return True

    else:
        print(f"{RED}✗ Unknown provider: {provider}{RESET}")
        return False
