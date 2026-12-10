import type { UsageSummary } from '@/api/types'
import { t } from '@/i18n'

export function parseUsageSummary(raw: unknown): UsageSummary | null {
  if (!raw || typeof raw !== 'object') return null
  const record = raw as Record<string, unknown>
  const prompt_tokens = Number(record.prompt_tokens ?? 0) || 0
  const completion_tokens = Number(record.completion_tokens ?? 0) || 0
  const cached_tokens = Number(record.cached_tokens ?? 0) || 0
  const reasoning_tokens = Number(record.reasoning_tokens ?? 0) || 0
  const total_tokens = Number(record.total_tokens ?? prompt_tokens + completion_tokens) || 0
  const calls = Number(record.calls ?? 0) || 0
  const rawCost = record.cost_usd
  const cost_usd = typeof rawCost === 'number' && Number.isFinite(rawCost) && rawCost >= 0 ? rawCost : null
  const unpriced_calls = Number(record.unpriced_calls ?? 0) || 0
  if (calls === 0 && total_tokens === 0) return null
  return {
    prompt_tokens,
    completion_tokens,
    cached_tokens,
    reasoning_tokens,
    total_tokens,
    calls,
    cost_usd,
    unpriced_calls
  }
}

export function formatUsd(costUsd: number | null | undefined, unpricedCalls = 0): string {
  if (costUsd === null || costUsd === undefined || !Number.isFinite(costUsd)) return 'N/A'
  const prefix = unpricedCalls > 0 ? '~' : ''
  if (costUsd === 0) return `${prefix}$0.00`
  if (costUsd < 0.0001) return `${prefix}$${costUsd.toFixed(6)}`
  if (costUsd < 0.01) return `${prefix}$${costUsd.toFixed(4)}`
  if (costUsd < 1) return `${prefix}$${costUsd.toFixed(3)}`
  return `${prefix}$${costUsd.toFixed(2)}`
}

export function formatVnd(
  costUsd: number | null | undefined,
  usdVndRate: number | null | undefined
): string {
  if (
    costUsd === null
    || costUsd === undefined
    || !Number.isFinite(costUsd)
    || usdVndRate === null
    || usdVndRate === undefined
    || !Number.isFinite(usdVndRate)
    || usdVndRate <= 0
  ) {
    return ''
  }
  if (costUsd === 0) return '0 VND'
  return `${Math.round(costUsd * usdVndRate).toLocaleString()} VND`
}

export function formatCompactTokens(tokens: number): string {
  if (!Number.isFinite(tokens) || tokens <= 0) return '0'
  if (tokens >= 1_000_000) return `${(tokens / 1_000_000).toFixed(2)}M`
  if (tokens >= 10_000) return `${(tokens / 1_000).toFixed(1)}k`
  return tokens.toLocaleString()
}

export function formatUsageChip(raw: unknown): string {
  const usage = parseUsageSummary(raw)
  if (!usage) return ''
  if (usage.cost_usd !== null) {
    return formatUsd(usage.cost_usd, usage.unpriced_calls)
  }
  return t('tokens_short', { count: formatCompactTokens(usage.total_tokens) })
}

export function formatUsageCostWithVnd(
  raw: unknown,
  usdVndRate: number | null | undefined = null
): string {
  const usage = parseUsageSummary(raw)
  if (!usage) return ''
  if (usage.cost_usd === null) {
    return t('tokens_count', { count: usage.total_tokens.toLocaleString() })
  }
  const usdText = formatUsd(usage.cost_usd, usage.unpriced_calls)
  const vndText = formatVnd(usage.cost_usd, usdVndRate)
  return vndText ? `${usdText} - ${vndText}` : usdText
}

export function formatUsageInline(
  raw: unknown,
  usdVndRate: number | null | undefined = null
): string {
  const usage = parseUsageSummary(raw)
  if (!usage) return ''
  const tokenText = t('tokens_count', { count: usage.total_tokens.toLocaleString() })
  if (usage.cost_usd === null) return tokenText
  const costText = formatUsageCostWithVnd(usage, usdVndRate)
  return `${costText} - ${tokenText}`
}

export function formatUsageTooltip(
  raw: unknown,
  usdVndRate: number | null | undefined = null
): string {
  const usage = parseUsageSummary(raw)
  if (!usage) return ''
  const parts: string[] = []
  if (usage.cost_usd !== null) {
    const vndText = formatVnd(usage.cost_usd, usdVndRate)
    const usdText = formatUsd(usage.cost_usd, usage.unpriced_calls)
    parts.push(`${t('translation_cost')}: ${vndText ? `${usdText} (${vndText})` : usdText}`)
  } else {
    parts.push(`${t('translation_cost')}: ${t('pricing_unavailable')}`)
  }
  if (usage.unpriced_calls > 0) {
    parts.push(t('unpriced_calls_count', { count: usage.unpriced_calls }))
  }
  parts.push(
    t('usage_tokens_breakdown', {
      total: usage.total_tokens.toLocaleString(),
      input: usage.prompt_tokens.toLocaleString(),
      output: usage.completion_tokens.toLocaleString()
    })
  )
  if (usage.cached_tokens > 0) {
    parts.push(t('cached_tokens_count', { count: usage.cached_tokens.toLocaleString() }))
  }
  if (usage.reasoning_tokens > 0) {
    parts.push(t('reasoning_tokens_count', { count: usage.reasoning_tokens.toLocaleString() }))
  }
  if (usage.calls > 0) {
    parts.push(t('api_calls_count', { count: usage.calls }))
  }
  return parts.join(' - ')
}
