"""Pydantic request and response schemas for the FastAPI surface."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from src.gateways import Style, Thinking

# ---------------------------------------------------------------------------
# System and settings
# ---------------------------------------------------------------------------


class HealthResponse(BaseModel):
    status: Literal["ok"]
    active_job_id: str | None = None


class SettingsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    translated_dir: str
    target_language: str
    llm_provider: str
    fallback_provider: str
    chunk_mode: Literal["chars", "tokens"]
    chunk_size: int
    chunk_overlap: int
    review_threshold: float
    max_retries: int
    translation_temperature: float
    translation_max_tokens: int
    ollama_api_key_configured: bool
    gemini_api_key_configured: bool
    openrouter_api_key_configured: bool
    openai_api_key_configured: bool
    telegram_enabled: bool
    telegram_configured: bool
    telegram_api_base: str
    telegram_parse_mode: str
    telegram_silent: bool
    telegram_timeout_seconds: float
    ollama_mode: Literal["local", "cloud"]
    ollama_base_url: str
    ollama_model: str
    gemini_model: str
    gateways: dict[str, tuple[str, dict[str, str]]]
    openrouter_thinking: Thinking
    openai_thinking: Thinking
    openai_thinking_style: Style
    openai_extra_body: str
    openrouter_model: str
    openai_base_url: str
    openai_model: str


class SettingsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_language: Literal["vi", "en"] | None = None
    chunk_mode: Literal["chars", "tokens"] | None = None
    chunk_size: int | None = Field(None, ge=1)
    chunk_overlap: int | None = Field(None, ge=0)
    review_threshold: float | None = Field(None, ge=0, le=1)
    max_retries: int | None = Field(None, ge=0)
    translation_temperature: float | None = Field(None, ge=0, le=1)
    translation_max_tokens: int | None = Field(None, ge=1)


class TelegramSettingsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    telegram_enabled: bool
    telegram_api_base: str = Field(min_length=1)
    telegram_parse_mode: Literal["", "HTML"]
    telegram_silent: bool
    telegram_timeout_seconds: float = Field(gt=0)


class ProviderSettingsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    llm_provider: Literal["ollama", "gemini", "openrouter", "openai"]
    fallback_provider: Literal["", "ollama", "gemini", "openrouter", "openai"]
    ollama_mode: Literal["local", "cloud"] = "local"
    ollama_base_url: str = Field(min_length=1)
    ollama_model: str = Field(min_length=1)
    ollama_api_key: str | None = None
    gemini_model: str = Field(min_length=1)
    openrouter_thinking: Thinking | None = None
    openrouter_model: str = Field(min_length=1)
    gemini_api_key: str | None = None
    openrouter_api_key: str | None = None
    openai_base_url: str | None = Field(default=None, min_length=1)
    openai_api_key: str | None = None
    openai_thinking: Thinking | None = None
    openai_thinking_style: Style | None = None
    openai_extra_body: str | None = None
    openai_model: str | None = Field(default=None, min_length=1)


class ProviderInfo(BaseModel):
    name: str
    configured: bool
    default_model: str | None = None


class ProvidersResponse(BaseModel):
    providers: list[ProviderInfo]
    default_provider: str


class ProviderModelsResponse(BaseModel):
    provider: str
    models: list[str]
    issue: (
        Literal["unconfigured", "empty", "unauthorized", "forbidden", "unsupported", "rate_limited", "gateway", "unavailable"]
        | None
    ) = None


class ProviderCheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str
    ollama_mode: Literal["local", "cloud"] | None = None
    ollama_base_url: str | None = None
    ollama_api_key: str | None = None
    gemini_api_key: str | None = None
    openrouter_api_key: str | None = None
    openai_base_url: str | None = Field(default=None, min_length=1)
    openai_api_key: str | None = None
    openai_thinking: Thinking | None = None
    openai_thinking_style: Style | None = None
    openai_extra_body: str | None = None
    openai_model: str | None = Field(default=None, min_length=1)


class ProviderCheckResponse(BaseModel):
    provider: str
    ok: bool
    detail: str | None = None


class OllamaAccountResponse(BaseModel):
    signed_in: bool
    username: str | None = None
    detail: str | None = None


class ExchangeRateResponse(BaseModel):
    usd_vnd: float | None = None
    source: str | None = None
    updated_at: str | None = None


class ModelPricingResponse(BaseModel):
    provider: str
    model: str
    priced: bool
    input_per_million: float | None = None
    output_per_million: float | None = None
    cache_read_per_million: float | None = None
    cache_write_per_million: float | None = None


class SettingsPersistResponse(BaseModel):
    path: str
    changed_keys: list[str]


# ---------------------------------------------------------------------------
# Novels
# ---------------------------------------------------------------------------


class CreateNovelPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=64)
    title: str | None = None
    author: str | None = None
    source_language: str | None = None
    illustration_url: str | None = None


class UsageSummaryResponse(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int = 0
    reasoning_tokens: int = 0
    total_tokens: int = 0
    calls: int = 0
    cost_usd: float | None = None
    unpriced_calls: int = 0


class NovelChapterStatus(BaseModel):
    number: int
    has_source: bool
    has_translation: bool
    target: str | None = None
    title: str | None = None
    source_title: str | None = None
    usage: UsageSummaryResponse | None = None


class NovelTargetProgress(BaseModel):
    target: str
    completed: int
    failed: int
    warnings: int
    total: int
    usage: UsageSummaryResponse | None = None


class NovelSummary(BaseModel):
    name: str
    title: str | None = None
    author: str | None = None
    source_language: str | None = None
    total_input_chapters: int
    targets: list[NovelTargetProgress]
    has_illustrations: bool
    illustration_url: str | None = None
    usage: UsageSummaryResponse | None = None


class NovelDetail(NovelSummary):
    glossary_terms: int
    glossary_entities: int
    glossary_edges: int
    artifacts: list[str]


class ChapterContentResponse(BaseModel):
    novel: str
    chapter: int
    view: str
    target: str | None
    content: str


class ChapterContentPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str


class ChapterSourceWarningResponse(BaseModel):
    code: Literal["contains_source_language_chars"]
    present: bool
    ignored: bool
    fragments: list[str]


class ChapterWarningReviewPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ignored: bool


class ChapterPostCheckItemResponse(BaseModel):
    key: str
    code: str
    severity: Literal["warning", "error"]
    detail: str
    ignored: bool
    reviewable: bool
    origin: Literal["output", "rejected"]


class ChapterPostCheckResponse(BaseModel):
    chapter: int
    target: str
    items: list[ChapterPostCheckItemResponse]
    candidate_translation: str | None = None
    candidate_hash: str | None = None
    partial: bool
    failed_chunk_index: int | None = None
    total_chunks: int | None = None
    previous_output_exists: bool


class ChapterPostCheckReviewPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(min_length=1)
    ignored: bool


class ChapterCandidateAcceptancePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_hash: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-f]{64}$")
    overwrite: bool = False


class InsertChapterPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    number: int = Field(..., ge=1)
    content: str = ""


class NovelMetadataResponse(BaseModel):
    novel: str
    data: dict[str, Any]


class NovelMetadataPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = None
    author: str | None = None
    source_language: str | None = None
    source_url: str | None = None
    illustration_url: str | None = None
    summary: str | None = None
    site_name: str | None = None
    genres: list[str] | None = None
    localized: dict[Literal["vi", "en"], dict[Literal["title", "summary"], str | None]] | None = None


class MetadataLocalizationPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_language: Literal["vi", "en"]
    fields: list[Literal["title", "summary"]] = Field(
        default_factory=lambda: ["title", "summary"],
        min_length=1,
    )
    provider: Literal["", "ollama", "gemini", "openrouter", "openai"] | None = None
    force: bool = False


class NovelRulesPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rules: str


# ---------------------------------------------------------------------------
# Pipeline operations
# ---------------------------------------------------------------------------


class TranslationRequestPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    novel: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
    source_language: str | None = None
    target_language: Literal["", "vi", "en"] | None = None
    provider: Literal["", "ollama", "gemini", "openrouter", "openai"] | None = None
    review: bool | None = None
    summary: bool | None = None
    translate_metadata: bool | None = None
    force_metadata: bool | None = None
    start_chapter: int | None = Field(None, ge=0)
    end_chapter: int | None = Field(None, ge=0)
    force: bool | None = None
    resume: bool | None = None
    failed_only: bool | None = None
    limit: int | None = Field(None, ge=0)


class TranslationEstimate(BaseModel):
    chapters: int
    input_tokens: int
    output_tokens: int
    samples: int


class PackRequestPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    novel: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
    target_language: Literal["vi", "en"] | None = None
    title: str | None = None
    author: str | None = None


class CrawlRequestPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    novel: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
    max_chapters: int | None = Field(None, ge=0)
    fail_fast: bool | None = None
    ignore_robots: bool | None = None
    overwrite: bool | None = None
    browser: bool | None = None
    headed: bool | None = None
    workers: int | None = Field(None, ge=1, le=32)


class ImportRequestResponse(BaseModel):
    job_id: str


class ArtifactInfoResponse(BaseModel):
    name: str
    format: str
    size: int
    target_language: str
    created_at: datetime
    chapter_count: int
    metadata_status: Literal["recorded", "inferred"]


# ---------------------------------------------------------------------------
# Configs and drafts
# ---------------------------------------------------------------------------


class ConfigSummary(BaseModel):
    name: str
    version: int
    source_url: str
    toc_url: str
    updated_at: str | None = None


class ConfigGenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str
    name: str | None = None
    provider: Literal["ollama", "gemini", "openrouter", "openai"] | None = None
    browser: bool | None = None
    headed: bool | None = None
    no_cache: bool | None = None
    ignore_sample: bool | None = None


class ConfigValidateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    browser: bool | None = None


class ConfigSaveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    config: dict[str, Any]
    draft_id: str | None = None


class DraftSummary(BaseModel):
    draft_id: str
    name: str
    created_at: datetime
    expires_at: datetime
    source_url: str | None = None


class DraftDetail(DraftSummary):
    config: dict[str, Any]
    metadata: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Jobs
# ---------------------------------------------------------------------------


JobStatus = Literal[
    "queued",
    "running",
    "completed",
    "degraded",
    "failed",
    "cancelling",
    "cancelled",
]


class JobErrorModel(BaseModel):
    code: str
    message: str
    details: dict[str, Any] | None = None


class JobModel(BaseModel):
    id: str
    kind: str
    novel: str | None
    status: JobStatus
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    progress: dict[str, Any]
    result: dict[str, Any] | None
    error: JobErrorModel | None
    logs: list[str]
    force_stoppable: bool = False


class JobListResponse(BaseModel):
    current: JobModel | None
    active: list[JobModel] = Field(default_factory=list)
    history: list[JobModel]


class JobStartResponse(BaseModel):
    job_id: str


# ---------------------------------------------------------------------------
# Glossary
# ---------------------------------------------------------------------------


class GlossaryResponse(BaseModel):
    novel: str
    data: dict[str, Any]


class GlossaryTermsPut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    terms: dict[str, str]


class GlossaryTermAdd(BaseModel):
    model_config = ConfigDict(extra="forbid")

    original: str
    translated: str


class GlossaryTermUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    original: str = Field(min_length=1)
    translated: str = Field(min_length=1)
    overwrite: bool = False


class GlossaryCharacterUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    translated_name: str | None = None
    role: str | None = None
    pronoun: str | None = None


class GlossaryRelationshipAdd(BaseModel):
    model_config = ConfigDict(extra="forbid")

    from_char: str
    to_char: str
    relationship: str
    since: int | None = Field(None, ge=0)


class GlossaryCharacterSummary(BaseModel):
    original: str
    translated_name: str | None = None
    role: str | None = None
    pronoun: str | None = None


class GlossaryCharactersResponse(BaseModel):
    novel: str
    characters: list[GlossaryCharacterSummary]


class GlossaryApplyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    write: bool = False
    target: Literal["vi", "en"] | None = None


class GlossaryDismissRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target: Literal["vi", "en"] | None = None


class GlossaryRollbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    backup_id: str = Field(min_length=1)


# ---------------------------------------------------------------------------
# Generic error shape
# ---------------------------------------------------------------------------


class ApiErrorDetail(BaseModel):
    code: str
    message: str
    details: dict[str, Any] | None = None


class ApiErrorResponse(BaseModel):
    error: ApiErrorDetail
