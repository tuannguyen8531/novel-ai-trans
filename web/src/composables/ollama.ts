import { ref, watch } from 'vue'
import type { OllamaAccount } from '@/api/types'

export function useOllamaAccount(
  form: { ollama_base_url: string; ollama_mode: 'local' | 'cloud' },
  load: (url: string, mode: 'local' | 'cloud') => Promise<OllamaAccount>
) {
  const account = ref<OllamaAccount | null>(null)
  const loading = ref(false)
  let requestId = 0

  watch([() => form.ollama_base_url, () => form.ollama_mode], () => {
    ++requestId
    account.value = null
    loading.value = false
  }, { flush: 'sync' })

  async function refresh() {
    const id = ++requestId
    loading.value = true
    try {
      const result = await load(form.ollama_base_url, form.ollama_mode)
      if (id === requestId) account.value = result
    } catch (err) {
      if (id === requestId) {
        account.value = { signed_in: false, username: null, detail: (err as Error).message }
      }
    } finally {
      if (id === requestId) loading.value = false
    }
  }

  return { account, loading, refresh }
}
