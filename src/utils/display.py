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

        try:
            resp = httpx.get(f"{config.ollama_base_url}/api/tags", timeout=5.0)
            resp.raise_for_status()
            models = [m["name"] for m in resp.json().get("models", [])]
            if config.ollama_model not in models:
                model_base = config.ollama_model.split(":")[0]
                matching = [m for m in models if m.startswith(model_base)]
                if not matching:
                    print(f"{YELLOW}⚠ Model '{config.ollama_model}' not found. Available: {', '.join(models)}")
                    print(f"  Run: ollama pull {config.ollama_model}{RESET}")
                    return False
            print(f"{GREEN}✓ Ollama connected. Model: {config.ollama_model}{RESET}")
            return True
        except Exception:
            print(f"{RED}✗ Cannot connect to Ollama at {config.ollama_base_url}")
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
