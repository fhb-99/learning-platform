<script setup lang="ts">
import { computed } from 'vue'
import { diffLines } from 'diff'
import { formOf, questions, type Material } from './model'

const props = defineProps<{ base: Material; target: Material; from: string; to: string }>()
const fields = { input: '复现输入', read: '首次差异查询序号', location: '通道', expected: '预期帧号',
  actual: '实际帧号', ...Object.fromEntries(questions.map(([key, label]) => [key, label])) }
function parts(item: Material) {
  const form = formOf(item.evidence)
  return { ...item.files, '复现与说明': (Object.entries(form) as [keyof typeof form, string][])
    .map(([name, text]) => text ? `${fields[name as keyof typeof fields]}　${text}\n` : '').join('') }
}
const changes = computed(() => {
  const before: Record<string, string> = parts(props.base)
  const after: Record<string, string> = parts(props.target)
  return Object.keys(after).filter(name => before[name] !== after[name]).map(name => {
    const left = before[name] ?? ''
    const right = after[name]
    // 对极端逐行变化限制计算开销。超出上限时仍提供两份原文。
    const groups = diffLines(left, right, {maxEditLength: 900, timeout: 80})
    return { name, left, right, groups, additions: groups?.reduce((n, g) => n + (g.added ? g.count : 0), 0),
      removals: groups?.reduce((n, g) => n + (g.removed ? g.count : 0), 0) }
  })
})
</script>

<template>
  <div class="wb-diff">
    <p><span>− {{ from }}</span> <span>＋ {{ to }}</span> · {{ changes.length }} 项有变化</p>
    <details v-for="item in changes" :key="item.name" open>
      <summary>
        {{ item.name }}
        <template v-if="item.groups"><b>+{{ item.additions }}</b><em>−{{ item.removals }}</em></template>
      </summary>
      <pre v-if="item.groups"><span v-for="(g, i) in item.groups" :key="i" :class="{ added: g.added, removed: g.removed }">{{ g.value.replace(/\n$/, '').split('\n').map(s => (g.added ? '+ ' : g.removed ? '− ' : '  ') + s).join('\n') }}{{ !g.value.endsWith('\n') ? ' ↵ 无末尾换行' : '' }}</span></pre>
      <template v-else><pre><span class="removed">{{ item.left }}</span><span class="added">{{ item.right }}</span></pre></template>
    </details>
    <p v-if="!changes.length">两份内容一致。</p>
  </div>
</template>

<style scoped>
.wb-diff { font-size: 13px; }
p > span { margin-right: 10px; }
details { margin-top: 10px; border: 1px solid var(--wb-line); border-radius: 9px; overflow: hidden; }
summary { padding: 9px 12px; background: #f6f8f9; cursor: pointer; font: 600 13px/1.6 var(--wb-mono); }
b, em { margin-left: 10px; font-style: normal; color: var(--wb-green); }
em { color: #a63b35; }
pre { white-space: pre; overflow: auto; background: #fff; color: #41525d; font: 13px/1.65 var(--wb-mono); margin: 0; max-height: 44dvh; }
pre span { display: block; width: max-content; min-width: 100%; padding: 0 12px; }
.added { background: #e2f6e9; color: #115137; }
.removed { background: #ffebe8; color: #8f2c26; }
</style>
