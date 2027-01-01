<script setup lang="ts">
import { ref } from 'vue'
import { questions, type EvidenceForm } from './model'

const form = defineModel<EvidenceForm>({required: true})
defineProps<{ input: string; readonly: boolean }>()
const emit = defineEmits<{ open: [path: string] }>()
const reproduction = ref<HTMLElement>()
const explanation = ref<HTMLElement>()
function locate(code: 'B1' | 'B5') {
  const heading = code === 'B1' ? reproduction.value : explanation.value
  heading?.focus({ preventScroll: true })
  heading?.scrollIntoView({ block: 'start' })
}
defineExpose({ locate })
const first = [
  ['read', '第几次查询', '从 1 开始'], ['location', '通道号', '有符号整数'],
  ['expected', '预期帧号', '按接收顺序填写'], ['actual', '实际帧号', '以故障版为准'],
] as const
</script>

<template>
  <div class="bug-evidence">
    <h2 ref="reproduction" tabindex="-1">B1　复现记录</h2>
    <p class="wb-note">先重放 <button class="inline" @click="emit('open', 'replay.txt')">replay.txt</button>，记录故障版第一次偏离预期的查询。复现材料会和本轮代码一起保存。</p>
    <fieldset :disabled="readonly">
      <div class="wb-wrap">
        <label for="wb-input">复现输入</label>
        <button class="wb-link" :disabled="!!form.input" @click="form.input = input">填入随题输入</button>
      </div>
      <textarea id="wb-input" v-model="form.input" name="input" rows="6" placeholder="先写容量，再逐行填入操作" class="wb-mono" spellcheck="false" />
      <div class="pair">
        <label v-for="[key, title, hint] in first" :key="key">{{ title }}
          <input v-model="form[key]" :name="key" type="text" :placeholder="hint" autocomplete="off" />
        </label>
      </div>
      <p class="wb-note">帧号用逗号分隔，空序列填 []。一组最多 128 帧。</p>
      <h2 ref="explanation" tabindex="-1">B5　修复说明</h2>
      <p class="wb-note">每栏最多 2048 字节。系统检查材料是否齐全，分析内容由人工复核。</p>
      <label v-for="[key, label, hint] in questions" :key="key">{{ label }}
        <textarea v-model="form[key]" :name="key" rows="3" :placeholder="hint" />
      </label>
    </fieldset>
  </div>
</template>

<style scoped>
.bug-evidence { padding: 0 20px 30px; }
h2 { margin: 20px 0 8px; font-size: 17px; scroll-margin-top: 20px; }
h2:focus-visible { outline: 2px solid var(--wb-green); outline-offset: 4px; border-radius: 4px; }
p { margin: 4px 0 10px; }
fieldset { padding: 0; margin: 0; border: none; min-width: 0; }
.pair { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0 9px; }
button.inline { color: var(--wb-green); text-decoration: underline; }
label { display: block; font-size: 13px; font-weight: 600; margin-top: 9px; }
.wb-wrap { justify-content: space-between; }
.wb-wrap label { margin: 0; }
input, textarea { display: block; width: 100%; border: 1px solid #cbd8d2; border-radius: 7px; resize: vertical; padding: 8px; font-family: inherit; font-size: 14px; line-height: 1.6; font-weight: 400; color: inherit; margin-top: 5px; }
input:disabled, textarea:disabled { color: #3b5248; opacity: 1; }
input::placeholder, textarea::placeholder { color: var(--wb-dim); opacity: 1; }
@media(max-width: 840px) { input, textarea { font-size: 16px; } }
</style>
