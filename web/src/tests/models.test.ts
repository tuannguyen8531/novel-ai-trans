import { expect, it, vi } from 'vitest'
import { api } from '@/api/client'
import { useProviderModels } from '@/composables/models'

vi.mock('@/api/client', () => ({ api: { listProviderModels: vi.fn() } }))

it('clears the manual entry notice when refreshing models succeeds', async () => {
  vi.mocked(api.listProviderModels)
    .mockResolvedValueOnce({ provider: 'openai', models: [], issue: 'empty' })
    .mockResolvedValueOnce({ provider: 'openai', models: ['available'] })
  const field = useProviderModels('openai')
  await vi.waitFor(() => expect(field.loadError.value).toBe('empty'))
  await field.refresh()
  expect(field.loadError.value).toBeNull()
  expect(field.models.value).toEqual(['available'])
})
