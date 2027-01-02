<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { account, api, errorMessage } from './session'
import { localToday, shiftDay } from './learningDates'
import LearningTrend from './LearningTrend.vue'
import UiIcon from './UiIcon.vue'

type Metrics = {
  attempts: number; active_days: number; correct: number; daily_attempts: number
  review_attempts: number; on_time_reviews: number; late_reviews: number
  learning_frequency: number; average_daily_attempts: number; accuracy: number | null
  completed_review_on_time_rate: number | null
}
type Summary = {
  snapshot_at_utc: string; timezone: string; start_date: string; end_date: string
  calendar_days: number; includes_today: boolean; summary: Metrics
  by_source: (Metrics & { source: string })[]
  by_domain: (Metrics & { domain_code: string })[]
  daily: (Metrics & { date: string })[]
  verification: { parquet_mysql: string; summary_raw_records: string }
}
const props = defineProps<{ domains: { code: string; name: string }[] }>()
const emit = defineEmits<{ navigate: [view: 'practice'] }>()
const today = ref(localToday())
const start = ref(shiftDay(today.value, -29))
const end = ref(today.value)
const range = ref(30)
const report = ref<Summary | null>(null)
const loading = ref(false)
const error = ref('')
let generation = 0
const rangeError = computed(() => {
  const days = (Date.parse(end.value) - Date.parse(start.value)) / 86400000
  if (!Number.isFinite(days)) return '请选择开始和结束日期。'
  if (days < 0) return '开始日期不能晚于结束日期。'
  if (days >= 366) return '最多查询 366 天，请缩短日期范围。'
  return end.value > today.value ? '结束日期不能晚于今天。' : ''
})
const snapshotTime = computed(() => report.value ? new Date(report.value.snapshot_at_utc).toLocaleString('zh-CN', { timeZone: report.value.timezone, hour12: false }) : '')
const rate = (value: number | null) => value === null ? '暂无数据' : value + '%'
const domainName = (code: string) => props.domains.find(domain => domain.code === code)?.name ?? code

async function load() {
  today.value = localToday()
  if (range.value) {
    start.value = shiftDay(today.value, 1 - range.value)
    end.value = today.value
  }
  if (rangeError.value) return
  const version = ++generation
  const requestAccount = account.value
  loading.value = true
  error.value = ''
  report.value = null
  const params = new URLSearchParams({ start_date: start.value, end_date: end.value })
  try {
    const data = await api<Summary>('/analytics/me?' + params, {}, 60000)
    if (version !== generation || account.value !== requestAccount) return
    if (data.verification?.parquet_mysql !== 'passed' || data.verification.summary_raw_records !== 'passed') {
      error.value = '无法确认统计与原始记录一致，请重新查询。'
      return
    }
    report.value = data
  } catch (cause) {
    if (version === generation) error.value = errorMessage(cause)
  } finally {
    if (version === generation) loading.value = false
  }
}

function selectRange(days: number) {
  range.value = days
  if (days) void load()
}
onMounted(load)
onBeforeUnmount(() => { ++generation })
</script>

<template>
  <div class="summary-panel">
    <div class="range-buttons" role="group" aria-label="汇总日期范围">
      <button v-for="n in [7, 30, 90, 0]" :key="n" :aria-pressed="range === n" @click="selectRange(n)">
        {{ n ? '近 ' + n + ' 天' : '自定义' }}
      </button>
      <button v-if="range" class="icon-button" aria-label="刷新汇总" title="刷新汇总" :disabled="loading" @click="load"><UiIcon name="refresh" /></button>
    </div>
    <form v-if="!range" class="summary-filters" @submit.prevent="load">
      <label>开始日期<input v-model="start" type="date" required :max="end || today" :disabled="loading" /></label>
      <label>结束日期<input v-model="end" type="date" required :min="start || undefined" :max="today" :disabled="loading" /></label>
      <button class="primary-button" :disabled="loading || !!rangeError">查看汇总</button>
    </form>
    <p v-if="!range && rangeError" class="error" role="alert">{{ rangeError }}</p>
    <p v-if="loading" class="message" role="status">正在核对所选范围内的学习记录…</p>
    <div v-else-if="error" class="empty-state">
      <p class="error" role="alert">{{ error }}</p>
      <button class="secondary-button" :disabled="!!rangeError" @click="load">重新查询</button>
    </div>
    <template v-if="report">
      <p class="report-caption">{{ report.start_date }} 至 {{ report.end_date }} · 本人全部领域</p>
      <p v-if="report.summary.attempts" class="overview" role="status">
        这 {{ report.calendar_days }} 天里，你有 <strong>{{ report.summary.active_days }}</strong> 天进行了学习，共完成
        <strong>{{ report.summary.attempts }}</strong> 次练习，其中 <strong>{{ report.summary.correct }}</strong> 次回答正确。
      </p>
      <div v-else class="no-data">
        <h2>这段时间没有作答记录</h2>
        <p class="muted">可以换一个日期范围，或先完成今天的练习。</p>
        <button class="secondary-button" @click="emit('navigate', 'practice')">去做每日练习</button>
      </div>
      <LearningTrend v-if="report.summary.attempts" :days="report.daily" />
      <dl class="metrics">
        <div>
          <dt>学习频率</dt>
          <dd><strong>{{ rate(report.summary.learning_frequency) }}</strong><span>学习 {{ report.summary.active_days }} 天 / 共 {{ report.calendar_days }} 天，日均 {{ report.summary.average_daily_attempts }} 次练习</span></dd>
        </div>
        <div>
          <dt>作答正确率</dt>
          <dd><strong>{{ rate(report.summary.accuracy) }}</strong><span>正确 {{ report.summary.correct }} 次 / 共作答 {{ report.summary.attempts }} 次</span></dd>
        </div>
        <div>
          <dt>已完成复习按期率</dt>
          <dd><strong>{{ rate(report.summary.completed_review_on_time_rate) }}</strong><span>按期 {{ report.summary.on_time_reviews }} 次 / 已完成 {{ report.summary.review_attempts }} 次复习，逾期 {{ report.summary.late_reviews }} 次</span></dd>
        </div>
      </dl>

      <details v-if="report.summary.attempts">
        <summary>按知识领域</summary>
        <table>
          <thead><tr><th>领域</th><th>学习天数</th><th>作答次数</th><th>正确率</th><th>按期 / 已复习</th></tr></thead>
          <tbody><tr v-for="item in report.by_domain" :key="item.domain_code">
            <th>{{ domainName(item.domain_code) }}</th><td>{{ item.active_days }}</td><td>{{ item.attempts }}</td>
            <td>{{ rate(item.accuracy) }}</td><td>{{ item.on_time_reviews }} / {{ item.review_attempts }}</td>
          </tr></tbody>
        </table>
        <p class="muted">同一天学习多个领域，整体学习天数只计 1 天。</p>
      </details>
      <details v-if="report.summary.attempts">
        <summary>按练习类型</summary>
        <table>
          <thead><tr><th>类型</th><th>作答次数</th><th>正确次数</th><th>正确率</th></tr></thead>
          <tbody><tr v-for="item in report.by_source" :key="item.source">
            <th>{{ item.source === 'daily' ? '每日练习' : '个人复习' }}</th><td>{{ item.attempts }}</td>
            <td>{{ item.correct }}</td><td>{{ rate(item.accuracy) }}</td>
          </tr></tbody>
        </table>
      </details>
      <details>
        <summary>逐日明细</summary>
        <div class="daily-table" tabindex="0" role="region" aria-label="逐日作答明细">
          <table>
            <thead><tr><th>日期</th><th>每日 / 复习</th><th>正确 / 作答</th><th>按期 / 逾期复习</th></tr></thead>
            <tbody><tr v-for="day in report.daily" :key="day.date">
              <th>{{ day.date }}</th><td>{{ day.daily_attempts }} / {{ day.review_attempts }}</td>
              <td>{{ day.correct }} / {{ day.attempts }}</td><td>{{ day.on_time_reviews }} / {{ day.late_reviews }}</td>
            </tr></tbody>
          </table>
        </div>
      </details>
    </template>
    <details>
      <summary>指标计算与数据核对</summary>
      <ul>
        <li>按作答时的本地日期统计，包含首尾两天，最多 366 天、10,000 条作答。有正式作答的日期计为学习日，学习频率按全部日历天数计算。</li>
        <li>每次单选题正式作答计一次，重试不重复计数。正确率按总正确次数除以总作答次数计算，使用当时的成绩与题目版本。</li>
        <li>按期率只计算所选期间内已完成的个人复习。作答日不晚于原定复习日即为按期，原定日期可在范围外。未完成的计划和每日题不参与计算。</li>
        <li>分母为零时显示“暂无数据”。趋势中每 7 天从所选起始日算起，按月时使用自然月，首尾只统计范围内的日期。</li>
        <li v-if="report">已核对导出数据与数据库，并用同一时点的原始记录重新计算汇总，两项核对均通过。</li>
      </ul>
    </details>
    <p v-if="report" class="snapshot">统计截止 {{ snapshotTime }}（{{ report.timezone }}）<span v-if="report.includes_today">，今天尚未结束。</span>新作答需重新查询。</p>
  </div>
</template>

<style scoped>
.summary-panel { max-width: 960px; }
.range-buttons { display: flex; gap: 20px; margin-top: 16px; align-items: center; border-bottom: 1px solid var(--line); }
.range-buttons button { min-height: var(--tap); color: var(--muted); font-size: var(--label); }
.range-buttons button[aria-pressed] { padding-inline: 4px; border-bottom: 2px solid transparent; }
.range-buttons button:is(:hover, [aria-pressed=true]) { color: var(--accent); }
.range-buttons button[aria-pressed=true] { border-color: var(--accent); font-weight: 600; }
.range-buttons .icon-button { margin-left: auto; }
.summary-filters { display: flex; flex-wrap: wrap; gap: 12px; align-items: end; margin-block: 16px; }
.summary-filters label { display: grid; gap: 6px; font-size: var(--label); min-width: 0; }
.report-caption, .snapshot { font-size: var(--small); color: var(--muted); margin-top: 20px; }
.overview { margin-top: 8px; font-size: var(--heading); line-height: 1.8; }
.overview strong { font-weight: 600; }
.no-data { display: grid; gap: 12px; justify-items: start; margin-top: 20px; }
.metrics { margin: 24px 0; border-top: 1px solid var(--line); font-size: var(--label); }
.metrics > div { display: grid; grid-template-columns: 11em 1fr; border-bottom: 1px solid var(--line); padding: 12px 0; align-items: baseline; }
.metrics dd { display: grid; grid-template-columns: 7em 1fr; align-items: baseline; }
.metrics strong { font-weight: 600; font-size: var(--heading); }
.metrics span { color: var(--muted); }
details { padding-block: 4px; border-bottom: 1px solid var(--line); }
details[open] { padding-bottom: 16px; }
details ul { padding-left: 20px; font-size: var(--label); color: var(--muted); }
details li + li { margin-top: 8px; }
table { width: 100%; border-collapse: collapse; font-size: var(--label); }
th, td { text-align: right; font-weight: 400; padding: 10px 4px; border-bottom: 1px solid var(--line); }
tr th:first-child { text-align: left; padding-left: 0; }
thead th { color: var(--muted); background: var(--sidebar); }
.daily-table { max-height: 360px; overflow: auto; }
.daily-table thead { position: sticky; top: 0; }
.daily-table tbody th { white-space: nowrap; }
details p { margin-top: 12px; }
@media (max-width: 700px) {
  .metrics > div { grid-template-columns: 1fr auto; gap: 4px; }
  .metrics dd { display: contents; }
  .metrics span { grid-column: 1 / -1; font-size: var(--small); }
  .range-buttons { gap: 4px; justify-content: space-between; }
  .range-buttons .icon-button { margin-left: 0; }
  .summary-filters { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .summary-filters input { padding-inline: 6px; width: 100%; }
  .overview { font-size: var(--body); }
  th, td { padding: 10px 3px; }
}
</style>
