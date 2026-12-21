import { onUnmounted, ref, toValue, watch, type MaybeRefOrGetter } from 'vue'
import { api } from '@/api/client'
import type { ModelPricingResponse } from '@/api/types'

export function useProviderModels(provider: MaybeRefOrGetter<string>) {
  const models = ref<string[]>([])
  const loading = ref(false)
  const loadError = ref<string | null>(null)

  async function refresh() {
    loading.value = true
    loadError.value = null
    try {
      const result = await api.listProviderModels(toValue(provider))
      models.value = result.models
      loadError.value = result.issue ?? null
    } catch {
      loadError.value = 'unavailable'
      models.value = []
    } finally {
      loading.value = false
    }
  }

  watch(() => toValue(provider), refresh, { immediate: true })
  return { models, loading, loadError, refresh }
}

export function useModelPricing(
  provider: MaybeRefOrGetter<string>,
  model: MaybeRefOrGetter<string>,
  baseUrl: MaybeRefOrGetter<string> = ''
) {
  const pricing = ref<ModelPricingResponse | null>(null)
  let timer: ReturnType<typeof setTimeout> | null = null
  let requestId = 0

  async function fetchPricing(activeProvider: string, activeModel: string, activeBaseUrl: string) {
    const trimmedModel = activeModel.trim()
    if (!trimmedModel) {
      pricing.value = null
      return
    }
    const reqId = ++requestId
    try {
      const res = await api.getModelPricing(activeProvider, trimmedModel, activeBaseUrl)
      if (reqId === requestId) {
        pricing.value = res
      }
    } catch {
      if (reqId === requestId) {
        pricing.value = null
      }
    }
  }

  watch(
    () => [toValue(provider), toValue(model), toValue(baseUrl)] as const,
    ([activeProvider, activeModel, activeBaseUrl]) => {
      if (timer) clearTimeout(timer)
      if (!activeModel.trim()) {
        pricing.value = null
        return
      }
      timer = setTimeout(() => {
        void fetchPricing(activeProvider, activeModel, activeBaseUrl)
      }, 250)
    },
    { immediate: true }
  )

  onUnmounted(() => {
    if (timer) clearTimeout(timer)
  })

  return { pricing }
}
