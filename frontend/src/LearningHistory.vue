<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { api, ApiError, errorMessage } from './session'
import { displayDate, localToday, shiftDay } from './learningDates'
import { locateDetail, rememberListPosition } from './listPosition'
import PracticeQuestion from './PracticeQuestion.vue'
import UiIcon from './UiIcon.vue'
import type { QuestionContent } from './practiceTypes'

type Item = { id: number; stem: string; track_name: string; date: string; source: string; correct: boolean }
type Page = { items: Item[]; next_cursor: number | null }
type Detail = QuestionContent & { version: number; scheduled_due_date: string | null; current_due_date: string | null }
const props = defineProps<{ domainCode: string }>()
const emit = defineEmits<{ navigate: [view: 'practice'] }>()
const items = ref<Item[]>([])
const cursor = ref<number | null>(null)
const selectedId = ref(Number(new URLSearchParams(location.hash.slice(1)).get('attempt')) || 0)
const detail = ref<Detail | null>(null)
const draft = ref({ source: 'all', range: 'all', start: '', end: '' })
const applied = ref({ ...draft.value })
const draftChanged = computed(() => draft.value.source !== applied.value.source || draft.value.range !== applied.value.range
  || (draft.value.range === 'custom' && (draft.value.start !== applied.value.start || draft.value.end !== applied.value.end)))
const invalid = computed(() => draft.value.range === 'custom' && draft.value.start && draft.value.end && draft.value.start > draft.value.end)
const loading = ref(false)
const error = ref('')
const filter = ref<HTMLButtonElement>()
const backButton = ref<HTMLButtonElement>()
const position = rememberListPosition()
const typeName = (source: string) => source === 'daily' ? '每日练习' : '个人复习'
let version = 0
let hasList = false

function apply() {
  if (loading.value || invalid.value) return
  const { source, range } = draft.value
  const end = localToday()
  const recent = range === '7' || range === '30'
  applied.value = {
    source, range,
    start: recent ? shiftDay(end, 1 - Number(range)) : range === 'custom' ? draft.value.start : '',
    end: recent ? end : range === 'custom' ? draft.value.end : '',
  }
  void loadList()
}

async function loadList(more = false) {
  const request = ++version
  loading.value = true
  error.value = ''
  if (!more) {
    items.value = []
    cursor.value = null
    hasList = false
  }
  const { source, start, end } = applied.value
  const params = new URLSearchParams({ domain_code: props.domainCode, source })
  if (start) params.set('start_date', start)
  if (end) params.set('end_date', end)
  if (more && cursor.value) params.set('before_id', String(cursor.value))
  try {
    const data = await api<Page>('/history?' + params)
    if (request !== version) return
    items.value.push(...data.items)
    cursor.value = data.next_cursor
    hasList = true
    if (more && data.items.length) {
      await nextTick()
      document.getElementById('attempt-' + data.items[0].id)?.focus()
    }
  } catch (cause) {
    if (request === version) error.value = errorMessage(cause)
  } finally {
    if (request === version) loading.value = false
  }
}

async function open(id: number, index?: number) {
  if (index !== undefined) position.remember(id, index)
  const request = ++version
  selectedId.value = id
  locateDetail('attempt', id)
  loading.value = true
  error.value = ''
  detail.value = null
  await nextTick()
  window.scrollTo(0, 0)
  backButton.value?.focus({ preventScroll: true })
  try {
    const data = await api<Detail>('/history/' + id)
    if (request === version) detail.value = data
  } catch (cause) {
    if (request !== version) return
    if (cause instanceof ApiError && cause.status === 404) items.value = items.value.filter(item => item.id !== id)
    error.value = errorMessage(cause)
  } finally {
    if (request === version) loading.value = false
  }
}

async function back() {
  ++version
  selectedId.value = 0
  locateDetail('attempt', 0)
  loading.value = false
  error.value = ''
  detail.value = null
  // 原始记录不会被重新判分，返回时沿用已有游标和列表。直接打开详情时才补查列表。
  if (!hasList) await loadList()
  await nextTick()
  await position.restore(items.value.map(item => item.id), id => document.getElementById('attempt-' + id), filter.value)
}

onMounted(() => selectedId.value ? open(selectedId.value) : loadList())
onBeforeUnmount(() => { ++version })
</script>

<template>
  <section v-if="selectedId" class="history-detail" aria-label="作答详情">
    <div class="toolbar">
      <button ref="backButton" class="text-button" @click="back"><UiIcon name="back" />返回学习记录</button>
      <span v-if="detail" class="muted">{{ detail.result?.check_in_date }} · {{ typeName(detail.source) }} · 题目版本 v{{ detail.version }}</span>
    </div>
    <p v-if="loading" class="message" role="status">正在读取原题与解析…</p>
    <div v-else-if="error" class="empty-state">
      <p class="error" role="alert">{{ error }}</p>
      <button class="secondary-button" @click="open(selectedId)">重试</button>
    </div>
    <PracticeQuestion v-else-if="detail" :day="detail.result?.check_in_date ?? ''" :question="detail" historical>
      <template #scheduled>
        <p v-if="detail.scheduled_due_date"><span>原定复习日期</span><strong>{{ detail.scheduled_due_date }}</strong></p>
      </template>
      <template #current><p><span>当前复习计划</span><strong>{{ detail.current_due_date ?? '暂无' }}</strong></p></template>
    </PracticeQuestion>
  </section>
  <template v-else>
    <form class="history-filters" @submit.prevent="apply">
      <label>练习类型
        <select v-model="draft.source">
          <option value="all">全部练习</option><option value="daily">每日练习</option><option value="review">个人复习</option>
        </select>
      </label>
      <label>日期范围
        <select v-model="draft.range">
          <option value="all">全部日期</option><option value="7">最近 7 天</option>
          <option value="30">最近 30 天</option><option value="custom">自定义日期</option>
        </select>
      </label>
      <template v-if="draft.range === 'custom'">
        <label>开始日期<input v-model="draft.start" type="date" :max="draft.end || undefined" /></label>
        <label>结束日期<input v-model="draft.end" type="date" :min="draft.start || undefined" /></label>
      </template>
      <button ref="filter" class="secondary-button" :disabled="loading || !!invalid">筛选</button>
      <button type="button" class="icon-button" :disabled="loading" title="重新加载已筛选的记录" aria-label="重新加载已筛选的记录" @click="loadList()">
        <UiIcon name="refresh" />
      </button>
    </form>
    <p v-if="invalid" class="error" role="alert">开始日期不能晚于结束日期。</p>
    <p v-else-if="draftChanged" class="muted" role="status">筛选条件已更改，点击“筛选”后更新列表。</p>
    <table v-if="items.length" class="records">
      <caption class="visually-hidden">当前领域的学习记录</caption>
      <thead><tr><th>日期</th><th>题目</th><th>练习类型</th><th>作答结果</th><th><span class="visually-hidden">操作</span></th></tr></thead>
      <tbody>
        <template v-for="(item, index) in items" :key="item.id">
          <tr v-if="item.date !== items[index - 1]?.date" class="day-row">
            <th colspan="5">{{ displayDate(item.date) }}</th>
          </tr>
          <tr class="record">
            <td class="record-date">{{ item.date }}</td>
            <td class="record-stem"><span>{{ item.stem }}</span></td>
            <td>{{ typeName(item.source) }}</td>
            <td :class="item.correct ? 'success' : 'error'">{{ item.correct ? '正确' : '错误' }}</td>
            <td><button :id="'attempt-' + item.id" class="text-button" :aria-label="'查看解析，' + item.stem" @click="open(item.id, index)">查看解析</button></td>
          </tr>
        </template>
      </tbody>
    </table>
    <p v-if="loading" class="message" role="status">正在读取学习记录…</p>
    <p v-else-if="error" class="error" role="alert">{{ error }}</p>
    <div v-else-if="!items.length" class="empty-state">
      <h2>没有符合条件的记录</h2>
      <p>可以调整日期、练习类型或知识领域。</p>
      <button class="secondary-button" @click="emit('navigate', 'practice')">去做每日练习</button>
    </div>
    <div v-if="!loading && (cursor || error)" class="pager">
      <button class="secondary-button" @click="loadList(!!cursor)">{{ error ? '重新加载' : '加载更多记录' }}</button>
    </div>
  </template>
</template>

<style scoped>
.history-detail { max-width: 812px; }
.history-detail .toolbar button { padding-left: 0; }
.history-filters { display: flex; align-items: end; flex-wrap: wrap; gap: 12px; margin-block: 16px; }
.history-filters label { display: grid; gap: 6px; font-size: var(--label); min-width: 0; }
.history-filters select { min-width: 148px; }
.records { border-collapse: collapse; width: 100%; margin-top: 24px; font-size: var(--label); }
.records th, .records td { text-align: left; padding: 6px 12px; border-bottom: 1px solid var(--line); white-space: nowrap; }
.records th, .record-date { color: var(--muted); font-weight: 400; }
.records th { padding-block: 10px; }
.records :is(td, th):first-child { padding-left: 0; }
.records :is(td, th):last-child { text-align: right; padding-right: 0; }
.records .record-stem { width: 60%; white-space: normal; min-width: 0; }
.record-stem span { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.day-row { display: none; }
@media (max-width: 960px) {
  .records, tbody { display: block; }
  .records thead, .record-date { display: none; }
  .day-row { display: block; }
  .records .day-row th { display: block; text-align: left; border: 0; font-weight: 600; padding: 20px 0 4px; }
  .record { display: grid; grid-template-columns: auto 1fr auto; column-gap: 16px; padding: 12px 0 4px; border-bottom: 1px solid var(--line); align-items: center; }
  .records td { padding: 0; border: 0; }
  .records .record-stem { width: 100%; grid-column: 1 / -1; font-size: var(--body); }
  .record .text-button { padding: 0; }
  .records { margin-top: 0; }
}
@media (max-width: 600px) {
  .history-filters { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
  .history-filters select, .history-filters input { min-width: 0; width: 100%; padding-inline: 6px; }
  .history-filters .icon-button { justify-self: end; }
}
</style>
