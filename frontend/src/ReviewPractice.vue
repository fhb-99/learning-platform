<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { api, errorMessage } from './session'
import { displayDate } from './learningDates'
import { locateDetail, rememberListPosition } from './listPosition'
import PracticeQuestion from './PracticeQuestion.vue'
import UiIcon from './UiIcon.vue'
import type { QuestionContent, Result } from './practiceTypes'

type ReviewItem = { question_id: number; stem: string; track_name: string; due_date: string; overdue_days: number; reason: string }
type Queue = { date: string; total: number; items: ReviewItem[] }
type Review = QuestionContent & { question_id: number; basis_attempt_id: number; date: string; due_date: string; reason: string; can_submit: boolean }
const props = defineProps<{ domainCode: string }>()
const emit = defineEmits<{ busy: [value: boolean]; date: [day: string]; navigate: [view: 'practice' | 'history'] }>()
const pageSize = 20
const offset = ref(0)
const queue = ref<Queue | null>(null)
const detail = ref<Review | null>(null)
const selectedId = ref(Number(new URLSearchParams(location.hash.slice(1)).get('review')) || 0)
const loading = ref(false)
const submitting = ref(false)
const error = ref('')
const next = ref<Queue | null>(null)
const nextError = ref('')
const listStart = ref<HTMLElement>()
const detailStart = ref<HTMLElement>()
const position = rememberListPosition()
let generation = 0

function fetchQueue(start: number, count = pageSize) {
  const params = new URLSearchParams({ domain_code: props.domainCode, offset: String(start), limit: String(count) })
  return api<Queue>('/reviews?' + params)
}

async function loadQueue(restore = false, focusHeading = true) {
  if (submitting.value) return
  const version = ++generation
  selectedId.value = 0
  locateDetail('review', 0)
  loading.value = true
  detail.value = queue.value = null
  error.value = ''
  try {
    let data = await fetchQueue(offset.value)
    if (version !== generation) return
    // 其他窗口可能刚完成了末页的最后一题，按最新总数回退到最近的有效页。
    while (offset.value && offset.value >= data.total) {
      offset.value = Math.max(0, Math.floor((data.total - 1) / pageSize) * pageSize)
      data = await fetchQueue(offset.value)
      if (version !== generation) return
    }
    queue.value = data
    emit('date', data.date)
  } catch (cause) {
    if (version === generation) error.value = errorMessage(cause)
  } finally {
    if (version === generation) loading.value = false
  }
  if (version !== generation || !queue.value) return
  await nextTick()
  if (restore) {
    await position.restore(queue.value.items.map(item => item.question_id), id => document.getElementById('review-' + id), listStart.value, offset.value)
  } else if (focusHeading && listStart.value) {
    window.scrollTo(0, 0)
    listStart.value.focus({ preventScroll: true })
  }
}

async function findNext() {
  const version = generation
  next.value = null
  nextError.value = ''
  try {
    // 始终从真实队首继续，不用旧总数减一，也不把下一次安排当作待复习任务。
    const data = await fetchQueue(0, 1)
    if (version === generation) next.value = data
  } catch (cause) {
    if (version === generation) nextError.value = errorMessage(cause)
  }
}

async function open(id: number, index?: number) {
  if (submitting.value) return
  if (index !== undefined) position.remember(id, offset.value + index)
  const version = ++generation
  selectedId.value = id
  locateDetail('review', id)
  loading.value = true
  error.value = nextError.value = ''
  detail.value = next.value = null
  try {
    const data = await api<Review>('/reviews/' + id)
    if (version !== generation) return
    detail.value = data
    emit('date', data.date)
    if (data.result) void findNext()
  } catch (cause) {
    if (version === generation) error.value = errorMessage(cause)
  } finally {
    if (version === generation) loading.value = false
  }
  if (version !== generation) return
  await nextTick()
  window.scrollTo(0, 0)
  detailStart.value?.focus({ preventScroll: true })
}

function complete(result: Result) {
  if (!detail.value) return
  detail.value.result = result
  detail.value.can_submit = false
  void findNext()
}

function page(direction: number) {
  offset.value += direction * pageSize
  void loadQueue()
}
function setBusy(value: boolean) {
  submitting.value = value
  emit('busy', value)
}
function reload() {
  if (selectedId.value) void open(selectedId.value)
  else void loadQueue()
}
onMounted(() => selectedId.value ? open(selectedId.value) : loadQueue(false, false))
onBeforeUnmount(() => { ++generation })
</script>

<template>
  <div class="review">
    <div class="toolbar">
      <button v-if="selectedId" ref="detailStart" class="text-button" :disabled="submitting" @click="loadQueue(true)">
        <UiIcon name="back" />返回到期列表
      </button>
      <h2 v-else-if="queue" ref="listStart" tabindex="-1">{{ queue.total ? queue.total + ' 道题待复习' : '当前领域没有到期任务' }}</h2>
      <button v-if="!error" class="icon-button" :disabled="loading || submitting" aria-label="重新加载复习安排"
        title="重新加载复习安排" @click="reload"><UiIcon name="refresh" /></button>
    </div>
    <p v-if="loading" class="message" role="status">正在读取复习安排…</p>
    <div v-else-if="error" class="empty-state">
      <p class="error" role="alert">{{ error }}</p>
      <button class="secondary-button" @click="reload">重新加载复习安排</button>
    </div>
    <template v-else-if="detail">
      <p v-if="!detail.result" class="muted">
        {{ !detail.can_submit ? '尚未到期，计划在' + displayDate(detail.due_date) + '复习' : detail.due_date === detail.date ? '今日到期' : displayDate(detail.due_date) + '到期，已逾期' }}
        · {{ detail.reason.replace(/^本次/, '上次') }}
      </p>
      <PracticeQuestion :question="detail" :day="detail.date"
        :target="detail.can_submit || detail.result ? { question_id: detail.question_id, basis_attempt_id: detail.basis_attempt_id } : undefined"
        @busy="setBusy" @completed="complete" @reload="reload">
        <div v-if="nextError" class="actions">
          <p role="alert" class="error">无法读取剩余复习任务。{{ nextError }}</p>
          <button class="secondary-button" @click="findNext">重新获取队列</button>
        </div>
        <p v-else-if="!next" role="status" class="muted queue-status">正在确认剩余题目…</p>
        <div v-else-if="next.items.length" class="actions">
          <button class="primary-button" @click="open(next.items[0].question_id)">复习下一题</button>
          <span class="muted" role="status">当前领域还有 {{ next.total }} 道到期题</span>
        </div>
        <div v-else-if="!next.total" class="finished">
          <h3 aria-live="polite">这个领域的到期题已全部复习完</h3>
          <div class="actions">
            <button class="primary-button" @click="emit('navigate', 'practice')">去做每日练习</button>
            <button class="text-button" @click="emit('navigate', 'history')">查看学习记录</button>
          </div>
        </div>
      </PracticeQuestion>
    </template>
    <template v-else-if="queue">
      <button v-if="!queue.total" class="primary-button" @click="emit('navigate', 'practice')">去做每日练习</button>
      <ul v-else class="review-list" aria-label="按到期时间排序">
        <li v-for="(item, index) in queue.items" :key="item.question_id">
          <button :id="'review-' + item.question_id" class="review-row" @click="open(item.question_id, index)">
            <span class="due" :class="{ late: item.overdue_days }">{{ item.overdue_days ? '已逾期 ' + item.overdue_days + ' 天' : '今日到期' }}
              <small>{{ displayDate(item.due_date, queue.date) }}</small>
            </span>
            <span class="review-item"><strong>{{ item.stem }}</strong>
              <small>{{ item.track_name }} · {{ item.reason.replace(/^本次/, '上次') }}</small>
            </span>
            <span class="start">开始复习</span>
          </button>
        </li>
      </ul>
      <div v-if="queue.total > pageSize" class="pager">
        <button class="secondary-button" :disabled="!offset" @click="page(-1)">上一页</button>
        <span>{{ offset + 1 }}–{{ Math.min(offset + pageSize, queue.total) }}</span>
        <button class="secondary-button" :disabled="offset + pageSize >= queue.total" @click="page(1)">下一页</button>
      </div>
    </template>
  </div>
</template>

<style scoped>
.review-list { list-style: none; padding: 0; }
.review-list li { border-top: 1px solid var(--line); }
.review-row {
  display: grid; align-items: center; grid-template-columns: 100px minmax(0, 1fr) auto;
  width: 100%; gap: 16px; padding: 20px 0; text-align: left; line-height: 1.6;
}
.review-row strong { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow: hidden; font-size: var(--body); font-weight: 500; }
.review-row small { display: block; margin-top: 4px; color: var(--muted); font-size: var(--small); }
.due { font-size: var(--label); }
.late { color: var(--error); }
.start { color: var(--accent); font-size: var(--label); font-weight: 500; }
.review-row:is(:hover, :focus-visible) .start { text-decoration: underline; text-underline-offset: 4px; }
.toolbar .icon-button { margin-left: auto; margin-right: -10px; }
.toolbar .text-button { padding-left: 0; }
.finished h3 { margin-bottom: 12px; }
/* 队列结果晚于判题返回，为结束标题和操作预留位置，避免按钮落到固定导航下面。 */
.queue-status { min-height: calc(1.45rem + 12px + var(--tap)); }
@media (max-width: 600px) {
  .review-row { grid-template-columns: minmax(0, 1fr) auto; gap: 8px; padding-block: 16px; }
  .due { display: flex; align-items: baseline; gap: 8px; }
  .due small { margin: 0; }
  .review-item { grid-column: 1 / -1; }
  .start { grid-row: 1; grid-column: 2; }
}
</style>
