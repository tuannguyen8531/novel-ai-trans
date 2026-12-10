import { readonly, ref } from 'vue'
import { api } from '@/api/client'

const usdVndRate = ref<number | null>(null)
const exchangeSource = ref<string | null>(null)
const exchangeUpdatedAt = ref<string | null>(null)
let pendingPromise: Promise<void> | null = null
let loaded = false

export function useExchangeRate() {
  async function ensureExchangeRate(): Promise<void> {
    if (loaded) return
    if (pendingPromise) {
      await pendingPromise
      return
    }
    pendingPromise = api
      .getExchangeRate()
      .then((res) => {
        if (typeof res.usd_vnd === 'number' && Number.isFinite(res.usd_vnd) && res.usd_vnd > 0) {
          usdVndRate.value = res.usd_vnd
          loaded = true
        }
        exchangeSource.value = res.source
        exchangeUpdatedAt.value = res.updated_at
      })
      .catch(() => {
        // Leave usdVndRate null; UI falls back to USD only.
      })
      .finally(() => {
        pendingPromise = null
      })
    await pendingPromise
  }

  return {
    usdVndRate: readonly(usdVndRate),
    exchangeSource: readonly(exchangeSource),
    exchangeUpdatedAt: readonly(exchangeUpdatedAt),
    ensureExchangeRate
  }
}
