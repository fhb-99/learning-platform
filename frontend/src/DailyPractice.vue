<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, watch } from 'vue'
import PracticeQuestion from './PracticeQuestion.vue'
import type { QuestionContent, Result } from './practiceTypes'
import { api, errorMessage } from './session'

type Daily = { date: string; track_id: number; assignment: (QuestionContent & { id: number }) | null }
const props = defineProps<{ trackId: number; refresh: number }>()
const emit = defineEmits<{
  busy: [value: boolean]
  date: [day: string]
  navigate: [view: 'review' | 'history']
}>()
const daily = ref<Daily | null>(null)
const error = ref('')
const question = ref<InstanceType<typeof PracticeQuestion>>()
const fallback = ref<HTMLElement>()
let request = 0

async function load(recover = false) {
  const version = ++request
  daily.value = null
  error.value = ''
  emit('date', '')
  try {
    const data = await api<Daily>('/today?track_id=' + props.trackId)
    if (version !== request) return
    if (data.track_id !== props.trackId) {
      error.value = '题目与当前方向不一致，请重新加载。'
      return
    }
    daily.value = data
    emit('date', data.date)
  } catch (cause) {
    if (version === request) error.value = errorMessage(cause)
  } finally {
    if (recover) {
      await nextTick()
      if (version === request) {
        if (question.value) question.value.focusContent()
        else fallback.value?.focus()
      }
    }
  }
}

function complete(result: Result) {
  if (daily.value?.assignment) daily.value.assignment.result = result
}

watch(() => [props.trackId, props.refresh], () => load(), { immediate: true })
onBeforeUnmount(() => { ++request })
</script>

<template>
  <div v-if="error" class="empty-state">
    <p class="error" role="alert">{{ error }}</p>
    <button ref="fallback" class="secondary-button" @click="load(true)">重新加载题目</button>
  </div>
  <p v-else-if="!daily" class="message" role="status">正在读取今日题目…</p>
  <div v-else-if="!daily.assignment" class="empty-state">
    <h2 ref="fallback" tabindex="-1">这个方向今天暂无题目</h2>
    <p>可以切换学习方向，或查看有没有到期的复习。</p>
    <button class="secondary-button" @click="emit('navigate', 'review')">查看到期复习</button>
  </div>
  <PracticeQuestion v-else ref="question" :question="daily.assignment" :day="daily.date" :target="{ daily_assignment_id: daily.assignment.id }"
    @busy="emit('busy', $event)" @completed="complete" @reload="load(true)">
    <div class="actions">
      <button class="primary-button" @click="emit('navigate', 'review')">查看到期复习</button>
      <button class="text-button" @click="emit('navigate', 'history')">查看学习记录</button>
    </div>
  </PracticeQuestion>
</template>
