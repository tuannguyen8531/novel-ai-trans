# Providers

`novel-ai-trans` supports four LLM providers. Pick one in `runtime/settings.json` via
`llm_provider`, and optionally pair it with a different `fallback_provider` for
automatic failover. Environment variables with the old names remain supported
to seed a missing settings file; API keys always come from the environment.

| Provider    | Type   | Get started                                         |
| ----------- | ------ | --------------------------------------------------- |
| **Ollama**  | Local  | [ollama.com](https://ollama.com/)                   |
| **Gemini**  | Cloud  | [Google AI Studio](https://aistudio.google.com/apikey) |
| **OpenRouter** | Cloud (200+ models) | [openrouter.ai/keys](https://openrouter.ai/keys) |
| **OpenAI-Compatible** | Cloud / Custom | Any OpenAI Chat Completions gateway (OpenAI, TokenRouter, NVIDIA NIM, DeepSeek, Groq, ...) |

You can also override the provider per run with `translate --provider <name>` or
`generate --provider <name>`.

## Table of contents

- [Ollama](#ollama)
- [Gemini](#gemini)
- [OpenRouter](#openrouter)
- [OpenAI-Compatible](#openai-compatible)
- [Fallback provider](#fallback-provider)
- [Choosing a model](#choosing-a-model)
- [Tuning generation](#tuning-generation)

## Ollama

Local, free, nothing leaves your machine. Best for privacy and for testing.

1. Install [Ollama](https://ollama.com/).
2. Pull a model:

   ```bash
   ollama pull qwen3:8b
   ```

3. Configure `runtime/settings.json`:

   ```json
   {
     "llm_provider": "ollama",
     "ollama_base_url": "http://localhost:11434",
     "ollama_model": "qwen3:8b"
   }
   ```

4. Verify it is running:

   ```bash
   curl http://localhost:11434/api/tags
   ```

### Remote Ollama

Point `ollama_base_url` at any reachable Ollama instance (e.g. a GPU server on
your LAN):

```json
{
  "ollama_base_url": "http://192.168.1.10:11434",
  "ollama_model": "qwen3:14b"
}
```

### Recommended models

| Model | Notes |
| --- | --- |
| `qwen3:8b` | Default. Good balance, fits modest GPUs. |
| `qwen3:14b` | Higher quality, needs more VRAM. |
| `qwen3:32b` | Best local quality, needs a large GPU. |
| `gemma3:12b` | Solid alternative for Chinese → Vietnamese. |

Structured-JSON calls (glossary growth, language detection) are sent with
`format: json` and `think: false`, so reasoning models behave as direct
generators for those calls.

## Gemini

Google's cloud API. Generous free tier, fast, good multilingual quality.

1. Create a key at [Google AI Studio](https://aistudio.google.com/apikey).
2. Put the provider and model in `runtime/settings.json`, and the API key in `.env`:

   ```json
   {
     "llm_provider": "gemini",
     "gemini_model": "gemini-2.5-flash"
   }
   ```
   ```env
   GEMINI_API_KEY=your-key-here
   ```

### Recommended models

| Model | Notes |
| --- | --- |
| `gemini-2.5-flash` | Default. Fast and cheap, strong quality. |
| `gemini-2.5-pro` | Higher quality, slower, higher cost/quota use. |
| `gemini-2.0-flash` | Cheaper fallback option. |

### Safety settings

The provider sets `BLOCK_NONE` for all four safety categories
(hate speech, dangerous content, harassment, sexually explicit) so novel content
is not filtered. If Gemini still blocks a chunk, the run reports
`Gemini blocked: <reason>` for that chapter.

### Endpoint

Calls go to
`https://generativelanguage.googleapis.com/v1beta/models/<model>:generateContent`.
No custom endpoint override is supported.

## OpenRouter

Access 200+ models (Anthropic, OpenAI, Qwen, DeepSeek, Mistral, etc.) through
one API key.

1. Create a key at [openrouter.ai/keys](https://openrouter.ai/keys).
2. Put the provider and model in `runtime/settings.json`, and the API key in `.env`:

   ```json
   {
     "llm_provider": "openrouter",
     "openrouter_model": "qwen/qwen3-8b"
   }
   ```
   ```env
   OPENROUTER_API_KEY=sk-or-v1-...
   ```

### Recommended models

| Model | Notes |
| --- | --- |
| `qwen/qwen3-8b` | Default. Cheap, good multilingual. |
| `qwen/qwen3-14b` | Higher quality Qwen. |
| `anthropic/claude-sonnet-4` | Top literary quality, higher cost. |
| `google/gemini-2.5-flash` | Same as Gemini, routed through OpenRouter. |
| `deepseek/deepseek-chat` | Cost-effective for long books. |

The model id must match OpenRouter's exact slug. Browse the full catalog at
[openrouter.ai/models](https://openrouter.ai/models).

### Endpoint

Calls go to `https://openrouter.ai/api/v1/chat/completions` with a
`Authorization: Bearer <key>` header (OpenAI-compatible). No custom endpoint
override is supported.

### Thinking on OpenRouter

OpenRouter defaults to **Disabled**. Choose **Auto** or **Enabled** in the OpenRouter card to override it.
The corresponding setting is `openrouter_thinking` (`auto`, `enabled`, or
`disabled`). Auto omits the reasoning option. The other two choices send
`reasoning.enabled` as a boolean. Some models require reasoning and may
reject Disabled. Testing the key checks credentials only.

## OpenAI-Compatible

Use any OpenAI Chat Completions API gateway — including OpenAI, TokenRouter,
NVIDIA NIM, DeepSeek, Groq, or self-hosted proxies.

1. Add the API key to `.env`:

   ```env
   OPENAI_API_KEY=...
   ```

2. Select **OpenAI-Compatible** in the web GUI's provider settings, or update
   `runtime/settings.json`:

   ```json
   {
     "llm_provider": "openai",
     "openai_base_url": "https://api.tokenrouter.com/v1",
     "openai_model": "deepseek/deepseek-v4.1-flash-1017-free"
   }
   ```

   For NVIDIA NIM, set `"openai_base_url": "https://integrate.api.nvidia.com/v1"`
   with your `nvapi-...` key and model ID (such as `google/gemma-4-31b-it`).

Calls use `<openai_base_url>/chat/completions` with Bearer authentication. The
GUI supports model discovery (`GET <openai_base_url>/models`), manual model
entry, and testing an unsaved URL/key/model with a short `max_tokens: 1`
request. Inline `<think>...</think>` and Gemma 4 thought-channel wrappers are
stripped from returned text.
Model discovery uses the saved connection settings. If the list is unavailable,
the form keeps your model ID and shows a notice. You can still edit, test,
and save the ID. Refreshing the list preserves manual entries.

OpenAI-compatible can also be selected per run with `translate --provider openai`
or used as `fallback_provider`. API keys stay in `.env` and are excluded from
settings JSON and API responses.

### Thinking on OpenAI-compatible gateways

Choose a **Thinking** mode and a **Thinking parameter format** separately.
The defaults are **Disabled** and **Auto** format. Auto mode leaves the choice to the provider. For Enabled or Disabled, Auto
format looks up the exact hostname and model ID in [the registry](../src/gateways.py).
If the pair has no rule, Settings warns you and the app omits the preset.
A recognized gateway name alone does not establish model support.

For example, these settings disable thinking on DeepSeek V4 Flash at the
official DeepSeek endpoint.

```json
{
  "openai_base_url": "https://api.deepseek.com",
  "openai_model": "deepseek-v4-flash",
  "openai_thinking": "disabled",
  "openai_thinking_style": "auto",
  "openai_extra_body": "{}"
}
```

For a relay such as Vilao or TokenRouter, select the format supported by
that relay. The model name alone cannot tell you which fields it accepts.
The OpenAI-compatible connection test sends the selected options on a short
request. A successful response does not prove the relay honored them.

**Extra request fields** accepts a JSON object. Its top-level fields override
preset fields even in Auto mode. Custom JSON bypasses presets entirely.
Keep credentials out of this field. It is stored in plain text, returned by
the settings API and included in request logs. Core fields such as messages,
model, temperature, streaming and token limits cannot be overridden.

Use the provider settings screen for existing installations. The environment
variables in .env.example seed new settings files only.

## Fallback provider

Pair a primary provider with a different fallback. If the primary raises an
error, the fallback provider handles that call automatically.

```json
{
  "llm_provider": "ollama",
  "fallback_provider": "gemini"
}
```
```env

GEMINI_API_KEY=your-key-here
```

Typical setups:

- **Local-first with cloud backup**: `llm_provider=ollama`,
  `fallback_provider=gemini`. Runs free on local hardware, falls back to Gemini
  if Ollama is down or a model errors.
- **Cloud-first with local backup**: `llm_provider=gemini`,
  `fallback_provider=ollama`. Useful if you want to keep going offline.

`fallback_provider` must differ from `llm_provider`; setting them equal is
ignored. Make sure the fallback provider's credentials are set in `.env`.

## Choosing a model

For Chinese/Korean/Japanese → Vietnamese:

1. **Quality first, cost flexible** — `anthropic/claude-sonnet-4` via
   OpenRouter, or `gemini-2.5-pro`.
2. **Best free/local** — `qwen3:14b` via Ollama (needs ~16GB VRAM), or
   `qwen3:8b` on smaller GPUs.
3. **Best price/quality on cloud** — `gemini-2.5-flash` or
   `qwen/qwen3-14b` via OpenRouter.

For Chinese/Korean/Japanese → English, the same models work well; English
output tends to be slightly more robust on smaller models.

## Tuning generation

Two temperature/max-token pairs are used:

- **Structured / analysis calls** — learning, crawler config generation,
  language detection, and translation review use `LLM_TEMPERATURE` (default
  `0.0`) and `LLM_MAX_TOKENS` (default `4096`). Keep temperature low for
  deterministic structured results. Metadata localization also requests a
  structured JSON response.
- **Translation / summarization / metadata localization calls** — `translate`,
  `summarize`, and `localize` use
  `translation_temperature` (default `0.3`) and
  `translation_max_tokens` (default `8192`) from `runtime/settings.json`.
  Slightly higher temperature gives
  more natural prose; lower is more literal.

Metadata localization translates only an existing novel title or synopsis; it
does not generate a synopsis from chapters. Its prompt contains only glossary
terms and known characters that occur in the metadata fields being sent.

Chunking is controlled by `chunk_mode` (`chars` by default), `chunk_size`
(default `5000`), and `chunk_overlap` (default `100`) in
`runtime/settings.json`. In `chars` mode, size
and overlap use characters and preserve the legacy behaviour. In `tokens` mode,
they use a deterministic local estimate: CJK and other non-whitespace
characters count individually, while ASCII letters and digits are grouped in
runs of up to four. This estimate is consistent and offline, but is not an
exact model-specific token count. `chunk_overlap` must be less than
`chunk_size` in either mode.

Quality-control knobs:

- `REVIEW_THRESHOLD` (default `0.7`) — minimum review score before a chunk is
  retried. Lower = more retries, higher cost, tighter quality.
- `MAX_RETRIES` (default `2`) — retry count per chunk when review is on.
- Review and summary steps are disabled by default and can be enabled per run
  with `--review` / `--summary`.
