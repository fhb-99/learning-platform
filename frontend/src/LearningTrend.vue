<script setup lang="ts">
import { computed, ref } from 'vue'
import { buildTrend, type DailyCounts } from './trend'
import { shortDate } from './learningDates'
import UiIcon from './UiIcon.vue'

const props = defineProps<{ days: DailyCounts[] }>()
const trend = computed(() => buildTrend(props.days))
const periods = computed(() => trend.value.periods)
const unit = computed(() => ({ day: '按日', week: '每 7 天', month: '按月' })[trend.value.mode])
const peak = computed(() => Math.max(1, ...periods.value.map(p => p.daily + p.review)))
const step = computed(() => Math.ceil(peak.value / 4))
const top = computed(() => Math.ceil(peak.value / step.value) * step.value)
const ticks = computed(() => Array.from({ length: top.value / step.value + 1 }, (_, i) => i * step.value))
const index = ref(periods.value.length - 1)
const period = computed(() => periods.value[index.value])
const periodLabel = computed(() => {
  const p = period.value
  return p.start === p.end ? p.start : p.start + ' 至 ' + p.end
})
const description = computed(() => periodLabel.value + '，每日练习 ' + period.value.daily + ' 次，个人复习 ' + period.value.review + ' 次')
const labels = computed(() => {
  const last = periods.value.length - 1
  const count = Math.min(5, last + 1)
  return Array.from({ length: count }, (_, i) => {
    const at = count === 1 ? 0 : Math.round(i * last / (count - 1))
    const date = periods.value[at].start
    const acrossYears = periods.value[0].start.slice(0, 4) !== periods.value[last].end.slice(0, 4)
    const month = acrossYears && (at === 0 || at === last) ? date.slice(0, 7).replace('-', '/') : Number(date.slice(5, 7)) + '月'
    return { at, text: trend.value.mode === 'month' ? month : shortDate(date) }
  })
})

function select(value: number) {
  index.value = Math.min(periods.value.length - 1, Math.max(0, value))
}

function inspect(event: PointerEvent) {
  if (event.pointerType !== 'mouse' && !event.buttons) return
  const area = (event.currentTarget as HTMLElement).getBoundingClientRect()
  select(Math.floor((event.clientX - area.left) / area.width * periods.value.length))
}

function onKey(event: KeyboardEvent) {
  const keys: Record<string, number> = {
    ArrowLeft: index.value - 1, ArrowDown: index.value - 1, ArrowRight: index.value + 1,
    ArrowUp: index.value + 1, Home: 0, End: periods.value.length - 1,
  }
  if (event.key in keys) {
    event.preventDefault()
    select(keys[event.key])
  }
}
</script>

<template>
  <section v-if="period" class="trend" aria-label="学习趋势">
    <div class="trend-heading">
      <h2>学习趋势 <span>{{ unit }} · 次</span></h2>
      <div class="legend"><span>每日练习</span><span>个人复习</span></div>
    </div>
    <div class="chart">
      <div v-for="tick in ticks" :key="tick" class="gridline" :style="{ bottom: tick / top * 100 + '%' }" aria-hidden="true">
        <span>{{ tick }}</span>
      </div>
      <div class="plot" tabindex="0" role="slider" aria-label="查看各时段作答次数" :aria-valuemin="1"
        :aria-valuemax="periods.length" :aria-valuenow="index + 1" :aria-valuetext="description"
        @keydown="onKey" @pointerdown="inspect" @pointermove="inspect">
        <div v-for="(p, i) in periods" :key="p.start" class="column" :class="{ active: index === i }" aria-hidden="true">
          <div class="bar review-bar" :style="{ height: p.review / top * 100 + '%' }"></div>
          <div class="bar daily-bar" :style="{ height: p.daily / top * 100 + '%' }"></div>
        </div>
      </div>
      <span v-for="label in labels" :key="label.at" class="tick-label" aria-hidden="true"
        :style="{ left: (label.at + .5) / periods.length * 100 + '%' }">{{ label.text }}</span>
    </div>
    <div class="readout">
      <button class="icon-button" aria-label="上一个时段" :disabled="index === 0" @click="select(index - 1)"><UiIcon name="back" /></button>
      <p aria-live="polite" aria-atomic="true">
        <strong>{{ periodLabel }}</strong>
        <span>每日练习 {{ period.daily }} 次　个人复习 {{ period.review }} 次</span>
      </p>
      <button class="icon-button forward" aria-label="下一个时段" :disabled="index === periods.length - 1" @click="select(index + 1)"><UiIcon name="back" /></button>
    </div>
  </section>
</template>

<style scoped>
.trend { margin-top: var(--section); --daily: #35694d; --review: #768ba4; }
.trend-heading, .legend, .legend span, .readout { display: flex; align-items: center; }
.trend-heading { flex-wrap: wrap; justify-content: space-between; gap: 8px 20px; }
.trend-heading span, .chart, .readout { font-size: var(--small); color: var(--muted); font-weight: 400; }
.trend-heading h2 span { margin-left: 6px; }
.legend { gap: 16px; }
.legend span::before { content: ""; background: var(--daily); height: 10px; width: 10px; margin-right: 6px; }
.legend span + span::before { background: var(--review); border-radius: 50%; }
.chart { position: relative; height: 160px; margin: 28px 24px 40px 3.25em; }
.gridline { position: absolute; inset-inline: 0; border-bottom: 1px solid var(--line); }
.gridline span { position: absolute; right: calc(100% + 10px); transform: translateY(-50%); }
.plot { position: absolute; inset: 0; display: flex; touch-action: pan-y pinch-zoom; cursor: crosshair; }
.column { flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: flex-end; min-width: 0; }
.column.active { background: rgb(57 94 72 / 9%); outline: 1px solid var(--control); }
.bar { width: 66%; max-width: 36px; }
.daily-bar { background: var(--daily); }
.review-bar { background: var(--review); border-radius: 4px 4px 0 0; }
.tick-label { position: absolute; top: calc(100% + 8px); transform: translateX(-50%); white-space: nowrap; }
.readout { justify-content: center; gap: 12px; }
.readout p { display: flex; align-items: baseline; gap: 4px 18px; justify-content: center; flex-wrap: wrap; text-align: center; }
.readout strong { color: var(--ink); font-weight: 500; }
.forward .icon { transform: rotate(180deg); }
@media (max-width: 600px) {
  .chart { height: 132px; }
  .readout { justify-content: space-between; gap: 4px; }
  .readout p { display: grid; font-size: var(--small); }
  .tick-label:nth-of-type(even):not(:last-of-type) { display: none; }
}
</style>
