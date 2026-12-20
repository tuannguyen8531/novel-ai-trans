import { describe, expect, it } from 'vitest'
import { detectGateway, validExtraBody } from '../composables/gateways'
import type { Gateways } from '../api/types'

describe('gateway detection', () => {
  const registry: Gateways = { 'api.example.org': ['Example', { model: 'deepseek' }] }

  it('matches the exact hostname and model while editing', () => {
    expect(detectGateway(registry, 'https://API.example.org/v1', 'Model')?.style).toBe('deepseek')
    expect(detectGateway(registry, 'https://api.example.org', 'other')).toEqual({ name: 'Example', style: null })
    expect(detectGateway(registry, 'https://api.example.org.evil.test', 'model')).toBeNull()
    expect(detectGateway(registry, 'https://', 'model')).toBeNull()
  })

  it('accepts only JSON objects or an empty field', () => {
    for (const raw of ['[]', 'null', '1', '{']) expect(validExtraBody(raw)).toBe(false)
    for (const raw of ['', '{}', '{"thinking":{"type":"disabled"}}']) expect(validExtraBody(raw)).toBe(true)
  })
})
