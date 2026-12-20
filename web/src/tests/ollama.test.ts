import { reactive } from 'vue'
import { expect, it } from 'vitest'
import { useOllamaAccount } from '../composables/ollama'

it.each(['', 'http://second'])('ignores the previous account before refreshing %s', async url => {
  const form = reactive({ ollama_base_url: 'http://first', ollama_mode: 'local' as const })
  const state = useOllamaAccount(form, async () => ({ signed_in: true, username: 'old', detail: null }))
  const pending = state.refresh()
  expect(state.loading.value).toBe(true)
  form.ollama_base_url = url
  expect(state.loading.value).toBe(false)
  await pending
  expect(state.account.value).toBeNull()
})
