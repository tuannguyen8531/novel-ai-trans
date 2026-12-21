import type { Gateways } from '@/api/types'

export function detectGateway(registry: Gateways, url: string, model: string) {
  try {
    const host = new URL(url.trim()).hostname.toLowerCase()
    if (!Object.hasOwn(registry, host)) return null
    const [name, rules] = registry[host]
    const key = model.trim().toLowerCase()
    return { name, style: Object.hasOwn(rules, key) ? rules[key] : null }
  } catch {
    return null
  }
}

export function validExtraBody(raw: string): boolean {
  try {
    const body = JSON.parse(raw.trim() || '{}')
    return body !== null && typeof body === 'object' && !Array.isArray(body)
  } catch {
    return false
  }
}
