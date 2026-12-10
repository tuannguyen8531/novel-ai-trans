<script setup lang="ts">
import { computed, onMounted, ref, toRef, watch } from 'vue'
import {
  ArrowUpDown,
  Plus,
  ChevronLeft,
  ChevronRight,
  AlertTriangle,
  AlertCircle,
  Check,
  CircleDashed,
  CheckCheck,
  RotateCw
} from '@lucide/vue'
import { useJobsStore } from '@/composables/jobs'
import { useChapters } from '@/composables/chapters'
import { useExchangeRate } from '@/composables/exchange'
import ChapterDialog from '@/components/ChapterDialog.vue'
import DetailPanelHeader from '@/components/DetailPanelHeader.vue'
import type { NovelTranslationProgress, UsageSummary } from '@/api/types'
import { formatUsageChip, formatUsageTooltip } from '@/usage'
import { t } from '@/i18n'

const props = withDefaults(
  defineProps<{
    novel: string
    active: boolean
    targetLanguage?: string
    translationProgress?: NovelTranslationProgress | null
    initialFilter?: 'all' | 'issues' | 'completed' | 'untranslated'
  }>(),
  {
    targetLanguage: 'vi',
    translationProgress: null,
    initialFilter: 'all'
  }
)

const emit = defineEmits<{
  openChapter: [chapter: number]
  jobStarted: [jobId: string]
  'update:filter': [filter: 'all' | 'issues' | 'completed' | 'untranslated']
  ignoreWarnings: []
  retranslate: []
}>()

const jobs = useJobsStore()
const { usdVndRate, ensureExchangeRate } = useExchangeRate()

const {
  chapterUsages,
  addSaving,
  addError,
  page,
  ascending,
  containerRef,
  numbers,
  columns,
  perPage,
  nextNumber,
  formatNumber,
  load,
  add
} = useChapters(toRef(props, 'novel'))

const failedSet = computed(() => new Set(props.translationProgress?.failed ?? []))
const warningSet = computed(() => new Set(props.translationProgress?.warnings ?? []))
const importantWarningSet = computed(() => new Set(props.translationProgress?.important_warnings ?? []))
const completedSet = computed(() => new Set(props.translationProgress?.completed ?? []))
const hasImportantWarnings = computed(() => [...importantWarningSet.value].some((n) => warningSet.value.has(n) && !failedSet.value.has(n)))
const hasRegularWarnings = computed(() => [...warningSet.value].some((n) => !importantWarningSet.value.has(n) && !failedSet.value.has(n)))

const activeFilter = ref<'all' | 'issues' | 'completed' | 'untranslated'>(props.initialFilter)

watch(() => props.initialFilter, (newFilter) => {
  if (newFilter) activeFilter.value = newFilter
})

function setFilter(f: 'all' | 'issues' | 'completed' | 'untranslated') {
  activeFilter.value = f
  page.value = 1
  emit('update:filter', f)
}

const allCount = computed(() => numbers.value.length)
const issuesCount = computed(() => numbers.value.filter((n) => failedSet.value.has(n) || warningSet.value.has(n)).length)
const completedCount = computed(() => numbers.value.filter((n) => completedSet.value.has(n) && !failedSet.value.has(n) && !warningSet.value.has(n)).length)
const untranslatedCount = computed(() => numbers.value.filter((n) => !completedSet.value.has(n) && !failedSet.value.has(n)).length)

const filteredNumbers = computed(() => {
  const all = numbers.value
  if (activeFilter.value === 'issues') {
    return all.filter((n) => failedSet.value.has(n) || warningSet.value.has(n))
  }
  if (activeFilter.value === 'completed') {
    return all.filter((n) => completedSet.value.has(n) && !failedSet.value.has(n) && !warningSet.value.has(n))
  }
  if (activeFilter.value === 'untranslated') {
    return all.filter((n) => !completedSet.value.has(n) && !failedSet.value.has(n))
  }
  return all
})

const displayTotalPages = computed(() => Math.max(1, Math.ceil(filteredNumbers.value.length / perPage.value)))

const displayPagedNumbers = computed(() => {
  const start = (page.value - 1) * perPage.value
  return filteredNumbers.value.slice(start, start + perPage.value)
})

watch([filteredNumbers, displayTotalPages], () => {
  if (page.value > displayTotalPages.value) page.value = displayTotalPages.value
})

function chapterUsageFor(number: number): UsageSummary | null {
  return (
    chapterUsages.value.get(`${props.targetLanguage}:${number}`)
    ?? chapterUsages.value.get(`vi:${number}`)
    ?? chapterUsages.value.get(`en:${number}`)
    ?? null
  )
}

function chapterCostText(number: number): string {
  return formatUsageChip(chapterUsageFor(number))
}

function getChapterStatusTitle(number: number): string {
  let base: string
  if (failedSet.value.has(number)) base = t('chapter_translation_failed', { number })
  else if (importantWarningSet.value.has(number)) base = `${t('chapter_critical_warning', { number })} — ${t('source_text_or_missing_title')}`
  else if (warningSet.value.has(number)) base = t('chapter_quality_warning', { number })
  else if (completedSet.value.has(number)) base = t('chapter_translated', { number })
  else base = t('chapter_untranslated_source_only', { number })
  const usage = chapterUsageFor(number)
  if (!usage) return base
  return `${base}\n${formatUsageTooltip(usage, usdVndRate.value)}`
}

const showAddDialog = ref(false)
const insertJobId = ref<string | null>(null)
const pendingChapter = ref<number | null>(null)
const insertJobStatus = computed(() => (
  insertJobId.value ? jobs.findJob(insertJobId.value)?.status ?? null : null
))

onMounted(() => {
  void load()
  void ensureExchangeRate()
})

watch(
  () => [props.translationProgress?.completed.length, props.translationProgress?.failed.length],
  () => {
    void load()
  }
)

watch(insertJobStatus, async (status, previous) => {
  if (status !== 'completed' || previous === 'completed') return
  const chapter = pendingChapter.value
  await load()
  insertJobId.value = null
  pendingChapter.value = null
  if (chapter !== null) emit('openChapter', chapter)
})

function openAddDialog() {
  addError.value = null
  showAddDialog.value = true
}

async function addChapter(chapter: number, content: string) {
  const jobId = await add(chapter, content)
  if (!jobId) return
  showAddDialog.value = false
  insertJobId.value = jobId
  pendingChapter.value = chapter
  emit('jobStarted', jobId)
}
</script>

<template>
  <div
    v-show="active"
    id="chapters-panel"
    class="detail-tab-panel"
    role="tabpanel"
    aria-labelledby="chapters-tab"
  >
    <DetailPanelHeader :title="$t('chapter_list')">
      <template #actions>
        <button
          v-if="activeFilter === 'issues' && warningSet.size > 0"
          type="button"
          class="secondary panel-action-button"
          :title="$t('ignore_all_unresolved_warnings')"
          @click="emit('ignoreWarnings')"
        >
          <CheckCheck :size="13" />
          <span>{{ $t("ignore_all") }}</span>
        </button>
        <button
          v-if="activeFilter === 'issues'"
          type="button"
          class="secondary panel-action-button"
          :title="$t('retranslate')"
          @click="emit('retranslate')"
        >
          <RotateCw :size="13" />
          <span>{{ $t("retranslate") }}</span>
        </button>
        <button
          type="button"
          class="secondary sort-toggle panel-action-button"
          :title="ascending ? $t('ascending') : $t('descending')"
          @click="ascending = !ascending"
        >
          <ArrowUpDown :size="13" />
          <span>{{ ascending ? $t('asc') : $t('desc') }}</span>
        </button>
        <button type="button" class="secondary panel-action-button" @click="openAddDialog">
          <Plus :size="13" />
          <span>{{ $t("insert_chapter") }}</span>
        </button>
      </template>
    </DetailPanelHeader>
    <!-- Chapter Filter Bar -->
    <div class="chapter-filter-bar">
      <button
        type="button"
        class="filter-tab"
        :class="{ active: activeFilter === 'all' }"
        @click="setFilter('all')"
      >
        <span>{{ $t("all") }}</span>
        <span class="count-pill">{{ allCount }}</span>
      </button>

      <button
        v-if="issuesCount > 0"
        type="button"
        class="filter-tab tab-issues"
        :class="{ active: activeFilter === 'issues' }"
        @click="setFilter('issues')"
      >
        <span>{{ $t("attention") }}</span>
        <span class="count-pill">{{ issuesCount }}</span>
      </button>

      <button
        type="button"
        class="filter-tab"
        :class="{ active: activeFilter === 'completed' }"
        @click="setFilter('completed')"
      >
        <span>{{ $t("completed") }}</span>
        <span class="count-pill">{{ completedCount }}</span>
      </button>

      <button
        type="button"
        class="filter-tab"
        :class="{ active: activeFilter === 'untranslated' }"
        @click="setFilter('untranslated')"
      >
        <span>{{ $t("untranslated") }}</span>
        <span class="count-pill">{{ untranslatedCount }}</span>
      </button>
    </div>

    <div v-if="activeFilter === 'issues'" class="issue-legend">
      <span v-if="failedSet.size" class="issue-legend-item badge-failed"><AlertCircle :size="13" />{{ $t('translation_failed') }}</span>
      <span v-if="hasImportantWarnings" class="issue-legend-item badge-critical"><AlertTriangle :size="13" />{{ $t('critical_warning') }}</span>
      <span v-if="hasRegularWarnings" class="issue-legend-item badge-warning"><AlertTriangle :size="13" />{{ $t('quality_warning') }}</span>
    </div>

    <p v-if="!numbers.length" class="muted empty-message">{{ $t("no_chapters_yet") }}</p>
    <div v-else ref="containerRef" class="input-chapter-container">
      <div v-if="!filteredNumbers.length" class="empty-filter-state">
        <p class="muted">{{ $t("no_chapters_match_this_filter") }}</p>
      </div>
      <div v-else class="input-chapter-list">
        <button
          v-for="number in displayPagedNumbers"
          :key="number"
          type="button"
          class="input-chapter-item"
          :class="{
            'item-failed': failedSet.has(number),
            'item-critical': importantWarningSet.has(number) && !failedSet.has(number),
            'item-warning': warningSet.has(number) && !importantWarningSet.has(number) && !failedSet.has(number),
            'item-completed': completedSet.has(number) && !warningSet.has(number) && !failedSet.has(number)
          }"
          :title="getChapterStatusTitle(number)"
          :aria-label="getChapterStatusTitle(number)"
          @click="emit('openChapter', number)"
        >
          <div class="chapter-info">
            <span class="chapter-label">{{ $t("chapter") }}</span>
            <span class="chapter-num">{{ formatNumber(number) }}</span>
          </div>

          <div class="chapter-trailing">
            <span v-if="chapterCostText(number)" class="chapter-cost-tag">{{ chapterCostText(number) }}</span>
            <div v-if="failedSet.has(number)" class="chapter-status-badge badge-failed" :title="$t('translation_failed')">
              <AlertCircle :size="12" />
            </div>
            <div v-else-if="importantWarningSet.has(number)" class="chapter-status-badge badge-critical" :title="$t('source_text_or_missing_title')">
              <AlertTriangle :size="12" />
            </div>
            <div v-else-if="warningSet.has(number)" class="chapter-status-badge badge-warning" :title="$t('quality_warning')">
              <AlertTriangle :size="12" />
            </div>
            <div v-else-if="completedSet.has(number)" class="chapter-status-badge badge-completed" :title="$t('translated')">
              <Check :size="12" />
            </div>
            <div v-else class="chapter-status-badge badge-untranslated" :title="$t('untranslated')">
              <CircleDashed :size="12" />
            </div>
          </div>
        </button>
      </div>
      <div v-if="displayTotalPages > 1" class="input-pagination">
        <button type="button" class="secondary" :disabled="page <= 1" @click="page--">
          <ChevronLeft :size="14" />
          <span>{{ $t("prev") }}</span>
        </button>
        <span class="muted pagination-label">{{ page }} / {{ displayTotalPages }}</span>
        <button type="button" class="secondary" :disabled="page >= displayTotalPages" @click="page++">
          <span>{{ $t("next") }}</span>
          <ChevronRight :size="14" />
        </button>
      </div>
    </div>
  </div>

  <ChapterDialog
    :show="showAddDialog"
    :suggested-number="nextNumber"
    :saving="addSaving"
    :error="addError"
    @confirm="addChapter"
    @cancel="showAddDialog = false"
  />
</template>

<style scoped>
.detail-tab-panel {
  padding: 1rem;
}

.empty-message,
.empty-filter-state {
  margin: 0;
  padding: 1.5rem 0;
  text-align: center;
}

.panel-action-button {
  padding: 0.25rem 0.65rem;
}

/* Chapter Filter Bar */
.chapter-filter-bar {
  display: flex;
  align-items: center;
  gap: 0.35rem;
  margin-bottom: 0.85rem;
  flex-wrap: wrap;
}

.filter-tab {
  display: inline-flex;
  align-items: center;
  gap: 0.4rem;
  padding: 0.35rem 0.65rem;
  border-radius: var(--radius-md);
  font-size: 0.775rem;
  font-weight: 500;
  background: var(--bg-surface-elevated);
  border: 1px solid var(--border-base);
  color: var(--fg-secondary);
  cursor: pointer;
  transition: all var(--transition-fast);
}

.filter-tab:hover:not(:disabled):not(.active) {
  background: var(--bg-surface-active);
  color: var(--fg-primary);
  border-color: var(--border-hover);
}

.filter-tab.active {
  background: var(--accent);
  color: #ffffff;
  border-color: var(--accent);
  font-weight: 600;
  box-shadow: 0 1px 3px rgba(79, 125, 249, 0.3);
}

.filter-tab.tab-issues:not(.active) {
  border-color: rgba(245, 158, 11, 0.45);
  color: #f59e0b;
  background: rgba(245, 158, 11, 0.08);
}

.filter-tab.tab-issues.active {
  background: #f59e0b;
  border-color: #f59e0b;
  color: #0b0e14;
}

.count-pill {
  display: inline-flex;
  align-items: center;
  padding: 0.1rem 0.4rem;
  border-radius: var(--radius-pill);
  font-size: 0.7rem;
  font-weight: 600;
  background: rgba(255, 255, 255, 0.1);
  color: inherit;
}

.filter-tab.active .count-pill {
  background: rgba(255, 255, 255, 0.25);
  color: #ffffff;
}

.filter-tab.tab-issues.active .count-pill {
  background: rgba(0, 0, 0, 0.25);
  color: #0b0e14;
}

.filter-tab.tab-issues:not(.active) .count-pill {
  background: rgba(245, 158, 11, 0.2);
  color: #f59e0b;
}

.issue-legend {
  display: flex;
  flex-wrap: wrap;
  gap: 0.4rem 0.85rem;
  margin: -0.2rem 0 0.7rem;
}

.issue-legend-item {
  display: inline-flex;
  align-items: center;
  gap: 0.3rem;
  font-size: 0.75rem;
}

.input-chapter-container {
  padding: 0.75rem;
  background: var(--bg-surface-elevated);
  border: 1px solid var(--border-base);
  border-radius: var(--radius-lg);
}

.input-chapter-list {
  display: grid;
  grid-template-columns: repeat(v-bind(columns), minmax(0, 1fr));
  grid-auto-rows: 2.35rem;
  gap: 0.45rem;
  min-height: calc(13.55rem + 6px);
  padding: 3px;
}

.input-chapter-item {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.4rem;
  padding: 0.35rem 0.65rem;
  color: var(--fg-secondary);
  font-size: 0.825rem;
  cursor: pointer;
  background: var(--bg-surface);
  border: 1px solid var(--border-base);
  border-radius: var(--radius-md);
  transition: all var(--transition-fast);
}

.input-chapter-item:hover {
  color: var(--fg-primary);
  border-color: var(--border-hover);
  background: var(--bg-surface-active);
  transform: translateY(-1px);
  box-shadow: 0 2px 6px rgba(0, 0, 0, 0.1);
  z-index: 2;
}

.input-chapter-item.item-completed {
  border-color: rgba(34, 197, 94, 0.25);
}

.input-chapter-item.item-warning {
  border-color: rgba(245, 158, 11, 0.35);
}

.input-chapter-item.item-warning:hover {
  border-color: #f59e0b;
}

.input-chapter-item.item-critical {
  border-color: var(--danger);
}

.input-chapter-item.item-critical:hover {
  background: var(--danger-subtle);
}

.input-chapter-item.item-failed {
  border-color: rgba(244, 63, 94, 0.35);
}

.input-chapter-item.item-failed:hover {
  border-color: var(--danger);
}

.chapter-info {
  display: flex;
  align-items: baseline;
  gap: 0.3rem;
  min-width: 0;
}

.chapter-label {
  font-size: 0.75rem;
  color: var(--fg-muted);
}

.chapter-num {
  font-weight: 600;
  color: var(--fg-primary);
  font-family: var(--font-mono, monospace);
  font-variant-numeric: tabular-nums;
}

.chapter-trailing {
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
  flex-shrink: 0;
}

.chapter-cost-tag {
  font-size: 0.7rem;
  font-family: var(--font-mono, monospace);
  font-variant-numeric: tabular-nums;
  color: var(--fg-muted);
}

.chapter-status-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.badge-failed {
  color: var(--danger);
}

.badge-critical {
  color: var(--danger);
}

.badge-warning {
  color: #f59e0b;
}

.badge-completed {
  color: #22c55e;
}

.badge-untranslated {
  color: var(--fg-muted);
  opacity: 0.55;
}

.input-pagination {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 0.75rem;
  margin-top: 0.75rem;
  padding-top: 0.75rem;
  border-top: 1px solid var(--border-base);
}

.sort-toggle {
  min-width: 5rem;
  font-variant-numeric: tabular-nums;
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
}

.panel-action-button {
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
}

.pagination-label {
  font-size: 0.825rem;
  font-family: var(--font-mono);
}
</style>
