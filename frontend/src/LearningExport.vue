<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { account, errorMessage, exportLearningData } from './session'
import { localToday } from './learningDates'

const emit = defineEmits<{ busy: [value: boolean] }>()
const today = localToday()
const start = ref(today.slice(0, 7) + '-01')
const end = ref(today)
const includeAnswers = ref(false)
const busy = ref(false)
const error = ref('')
const success = ref('')
const submit = ref<HTMLButtonElement>()
let active = true
const rangeError = computed(() => {
  const days = (Date.parse(end.value) - Date.parse(start.value)) / 86400000
  if (!Number.isFinite(days)) return '请选择开始和结束日期。'
  if (days < 0) return '开始日期不能晚于结束日期。'
  return days >= 366 ? '最多导出 366 天，请缩短日期范围。' : ''
})
watch([start, end, includeAnswers], () => { error.value = success.value = '' })

async function download() {
  if (busy.value || rangeError.value) return
  const requestAccount = account.value
  const exportStart = start.value
  const exportEnd = end.value
  busy.value = true
  emit('busy', true)
  error.value = success.value = ''
  try {
    const blob = await exportLearningData(exportStart, exportEnd, includeAnswers.value)
    if (!active || account.value !== requestAccount) return
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = `learning-data-${exportStart}-${exportEnd}.zip`
    document.body.appendChild(link)
    link.click()
    link.remove()
    window.setTimeout(() => URL.revokeObjectURL(url), 1000)
    success.value = `${exportStart} 至 ${exportEnd} 的数据已通过核对，已开始下载。`
  } catch (cause) {
    if (active) error.value = errorMessage(cause)
  } finally {
    busy.value = false
    emit('busy', false)
    nextTick(() => submit.value?.focus())
  }
}
onBeforeUnmount(() => { active = false })
</script>

<template>
  <div class="export-panel">
    <p>下载你在全部领域的作答、打卡和复习计划。</p>
    <form @submit.prevent="download">
      <fieldset :disabled="busy">
        <legend>日期范围</legend>
        <div class="dates">
          <label>开始日期<input v-model="start" type="date" required :max="end || undefined" /></label>
          <label>结束日期<input v-model="end" type="date" required :min="start || undefined" /></label>
        </div>
        <p v-if="rangeError" class="error" role="alert">{{ rangeError }}</p>
        <p class="muted">含首尾两天。每次最多 366 天、10,000 条作答。</p>
        <label class="export-choice">
          <input v-model="includeAnswers" type="checkbox" aria-describedby="answer-hint" />
          <span>同时包含我提交的作答选项</span>
        </label>
        <p id="answer-hint" class="muted" aria-live="polite">
          {{ includeAnswers ? '包含提交的选项编号，不含标准答案。' : '默认隐藏所选答案，保留对错和复习安排。' }}
        </p>
      </fieldset>
      <div class="privacy">
        <p>复习计划以导出时的状态为准。</p>
        <p>ZIP 文件未加密。虽然不含用户名和账号编号，日期与学习轨迹仍属于个人数据，请妥善保管。</p>
      </div>
      <button ref="submit" class="primary-button" :disabled="busy || !!rangeError">{{ busy ? '正在核对并打包…' : '核对并下载 ZIP' }}</button>
      <p v-if="busy" class="muted" role="status">请稍候，正在生成本次导出文件。</p>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <p v-if="success" class="success" role="status">{{ success }}</p>
    </form>
    <details>
      <summary>文件格式和数据范围</summary>
      <p>ZIP 包含作答、打卡和复习计划的 Parquet 文件，以及字段说明、清单和核对报告。编号只能在同一批次内关联。没有记录时也会生成空数据文件。</p>
      <p>不包含密码、会话、题目正文和标准答案。系统没有采集点击、浏览轨迹或停留时长。</p>
    </details>
  </div>
</template>

<style scoped>
.export-panel { max-width: 640px; margin-top: 16px; }
.export-panel > p { color: var(--muted); font-size: var(--control-text); }
form { margin: 28px 0 24px; }
legend { font-weight: 600; }
.dates { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; max-width: 460px; margin: 12px 0 8px; }
.dates label { display: grid; gap: 6px; font-size: var(--label); }
.dates input { width: 100%; }
.export-choice { display: flex; gap: 12px; margin-top: 20px; align-items: center; min-height: var(--tap); cursor: pointer; }
.export-choice input { width: 18px; height: 18px; margin: 0; flex: none; }
#answer-hint { margin-left: 30px; }
.privacy { padding-top: 20px; margin-block: 28px 20px; border-top: 1px solid var(--line); font-size: var(--label); }
.privacy p + p, details p { margin-top: 6px; }
details { font-size: var(--label); color: var(--muted); line-height: 1.8; }
form > p { margin-top: 12px; }
@media (max-width: 550px) {
  form { margin-top: 20px; }
  .dates { column-gap: 12px; }
  .dates input { padding-inline: 6px; }
  .export-choice { margin-top: 12px; }
  .privacy { margin-block: 20px 16px; padding-top: 16px; }
  .primary-button { width: 100%; }
}
@media (max-width: 370px) { .dates { grid-template-columns: minmax(0, 1fr); } }
</style>
