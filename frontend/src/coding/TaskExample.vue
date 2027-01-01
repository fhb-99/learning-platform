<script setup lang="ts">
import { computed } from 'vue'
import { ChevronDown } from '@lucide/vue'
import type { TaskPackage } from './model'

const props = defineProps<{ example: TaskPackage['example'] }>()

const notes = computed(() => props.example.input.trim().split('\n').map((line, index) => {
  const [op, channel, frame] = line.trim().split(/\s+/)
  if (!index) return `容量 ${op} 帧`
  if (op === 'push') return `通道 ${channel} 写入帧 ${frame}`
  if (op === 'read') return channel ? `读取通道 ${channel}` : '读取缓存'
  return ''
}))

// 只提取公开输出中的帧号用于速读，原始字段和顺序始终以题包为准。
function frameIds(frames: number[][]) {
  if (!frames.every(frame => Array.isArray(frame) && Number.isInteger(frame[1]))) throw new Error()
  return frames.map(frame => frame[1]).join(', ') || '空'
}
const reads = computed(() => {
  try {
    return props.example.expected.trim().split('\n').map(line => {
      const row = JSON.parse(line)
      if (row.location !== row.recorder_location || !Number.isInteger(row.calls)) throw new Error()
      return { query: row.location == null ? 'read' : 'read ' + row.location,
        cache: frameIds(row.cache), recorder: frameIds(row.recorder) }
    })
  } catch {
    // 新版题包若调整了输出格式，直接展示原文。
    return []
  }
})
</script>

<template>
  <div class="example">
    <div class="input">
      <div class="sample-label">输入</div>
      <div class="commands">
        <pre>{{ example.input.trim() }}</pre>
        <div class="notes">{{ notes.join('\n') }}</div>
      </div>
    </div>
    <div class="expected">
      <div class="sample-label">预期输出 <span v-if="reads.length">按查询顺序显示帧号</span></div>
      <table v-if="reads.length" aria-label="每次查询的预期帧号">
        <thead><tr><th scope="col">查询</th><th scope="col">缓存</th><th scope="col">录像端</th></tr></thead>
        <tbody><tr v-for="(read, index) in reads" :key="index">
          <th scope="row">{{ read.query }}</th><td>{{ read.cache }}</td><td>{{ read.recorder }}</td>
        </tr></tbody>
      </table>
      <details :open="!reads.length">
        <summary>完整输出与字段说明 <ChevronDown aria-hidden="true" /></summary>
        <pre>{{ example.expected.trim() }}</pre>
        <p>首行是容量。push 后依次填写通道号、帧号、毫秒时间戳和关键帧标记（1 或 0）。read 读取快照并交给录像端，clear 清空缓存。</p>
        <p>cache 是缓存快照，recorder 是录像端收到的帧，calls 是累计调用次数。</p>
      </details>
    </div>
  </div>
</template>

<style scoped>
.example { background: var(--wb-surface); border: 1px solid var(--wb-line); border-radius: 10px; overflow: hidden; }
.input, .expected { padding: 12px 16px; }
.expected { border-top: 1px solid var(--wb-line); padding-bottom: 4px; }
.sample-label { display: flex; align-items: baseline; flex-wrap: wrap; gap: 0 12px; font-weight: 600; }
.sample-label span, p { font-size: 13px; font-weight: 400; color: var(--wb-dim); }
.commands { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-top: 6px; }
pre { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; font: 14px/22px var(--wb-mono); }
.notes { white-space: pre-line; color: var(--wb-dim); font-size: 13px; line-height: 22px; user-select: none; }
table { width: 100%; table-layout: fixed; text-align: left; border-spacing: 0; margin-top: 4px; }
th, td { font-weight: 400; padding: 2px 4px 2px 0; }
th:first-child { width: 24%; }
thead { font-size: 13px; color: var(--wb-dim); }
tbody { font: 14px/1.5 var(--wb-mono); }
td { color: var(--wb-green); font-weight: 600; }
summary { display: flex; align-items: center; gap: 4px; width: fit-content; cursor: pointer; font-size: 13px; min-height: 36px; color: var(--wb-green); }
summary::-webkit-details-marker { display: none; }
summary:hover { text-decoration: underline; }
details[open] svg { transform: rotate(180deg); }
details pre { font-size: 13px; margin-top: 0; }
p { margin: 8px 0; }
@media (max-width: 840px) { summary { min-height: 44px; } }
@container (max-width: 370px) {
  .input, .expected { padding-inline: 12px; }
  .commands { grid-template-columns: 1.15fr 1fr; gap: 8px; }
  tbody, .commands pre { font-size: 13px; }
  th:first-child { width: 23%; }
}
@container (max-width: 320px) {
  tbody, .commands pre, .notes { font-size: 12px; }
}
@container (max-width: 280px) {
  .notes { display: none; }
  .commands { display: block; }
}
</style>
