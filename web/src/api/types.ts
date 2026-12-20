export type ThinkingMode = 'auto' | 'enabled' | 'disabled'
export type ThinkingStyle = 'auto' | 'deepseek' | 'openrouter' | 'openai' | 'groq' | 'vllm' | 'siliconflow' | 'custom'
export type Gateways = Record<string, [string, Record<string, string>]>

export interface Settings {
  gateways: Gateways
  translated_dir: string
  target_language: string
  llm_provider: string
  fallback_provider: string
  chunk_mode: 'chars' | 'tokens'
  chunk_size: number
  chunk_overlap: number
  review_threshold: number
  max_retries: number
  translation_temperature: number
  translation_max_tokens: number
  ollama_api_key_configured: boolean
  gemini_api_key_configured: boolean
  openrouter_api_key_configured: boolean
  openai_api_key_configured: boolean
  telegram_enabled: boolean
  telegram_configured: boolean
  telegram_api_base: string
  telegram_parse_mode: '' | 'HTML'
  telegram_silent: boolean
  telegram_timeout_seconds: number
  ollama_mode: 'local' | 'cloud'
  ollama_base_url: string
  ollama_model: string
  gemini_model: string
  openrouter_thinking: ThinkingMode
  openai_thinking: ThinkingMode
  openai_thinking_style: ThinkingStyle
  openai_extra_body: string
  openrouter_model: string
  openai_base_url: string
  openai_model: string
}

export type SettingsPatch = Partial<Pick<Settings,
  | 'target_language'
  | 'chunk_mode'
  | 'chunk_size'
  | 'chunk_overlap'
  | 'review_threshold'
  | 'max_retries'
  | 'translation_temperature'
  | 'translation_max_tokens'
>>

export interface TelegramSettings {
  telegram_enabled: boolean
  telegram_api_base: string
  telegram_parse_mode: '' | 'HTML'
  telegram_silent: boolean
  telegram_timeout_seconds: number
}

export interface ProviderSettings {
  llm_provider: 'ollama' | 'gemini' | 'openrouter' | 'openai'
  fallback_provider: '' | 'ollama' | 'gemini' | 'openrouter' | 'openai'
  ollama_mode: 'local' | 'cloud'
  ollama_base_url: string
  ollama_model: string
  gemini_model: string
  openrouter_thinking: ThinkingMode
  openai_thinking: ThinkingMode
  openai_thinking_style: ThinkingStyle
  openai_extra_body: string
  openrouter_model: string
  openai_base_url: string
  openai_model: string
  ollama_api_key?: string
  gemini_api_key?: string
  openrouter_api_key?: string
  openai_api_key?: string
}

export interface ProviderCheckSettings {
  ollama_mode?: 'local' | 'cloud'
  ollama_base_url?: string
  ollama_api_key?: string
  gemini_api_key?: string
  openrouter_api_key?: string
  openai_base_url?: string
  openai_api_key?: string
  openai_thinking?: ThinkingMode
  openai_thinking_style?: ThinkingStyle
  openai_extra_body?: string
  openai_model?: string
}

export interface OllamaAccount {
  signed_in: boolean
  username: string | null
  detail: string | null
}

export interface ExchangeRateResponse {
  usd_vnd: number | null
  source: string | null
  updated_at: string | null
}

export interface ModelPricingResponse {
  provider: string
  model: string
  priced: boolean
  input_per_million: number | null
  output_per_million: number | null
  cache_read_per_million: number | null
  cache_write_per_million: number | null
}

export interface UsageSummary {
  prompt_tokens: number
  completion_tokens: number
  cached_tokens: number
  reasoning_tokens: number
  total_tokens: number
  calls: number
  cost_usd: number | null
  unpriced_calls: number
}

export interface NovelSummary {
  name: string
  title: string | null
  author: string | null
  source_language: string | null
  total_input_chapters: number
  targets: NovelTargetProgress[]
  has_illustrations: boolean
  illustration_url?: string | null
  usage?: UsageSummary | null
}

export interface NovelTargetProgress {
  target: string
  completed: number
  failed: number
  warnings: number
  total: number
  usage?: UsageSummary | null
}

export interface NovelTranslationProgress {
  completed: number[]
  failed: number[]
  warnings: number[]
  important_warnings: number[]
}

export interface NovelDetail extends NovelSummary {
  glossary_terms: number
  glossary_entities: number
  glossary_edges: number
  artifacts: ArtifactInfo[]
}

export interface NovelChapterStatus {
  number: number
  has_source: boolean
  has_translation: boolean
  target: string | null
  title?: string | null
  source_title?: string | null
  usage?: UsageSummary | null
}

export interface ChapterContentResponse {
  novel: string
  chapter: number
  view: 'source' | 'translation'
  target: string | null
  content: string
}

export interface ChapterSourceWarning {
  code: 'contains_source_language_chars'
  present: boolean
  ignored: boolean
  fragments: string[]
}

export interface ChapterPostCheckItem {
  key: string
  code: string
  severity: 'warning' | 'error'
  detail: string
  ignored: boolean
  reviewable: boolean
  origin: 'output' | 'rejected'
}

export interface ChapterPostCheck {
  chapter: number
  target: string
  items: ChapterPostCheckItem[]
  candidate_translation: string | null
  candidate_hash: string | null
  partial: boolean
  failed_chunk_index: number | null
  total_chunks: number | null
  previous_output_exists: boolean
}

export interface JobError {
  code: string
  message: string
  details?: Record<string, unknown> | null
}

export interface JobModel {
  id: string
  kind: string
  novel: string | null
  status: 'queued' | 'running' | 'completed' | 'degraded' | 'failed' | 'cancelling' | 'cancelled'
  created_at: string
  started_at: string | null
  finished_at: string | null
  progress: Record<string, unknown>
  result: Record<string, unknown> | null
  error: JobError | null
  logs: string[]
  force_stoppable: boolean
}

export interface JobListResponse {
  current: JobModel | null
  active: JobModel[]
  history: JobModel[]
}

export interface ConfigSummary {
  name: string
  version: number
  source_url: string
  toc_url: string
  updated_at: string | null
}

export interface DraftSummary {
  draft_id: string
  name: string
  created_at: string
  expires_at: string
  source_url: string | null
}

export interface DraftDetail extends DraftSummary {
  config: Record<string, unknown>
  metadata: Record<string, unknown>
}

export interface ArtifactInfo {
  name: string
  format: string
  size: number
  target_language: string
  created_at: string
  chapter_count: number
  metadata_status: 'recorded' | 'inferred'
}

export interface GlossaryResponse {
  novel: string
  data: Record<string, unknown>
}

export interface GlossaryReplacementReport {
  chapter: number
  kind: 'term' | 'character'
  sources: string[]
  old: string
  new: string
  status: 'safe' | 'already_applied' | 'ambiguous' | 'conflict' | 'missing_output'
  source_count: number
  output_count: number
  occurrences: number
  conflict_news: string[]
}

export interface GlossaryApplyResponse {
  novel: string
  target: 'vi' | 'en'
  write: boolean
  conflicted: boolean
  changed_files: number
  backup_id: string | null
  replacements: GlossaryReplacementReport[]
}

export interface NovelMetadataResponse {
  novel: string
  data: Record<string, unknown>
}

export type GenreCatalog = Record<string, string[]>

export interface HealthResponse {
  status: 'ok'
  active_job_id: string | null
}

export interface ProviderInfo {
  name: string
  configured: boolean
  default_model: string | null
}

export interface ProvidersResponse {
  providers: ProviderInfo[]
  default_provider: string
}

export interface ApiError {
  error: {
    code: string
    message: string
    details?: Record<string, unknown> | null
  }
}
