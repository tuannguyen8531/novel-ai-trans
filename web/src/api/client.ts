import { t } from '@/i18n'
import type {
  ArtifactInfo,
  ChapterContentResponse,
  ChapterPostCheck,
  ChapterSourceWarning,
  ConfigSummary,
  DraftDetail,
  DraftSummary,
  ExchangeRateResponse,
  GenreCatalog,
  GlossaryApplyResponse,
  GlossaryResponse,
  HealthResponse,
  JobListResponse,
  JobModel,
  ModelPricingResponse,
  NovelChapterStatus,
  NovelDetail,
  NovelMetadataResponse,
  NovelSummary,
  NovelTranslationProgress,
  OllamaAccount,
  ProvidersResponse,
  ProviderCheckSettings,
  ProviderSettings,
  Settings,
  SettingsPatch,
  TelegramSettings
} from './types'

const BASE = ''

let authToken: string | null = null

export function setAuthToken(token: string | null): void {
  authToken = token
}

export function getAuthToken(): string | null {
  return authToken
}

function headers(extra: Record<string, string> = {}): Record<string, string> {
  const out: Record<string, string> = { Accept: 'application/json', ...extra }
  if (authToken) {
    out.Authorization = `Bearer ${authToken}`
  }
  return out
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(`${BASE}${path}`, {
    ...init,
    headers: headers(init.headers as Record<string, string> | undefined)
  })
  if (!response.ok) {
    let message = `${response.status} ${response.statusText}`
    let code = 'http_error'
    let details: Record<string, unknown> | null = null
    try {
      const body = (await response.json()) as { error?: { code: string; message: string; details?: Record<string, unknown> | null } }
      if (body.error) {
        code = body.error.code
        message = body.error.message
        details = body.error.details ?? null
      }
    } catch {
      // ignore parse errors
    }
    let displayMessage = message
    if (code === 'validation_error' && details && Array.isArray(details.errors)) {
      const fields = (details.errors as Array<{ loc?: unknown[]; msg?: string }>)
        .map((entry) => {
          const path = Array.isArray(entry.loc) ? entry.loc.filter((p) => p !== 'body').join('.') : ''
          return path ? `${path}: ${entry.msg ?? 'invalid'}` : (entry.msg ?? 'invalid')
        })
      if (fields.length) {
        displayMessage = `${t('request_validation_failed')} ${fields.join('; ')}`
      }
    }
    const publicMessages: Record<string, [string, string]> = {
      validation_error: ['Invalid input.', 'invalid_input'],
      not_found: ['Resource not found.', 'resource_not_found'],
      conflict: ['Resource conflict.', 'resource_conflict'],
      external_service_error: ['External service error.', 'external_service_error'],
      persistence_error: ['Could not read or write required data.', 'could_not_read_or_write_required_data'],
      cancelled: ['Operation cancelled.', 'operation_cancelled'],
      application_error: ['Application error.', 'application_error']
    }
    if (publicMessages[code]?.[0] === message) displayMessage = t(publicMessages[code][1])
    const err = new Error(displayMessage) as Error & { code: string; status: number; details: Record<string, unknown> | null }
    err.code = code
    err.status = response.status
    err.details = details
    throw err
  }
  if (response.status === 204) {
    return undefined as unknown as T
  }
  return (await response.json()) as T
}

export const api = {
  health: () => request<HealthResponse>('/api/health'),
  getExchangeRate: () => request<ExchangeRateResponse>('/api/exchange-rate'),
  getModelPricing: (provider: string, model: string, baseUrl = '') => {
    const params = new URLSearchParams({ provider, model })
    if (baseUrl.trim()) params.set('base_url', baseUrl.trim())
    return request<ModelPricingResponse>(`/api/providers/pricing?${params.toString()}`)
  },
  getSettings: () => request<Settings>('/api/settings'),
  patchSettings: (patch: SettingsPatch) =>
    request<Settings>('/api/settings', {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(patch)
    }),
  persistSettings: () =>
    request<{ path: string; changed_keys: string[] }>(
      '/api/settings/persist',
      { method: 'POST' }
    ),
  persistTelegramSettings: (settings: TelegramSettings) =>
    request<{ path: string; changed_keys: string[] }>(
      '/api/settings/telegram/persist',
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(settings)
      }
    ),
  persistProviderSettings: (settings: ProviderSettings) =>
    request<{ path: string; changed_keys: string[] }>(
      '/api/settings/providers/persist',
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(settings)
      }
    ),
  listProviders: () => request<ProvidersResponse>('/api/providers'),
  getOllamaAccount: (baseUrl?: string, mode?: 'local' | 'cloud') => {
    const params = new URLSearchParams()
    if (baseUrl?.trim()) params.set('base_url', baseUrl.trim())
    if (mode) params.set('mode', mode)
    const query = params.toString()
    return request<OllamaAccount>(`/api/providers/ollama/account${query ? `?${query}` : ''}`)
  },
  listProviderModels: (provider: string) =>
    request<{ provider: string; models: string[]; issue?: string | null }>(
      `/api/providers/${encodeURIComponent(provider)}/models`
    ),
  checkProvider: (provider: string, settings: ProviderCheckSettings = {}) =>
    request<{ provider: string; ok: boolean; detail: string | null }>(
      '/api/providers/check',
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ provider, ...settings })
      }
    ),

  listNovels: () => request<NovelSummary[]>('/api/novels'),
  getNovel: (name: string) => request<NovelDetail>(`/api/novels/${encodeURIComponent(name)}`),
  listChapters: (name: string) =>
    request<NovelChapterStatus[]>(`/api/novels/${encodeURIComponent(name)}/chapters`),
  getChapterContent: (
    name: string,
    chapter: number,
    view: 'source' | 'translation',
    target?: string
  ) => {
    const params = new URLSearchParams({ view })
    if (target) params.set('target', target)
    return request<ChapterContentResponse>(
      `/api/novels/${encodeURIComponent(name)}/chapters/${chapter}?${params.toString()}`
    )
  },
  putChapterContent: (
    name: string,
    chapter: number,
    content: string,
    view: 'source' | 'translation' = 'source',
    target?: string
  ) => {
    const params = new URLSearchParams({ view })
    if (target) params.set('target', target)
    return request<ChapterContentResponse>(`/api/novels/${encodeURIComponent(name)}/chapters/${chapter}?${params.toString()}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ content })
    })
  },
  getChapterSourceWarning: (name: string, chapter: number, target: string) =>
    request<ChapterSourceWarning>(
      `/api/novels/${encodeURIComponent(name)}/chapters/${chapter}/warnings/source?target=${encodeURIComponent(target)}`
    ),
  reviewChapterSourceWarning: (
    name: string,
    chapter: number,
    target: string,
    ignored: boolean
  ) =>
    request<ChapterSourceWarning>(
      `/api/novels/${encodeURIComponent(name)}/chapters/${chapter}/warnings/source?target=${encodeURIComponent(target)}`,
      {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ignored })
      }
    ),
  getChapterPostCheck: (name: string, chapter: number, target: string) =>
    request<ChapterPostCheck>(
      `/api/novels/${encodeURIComponent(name)}/chapters/${chapter}/post-check?target=${encodeURIComponent(target)}`
    ),
  reviewChapterPostCheck: (
    name: string,
    chapter: number,
    target: string,
    key: string,
    ignored: boolean
  ) =>
    request<ChapterPostCheck>(
      `/api/novels/${encodeURIComponent(name)}/chapters/${chapter}/post-check?target=${encodeURIComponent(target)}`,
      {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ key, ignored })
      }
    ),
  acceptChapterCandidate: (
    name: string,
    chapter: number,
    target: string,
    candidateHash: string,
    overwrite: boolean
  ) =>
    request<ChapterPostCheck>(
      `/api/novels/${encodeURIComponent(name)}/chapters/${chapter}/post-check/accept?target=${encodeURIComponent(target)}`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ candidate_hash: candidateHash, overwrite })
      }
    ),
  insertChapter: (name: string, number: number, content: string) =>
    request<{ job_id: string }>(`/api/novels/${encodeURIComponent(name)}/chapters/insert`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ number, content })
    }),
  deleteChapter: (name: string, chapter: number) =>
    request<void>(`/api/novels/${encodeURIComponent(name)}/chapters/${chapter}`, {
      method: 'DELETE'
    }),
  illustrationUrl: (name: string, filename: string): string =>
    `${BASE}/api/novels/${encodeURIComponent(name)}/illustrations/${encodeURIComponent(filename)}`,
  coverUrl: (name: string): string =>
    `${BASE}/api/novels/${encodeURIComponent(name)}/cover`,
  listArtifacts: (name: string) =>
    request<ArtifactInfo[]>(`/api/novels/${encodeURIComponent(name)}/artifacts`),
  downloadArtifact: async (name: string, filename: string): Promise<Blob> => {
    const response = await fetch(
      `${BASE}/api/novels/${encodeURIComponent(name)}/artifacts/${encodeURIComponent(filename)}`,
      { headers: headers() }
    )
    if (!response.ok) {
      throw new Error(t('artifact_download_failed', { status: `${response.status} ${response.statusText}` }))
    }
    return response.blob()
  },
  deleteArtifact: (name: string, filename: string) =>
    request<void>(`/api/novels/${encodeURIComponent(name)}/artifacts/${encodeURIComponent(filename)}`, {
      method: 'DELETE'
    }),
  deleteNovel: (name: string) =>
    request<void>(`/api/novels/${encodeURIComponent(name)}`, { method: 'DELETE' }),
  createNovel: (payload: { name: string; title?: string; author?: string; source_language?: string; illustration_url?: string }) =>
    request<{ name: string; message: string }>('/api/novels', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    }),
  getTranslationProgress: (name: string, target?: string) => {
    const params = new URLSearchParams()
    if (target) params.set('target', target)
    return request<NovelTranslationProgress>(
      `/api/novels/${encodeURIComponent(name)}/translation-progress${
        params.toString() ? `?${params.toString()}` : ''
      }`
    )
  },
  ignoreNovelWarnings: (name: string, target?: string) => {
    const params = new URLSearchParams()
    if (target) params.set('target', target)
    return request<{ novel: string; target: string; ignored_chapters: number }>(
      `/api/novels/${encodeURIComponent(name)}/warnings/ignore${params.toString() ? `?${params.toString()}` : ''}`,
      { method: 'PUT' }
    )
  },
  getNovelMetadata: (name: string) =>
    request<NovelMetadataResponse>(`/api/novels/${encodeURIComponent(name)}/metadata`),
  getGenres: () => request<GenreCatalog>('/api/genres'),
  patchNovelMetadata: (name: string, patch: Record<string, unknown>) =>
    request<NovelMetadataResponse>(`/api/novels/${encodeURIComponent(name)}/metadata`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(patch)
    }),
  uploadNovelCover: (name: string, file: File) => {
    const form = new FormData()
    form.append('file', file, file.name)
    return request<NovelMetadataResponse>(`/api/novels/${encodeURIComponent(name)}/cover`, {
      method: 'PUT',
      body: form
    })
  },
  localizeNovelMetadata: (
    name: string,
    payload: { target_language: 'vi' | 'en'; fields?: Array<'title' | 'summary'>; provider?: string; force?: boolean }
  ) =>
    request<{ job_id: string }>(`/api/novels/${encodeURIComponent(name)}/metadata/localize`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    }),
  getNovelRules: (name: string) =>
    request<{ rules: string }>(`/api/novels/${encodeURIComponent(name)}/rules`),
  saveNovelRules: (name: string, rules: string) =>
    request<{ message: string }>(`/api/novels/${encodeURIComponent(name)}/rules`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ rules })
    }),

  listConfigs: () => request<ConfigSummary[]>('/api/configs'),
  getConfig: (name: string) => request<Record<string, unknown>>(`/api/configs/${encodeURIComponent(name)}`),
  saveConfig: (name: string, config: Record<string, unknown>, draft_id?: string) =>
    request<{ name: string; saved: boolean }>(`/api/configs/${encodeURIComponent(name)}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ config, draft_id })
    }),
  generateConfig: (payload: Record<string, unknown>) =>
    request<{ job_id: string }>('/api/configs/generate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    }),
  validateConfig: (name: string, payload: { browser?: boolean }) =>
    request<{ job_id: string }>(`/api/configs/${encodeURIComponent(name)}/validate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    }),

  listDrafts: () => request<DraftSummary[]>('/api/config-drafts'),
  getDraft: (draft_id: string) => request<DraftDetail>(`/api/config-drafts/${encodeURIComponent(draft_id)}`),
  deleteDraft: (draft_id: string) =>
    request<void>(`/api/config-drafts/${encodeURIComponent(draft_id)}`, { method: 'DELETE' }),

  estimateTranslation: (payload: Record<string, unknown>, signal: AbortSignal) =>
    request<{ chapters: number; input_tokens: number; output_tokens: number; samples: number }>('/api/translate/estimate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      signal
    }),
  startTranslate: (payload: Record<string, unknown>) =>
    request<{ job_id: string }>('/api/translate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    }),
  startPack: (payload: Record<string, unknown>) =>
    request<{ job_id: string }>('/api/pack', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    }),
  startCrawl: (payload: Record<string, unknown>) =>
    request<{ job_id: string }>('/api/crawl', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    }),
  uploadImport: (file: File, name?: string, keep_existing = false) => {
    const form = new FormData()
    form.append('file', file)
    if (name) form.append('name', name)
    form.append('keep_existing', String(keep_existing))
    return request<{ job_id: string }>('/api/import', { method: 'POST', body: form })
  },

  getGlossary: (name: string) =>
    request<GlossaryResponse>(`/api/novels/${encodeURIComponent(name)}/glossary`),
  putTerms: (name: string, terms: Record<string, string>) =>
    request<GlossaryResponse>(`/api/novels/${encodeURIComponent(name)}/glossary/terms`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ terms })
    }),
  addTerm: (name: string, original: string, translated: string) =>
    request<GlossaryResponse>(`/api/novels/${encodeURIComponent(name)}/glossary/terms`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ original, translated })
    }),
  updateTerm: (
    name: string,
    oldOriginal: string,
    payload: { original: string; translated: string; overwrite?: boolean }
  ) =>
    request<GlossaryResponse>(
      `/api/novels/${encodeURIComponent(name)}/glossary/terms/${encodeURIComponent(oldOriginal)}`,
      {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      }
    ),
  removeTerm: (name: string, original: string) =>
    request<GlossaryResponse>(
      `/api/novels/${encodeURIComponent(name)}/glossary/terms/${encodeURIComponent(original)}`,
      { method: 'DELETE' }
    ),
  listCharacters: (name: string) =>
    request<{ novel: string; characters: Array<{ original: string; translated_name: string | null; role: string | null; pronoun: string | null }> }>(
      `/api/novels/${encodeURIComponent(name)}/glossary/characters`
    ),
  updateCharacter: (
    name: string,
    original: string,
    payload: { translated_name?: string; role?: string; pronoun?: string }
  ) =>
    request<GlossaryResponse>(
      `/api/novels/${encodeURIComponent(name)}/glossary/characters/${encodeURIComponent(original)}`,
      {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      }
    ),
  removeCharacter: (name: string, original: string) =>
    request<GlossaryResponse>(
      `/api/novels/${encodeURIComponent(name)}/glossary/characters/${encodeURIComponent(original)}`,
      { method: 'DELETE' }
    ),
  addRelationship: (
    name: string,
    payload: { from_char: string; to_char: string; relationship: string; since?: number | null }
  ) =>
    request<GlossaryResponse>(`/api/novels/${encodeURIComponent(name)}/glossary/relationships`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    }),
  removeRelationship: (name: string, from_char: string, to_char: string) => {
    const params = new URLSearchParams({ from_char, to_char })
    return request<GlossaryResponse>(
      `/api/novels/${encodeURIComponent(name)}/glossary/relationships?${params.toString()}`,
      { method: 'DELETE' }
    )
  },
  validateGlossary: (name: string) =>
    request<{ job_id: string }>(`/api/novels/${encodeURIComponent(name)}/glossary/validate`, {
      method: 'POST'
    }),
  auditGlossary: (name: string, target?: string) => {
    const params = new URLSearchParams()
    if (target) params.set('target', target)
    return request<{ job_id: string }>(
      `/api/novels/${encodeURIComponent(name)}/glossary/audit${
        params.toString() ? `?${params.toString()}` : ''
      }`,
      { method: 'POST' }
    )
  },
  applyGlossary: (name: string, payload: { write: boolean; target?: string }) =>
    request<GlossaryApplyResponse>(`/api/novels/${encodeURIComponent(name)}/glossary/apply`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    }),
  dismissGlossary: (name: string, target?: string) =>
    request<{ status: 'ok' }>(`/api/novels/${encodeURIComponent(name)}/glossary/dismiss`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ target })
    }),
  rollbackGlossary: (name: string, backupId: string) =>
    request<{ status: 'ok' }>(`/api/novels/${encodeURIComponent(name)}/glossary/rollback`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ backup_id: backupId })
    }),

  listJobs: () => request<JobListResponse>('/api/jobs'),
  getJob: (id: string) => request<JobModel>(`/api/jobs/${id}`),
  cancelJob: (id: string) =>
    request<JobModel>(`/api/jobs/${id}/cancel`, { method: 'POST' }),
  forceStopJob: (id: string) =>
    request<JobModel>(`/api/jobs/${id}/force-stop`, { method: 'POST' }),
  deleteJob: (id: string) =>
    request<void>(`/api/jobs/${id}`, { method: 'DELETE' }),
  clearJobs: () =>
    request<void>('/api/jobs', { method: 'DELETE' })
}

export type ApiError = Error & { code: string; status: number; details: Record<string, unknown> | null }
