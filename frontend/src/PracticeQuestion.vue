<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { account, answerDrafts, api, ApiError, errorMessage } from './session'
import { displayDate, localToday, shiftDay } from './learningDates'
import type { QuestionContent, Result } from './practiceTypes'
import UiIcon from './UiIcon.vue'

type Target = { daily_assignment_id: number } | { question_id: number; basis_attempt_id: number }
const props = defineProps<{
  question: QuestionContent
  day: string
  target?: Target
  historical?: boolean
}>()
const emit = defineEmits<{ busy: [value: boolean]; completed: [value: Result]; reload: [] }>()
const result = computed(() => props.question.result)
const correct = computed(() => result.value?.score === 100)
const target = props.target
const review = target && 'question_id' in target
const version = props.question.question_version_id
const draftId = [props.day, review ? 'review' : 'daily',
  review ? target.question_id : target?.daily_assignment_id, version, review ? target.basis_attempt_id : ''].join(':')
if (result.value) answerDrafts.delete(draftId)
const draft = target ? answerDrafts.get(draftId) : undefined
const answer = ref(draft?.answer ?? '')
const pendingKey = ref(draft?.pendingKey)
const submitting = ref(false)
const rejected = ref(false)
const failure = ref('')
const recovery = ref<HTMLButtonElement>()
const verdict = ref<HTMLElement>()
const stem = ref<HTMLElement>()
defineExpose({ focusContent: () => (verdict.value ?? stem.value)?.focus() })
const optionText = (id: string) => props.question.options.find(option => option.id === id)?.text
const sourceLabel = computed(() => {
  const source = props.question.source
  const first = source.split(/[；;。]/)[0]
  return first.length > 16 ? first.slice(0, 15) + '…' : first
})

function choose(id: string) {
  if (!target || submitting.value || pendingKey.value || rejected.value || result.value) return
  answer.value = id
  answerDrafts.set(draftId, { answer: id })
}

async function submit() {
  const user = account.value
  if (!user || !target || !answer.value || submitting.value || rejected.value || result.value) return
  const key = pendingKey.value ?? crypto.randomUUID()
  const path = review ? '/reviews/' + target.question_id + '/attempts' : '/attempts'
  const identity = review ? { basis_attempt_id: target.basis_attempt_id } : target
  submitting.value = true
  emit('busy', true)
  failure.value = ''
  try {
    const saved = await api<Result>(path, {
      method: 'POST', body: JSON.stringify({
        ...identity, question_version_id: version, answer: answer.value, idempotency_key: key,
      }),
    })
    if (account.value !== user) return
    answerDrafts.delete(draftId)
    pendingKey.value = undefined
    emit('completed', saved)
  } catch (cause) {
    if (account.value !== user) return
    // 明确拒绝必须重新读取题目。断网、超时和服务端异常保留原选择与同一提交标识。
    if (cause instanceof ApiError && cause.status >= 400 && cause.status < 500 && cause.status !== 408) {
      rejected.value = true
      pendingKey.value = undefined
      answerDrafts.delete(draftId)
      failure.value = cause.message
    } else {
      pendingKey.value = key
      answerDrafts.set(draftId, { answer: answer.value, pendingKey: key })
      failure.value = cause instanceof ApiError ? errorMessage(cause) : '连接中断或超时。'
    }
  } finally {
    submitting.value = false
    emit('busy', false)
    await nextTick()
    const focus = verdict.value ?? recovery.value
    focus?.focus({ preventScroll: true })
    // 小屏上优先让判题结论、解析和后续操作同时可见，错误则留在恢复入口附近。
    focus?.scrollIntoView({ block: verdict.value ? 'start' : 'nearest' })
  }
}
</script>

<template>
  <div class="question-block">
    <form v-if="!result" class="question-form" @submit.prevent="submit">
      <fieldset :disabled="submitting || !!pendingKey || rejected || !target">
        <legend ref="stem" tabindex="-1" class="stem">{{ question.stem }}</legend>
        <label v-for="option in question.options" :key="option.id" class="answer-option" :class="{ chosen: answer === option.id }">
          <input type="radio" :name="review ? 'review-answer' : 'daily-answer'" required :checked="answer === option.id"
            :value="option.id" @change="choose(option.id)" />
          <span class="option-key">{{ option.id }}</span><span class="option-text">{{ option.text }}</span>
        </label>
      </fieldset>
      <div v-if="!submitting && (pendingKey || rejected)" id="submission-error" role="alert" class="submission-error">
        <p v-if="pendingKey">提交结果尚未确认。{{ failure }}已保留选项 {{ answer }}，重试时会使用原答案。</p>
        <p v-else>{{ failure }}</p>
      </div>
      <div class="question-actions">
        <button v-if="rejected" ref="recovery" type="button" class="primary-button" aria-describedby="submission-error"
          @click="emit('reload')">重新加载查看{{ review ? '复习安排' : '今日题目' }}</button>
        <button v-else-if="target" ref="recovery" type="submit" class="primary-button" :disabled="!answer || submitting"
          :aria-describedby="pendingKey && !submitting ? 'submission-error' : undefined">
          {{ submitting ? '正在提交…' : pendingKey ? '重试原提交' : review ? '提交复习答案' : '提交答案' }}
        </button>
        <span v-if="submitting" class="muted" role="status">正在保存本次作答…</span>
        <details v-if="question.source" class="question-source">
          <summary><span class="visually-hidden">题目来源，</span>{{ sourceLabel }}<UiIcon name="down" /></summary>
          <p>{{ question.source }}</p>
        </details>
      </div>
    </form>

    <section v-else class="answer-result" aria-label="答题结果">
      <h2 class="stem">{{ question.stem }}</h2>
      <h3 ref="verdict" tabindex="-1" class="verdict" :class="correct ? 'success' : 'error'" aria-live="polite">
        <UiIcon :name="correct ? 'check' : 'close'" />{{ correct ? '回答正确' : '回答错误' }}
      </h3>
      <dl class="answers">
        <div :class="correct ? 'right' : 'wrong'">
          <dt>你的选择</dt><dd><strong>{{ result.answer }}</strong>{{ optionText(result.answer) }}<span v-if="correct" class="success">（正确答案）</span></dd>
        </div>
        <div v-if="!correct" class="right">
          <dt>正确答案</dt><dd><strong>{{ result.correct_answer }}</strong>{{ optionText(result.correct_answer) }}</dd>
        </div>
      </dl>
      <details class="original-options">
        <summary>查看全部选项{{ historical ? '' : '与来源' }}</summary>
        <p v-for="option in question.options" :key="option.id" class="option-text">{{ option.id }}　{{ option.text }}</p>
        <p v-if="!historical" class="muted">{{ question.source }}</p>
      </details>
      <h3>解析</h3>
      <p class="explanation">{{ result.explanation }}</p>
      <div class="review-summary" :class="{ 'history-schedule': historical }">
        <slot name="scheduled" />
        <p><span>{{ historical ? '当次安排的复习日期' : '下次复习' }}</span>
          <strong v-if="historical">{{ result.review_due_date }}</strong>
          <strong v-else>{{ displayDate(result.review_due_date) }}{{ result.review_due_date === shiftDay(localToday(), 1) ? '（明天）' : '' }}</strong>
        </p>
        <p class="muted">{{ result.review_reason }}</p>
        <slot name="current" />
        <p v-if="!historical" class="check-in"><UiIcon name="check" />{{ result.check_in_date === localToday() ? '今日' : displayDate(result.check_in_date) }}打卡已完成</p>
      </div>
      <slot />
    </section>
  </div>
</template>
