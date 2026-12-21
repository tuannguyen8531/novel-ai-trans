<script setup lang="ts">
import { computed } from 'vue'
import { RefreshCw } from '@lucide/vue'
import { useModelPricing, useProviderModels } from '@/composables/models'
import CustomSelect from '@/components/common/CustomSelect.vue'
import { t } from '@/i18n'
import { formatUsd } from '@/usage'

const props = defineProps<{
  provider: 'ollama' | 'gemini' | 'openrouter' | 'openai'
  modelValue: string
  baseUrl?: string
  label?: string
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', value: string): void
}>()

const { models, loading, loadError, refresh } = useProviderModels(() => props.provider)
const { pricing } = useModelPricing(
  () => props.provider,
  () => props.modelValue,
  () => props.baseUrl ?? ''
)

const knownModel = computed(() => models.value.includes(props.modelValue))

const filteredModels = computed(() => {
  const query = props.modelValue.trim().toLowerCase()
  if (!query || knownModel.value) return models.value
  const tokens = query.split(/\s+/).filter(Boolean)
  return models.value.filter((m) => {
    const lower = m.toLowerCase()
    return tokens.every((token) => lower.includes(token))
  })
})

const modelOptions = computed(() => {
  const visible = filteredModels.value
  const placeholder = loading.value
    ? t('loading_models')
    : visible.length
      ? t('pick_from_list')
      : t('no_models_available')
  return [
    { value: '', label: placeholder },
    ...visible.map((m) => ({ value: m, label: m }))
  ]
})

const onSelect = (value: string | number) => {
  const val = String(value)
  // The empty option is a no-op so the user can keep typing freely.
  if (!val) return
  emit('update:modelValue', val)
}

const onInput = (event: Event) => {
  const value = (event.target as HTMLInputElement).value
  emit('update:modelValue', value)
}

const refreshLabel = computed(() => (loading.value ? t('refreshing') : t('refresh')))

const pricingHint = computed(() => {
  const p = pricing.value
  if (!p || !props.modelValue.trim()) return ''
  if (!p.priced || p.input_per_million === null || p.output_per_million === null) {
    return t('pricing_unavailable')
  }
  if (p.input_per_million === 0 && p.output_per_million === 0) {
    return t('model_pricing_free')
  }
  const parts = [`Input ${formatUsd(p.input_per_million)}`]
  if (p.cache_read_per_million !== null) {
    parts.push(`Cache ${formatUsd(p.cache_read_per_million)}`)
  }
  parts.push(`Output ${formatUsd(p.output_per_million)}`)
  return `${parts.join(' · ')} / 1M tokens`
})
</script>

<template>
  <div class="model-field">
    <label v-if="label">{{ label }}</label>
    <div class="model-input-row">
      <CustomSelect
        v-if="!loadError"
        :model-value="knownModel ? modelValue : ''"
        :options="modelOptions"
        :disabled="loading || !filteredModels.length"
        class="model-select"
        @change="onSelect"
      />
      <input
        type="text"
        :aria-label="label"
        :value="modelValue"
        :placeholder="loadError ? $t('models_manual_placeholder') : knownModel ? $t('model_list_override_hint') : $t('type_model_id_or_pick_from_the_list')"
        class="model-text-input"
        @input="onInput"
      />
      <button
        type="button"
        class="secondary flex items-center gap-1.5 btn-refresh-models"
        :disabled="loading"
        @click="refresh"
      >
        <RefreshCw :size="13" :class="{ 'animate-spin': loading }" />
        <span>{{ refreshLabel }}</span>
      </button>
    </div>
    <p v-if="loadError" class="model-notice" role="status">
      {{ $t('models_issue_' + loadError) }} {{ $t('models_manual') }}
    </p>
    <p v-if="pricingHint" class="pricing-hint">
      {{ pricingHint }}
    </p>
  </div>
</template>

<style scoped>
.model-field {
  display: flex;
  flex-direction: column;
  gap: 0.35rem;
}

.model-input-row {
  display: flex;
  align-items: center;
  gap: 0.5rem;
}

.model-select {
  width: 17rem;
  flex-shrink: 0;
}

.model-text-input {
  flex: 1 1 auto;
  min-width: 10rem;
}

.btn-refresh-models {
  flex-shrink: 0;
  white-space: nowrap;
}

.model-notice {
  margin: 0;
  font-size: 0.85rem;
  color: var(--fg-muted);
}

.pricing-hint {
  margin: 0.1rem 0 0;
  font-size: 0.78rem;
  font-family: var(--font-mono, monospace);
  font-variant-numeric: tabular-nums;
  color: var(--fg-muted);
}

@media (max-width: 768px) {
  .model-input-row {
    flex-direction: column;
    align-items: stretch;
  }
  .model-select {
    width: 100%;
  }
}
</style>
