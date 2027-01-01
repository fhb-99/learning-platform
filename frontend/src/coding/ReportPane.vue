<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import {
  ArrowUpRight, Check, ChevronDown, ChevronUp, CircleAlert, CircleCheck, FileDiff, Play,
  History, LoaderCircle, Maximize2, Minimize2, RefreshCw, RotateCcw, Terminal, X,
} from '@lucide/vue'
import { displayTime, isPending, resultName, verdictName, type TaskPackage, type Result, type Summary } from './model'

const props = defineProps<{
  info: TaskPackage; summary: Summary; row?: Result; run?: Result; history: Result[]; previous: boolean
  writable: boolean; busy: boolean; lookupError: string; collapsed: boolean; expanded: boolean
}>()
const emit = defineEmits<{
  compare: [row: Result, previous?: Result]; restore: [row: Result]; retry: [row: Result]
  select: [row?: Result]; locate: [row: Result]; goal: [code: string]; back: []; refresh: []
  collapse: []; expand: []
}>()
type Screen = 'result' | 'history' | 'recap'
const screen = ref<Screen>(props.summary.status === 'completed' ? 'recap' : 'result')
const content = ref<HTMLElement>()
const label = (row: Result) => row.kind === 'run' ? `公开试跑 #${row.run_id}` : `正式提交 #${row.submission_id}`
const title = (code: string) => props.info.requirements.find(r => r.code === code)?.title.replaceAll('`', '') ?? code
const pending = computed(() => props.history.some(isPending) || (props.run && isPending(props.run)))
const latest = computed(() => props.history.at(-1))
const finished = computed(() => props.history.find(row => row.verdict === 'passed'))
const selectedPair = computed(() => {
  const items = props.history.filter(row => row.status === 'finished')
  const end = finished.value ?? items.at(-1)
  const start = end && items[items.indexOf(end) - 1]
  return {start, end}
})
const passed = computed(() => props.row?.checks.filter(c => c.outcome === 'passed').length ?? 0)
const outcome = { passed: '通过', failed: '未通过', not_run: '未执行' }
function destination(code: string) {
  if (code === 'B1') return '查看复现记录'
  if (code === 'B5') return '查看修复说明'
  return `查看 ${code} 验收要求`
}
const firstRun = {
  implementation: '起始工程可以编译。先试跑，看看录像端收到了哪些帧。',
  feature: '起始工程支持单路录像。先试跑，检查第二台相机接入后的结果。',
  bugfix: '先试跑故障版，比较两次读取通道 1 得到的帧号。',
}
const scope = {
  implementation: '限长写入、快照读取、清空复用与单帧容量',
  feature: '按路限长、指定清空、老接口兼容与录像端实收',
  bugfix: '跨通道复现、修复、回归和补测。B5 只检查材料完整性，说明内容待人工复核',
}
function show(tab: Screen) {
  screen.value = tab
  if (props.collapsed) emit('collapse')
  if (content.value) content.value.scrollTop = 0
}
function choose(row?: Result) {
  emit('select', row)
  show('result')
}
function before(code: string) {
  return selectedPair.value.start?.checks.find(c => c.code === code)?.outcome
}
watch(() => props.row?.snapshot_id, () => { if (content.value && screen.value === 'result') content.value.scrollTop = 0 })
defineExpose({ show })
</script>

<template>
  <section class="report-pane" aria-label="评测输出">
    <header class="report-head">
      <button data-action="result" :aria-pressed="screen === 'result'" @click="choose()">
        <Terminal />运行结果 <LoaderCircle v-if="pending" class="wb-spinning" />
      </button>
      <button data-action="history" :aria-pressed="screen === 'history'" @click="show('history'); emit('refresh')">
        提交历史<span>{{ history.length }}</span>
      </button>
      <button data-action="recap" :aria-pressed="screen === 'recap'" @click="show('recap')">复盘</button>
      <div class="report-tools">
        <button class="wb-icon" title="刷新记录" aria-label="刷新记录" @click="emit('refresh')"><RefreshCw /></button>
        <button class="wb-icon desktop-action" :aria-label="expanded ? '还原结果区' : '放大结果区'" :title="expanded ? '还原结果区' : '放大结果区'" @click="emit('expand')"><Minimize2 v-if="expanded" /><Maximize2 v-else /></button>
        <button class="wb-icon desktop-action" :aria-label="collapsed ? '展开结果区' : '收起结果区'" :title="collapsed ? '展开结果区' : '收起结果区'" @click="emit('collapse')"><ChevronUp v-if="collapsed" /><ChevronDown v-else /></button>
      </div>
    </header>
    <div ref="content" class="report-body">
      <div v-if="lookupError" class="wb-notice" role="alert">{{ lookupError }}<button @click="emit('refresh')">重新查询</button></div>
      <template v-if="screen === 'result'">
        <div v-if="!row" class="output-empty">
          <LoaderCircle v-if="busy" class="wb-spinning" aria-hidden="true" /><Play v-else aria-hidden="true" />
          <div><strong>{{ busy ? '正在同步代码和说明…' : '还没有运行结果' }}</strong>
            <p v-if="!busy && writable">{{ firstRun[info.mode] }}</p>
            <p v-if="!busy && writable" class="trial-hint"><kbd>Ctrl + Enter</kbd> 运行公开测试，不计入正式尝试。</p>
          </div>
        </div>
        <div v-else data-testid="report">
          <div class="wb-wrap headline" role="status" :class="isPending(row) ? 'pending' : row.verdict === 'passed' ? 'passed' : 'failed'">
            <LoaderCircle v-if="isPending(row)" class="wb-spinning" /><CircleCheck v-else-if="row.verdict === 'passed'" /><CircleAlert v-else />
            <strong>{{ resultName(row) }}</strong>
            <span v-if="row.checks.length">{{ passed }} / {{ row.checks.length }} 项通过</span>
            <span v-if="row.verdict === 'failed' && passed">部分完成</span>
            <span class="meta">{{ label(row) }} · 修订 {{ row.draft_revision }}</span>
            <b v-if="previous" class="old">基于先前版本</b>
          </div>
          <div class="wb-wrap meta facts">
            <span>{{ info.task }} · v{{ row.version }} · 快照 #{{ row.snapshot_id }} · 批次 {{ row.batch_no }}</span>
            <span>{{ displayTime(row.accepted_at) }} 受理</span>
            <span v-if="row.queue_seconds !== null">排队 {{ row.queue_seconds }} 秒</span>
            <span v-if="row.execution_seconds !== null">执行 {{ row.execution_seconds }} 秒</span>
          </div>
          <p class="explain">{{ row.diagnostic }}{{ row.kind === 'run' ? '。本次仅做公开试跑，不计入正式尝试。' : '' }}</p>
          <p v-if="row.kind === 'run' && info.mode === 'bugfix'" class="explain">试跑仅验证当前工程。正式提交会另查复现记录、说明和补测能否识别故障版。</p>
          <div v-if="row.location || row.compiler_message" class="compiler">
            <button v-if="row.location" class="wb-link" data-action="locate" @click="emit('locate', row)">
              {{ row.location.file }} 第 {{ row.location.line }} 行，第 {{ row.location.column }} 列 <ArrowUpRight />
            </button>
            <span>{{ row.compiler_message || '请检查此处及上一行的语法。' }}</span>
          </div>
          <div v-if="row.status === 'interrupted'" class="wb-notice">
            评测服务中断，已保留快照。
            <button v-if="row.submission_id && info.editor" :disabled="busy" @click="emit('retry', row)">重评原提交</button>
            <span v-else>可再次运行公开测试。</span>
          </div>
          <div class="checks">
            <button v-for="item in row.checks" :key="item.code" :class="item.outcome"
              :title="destination(item.code)" @click="emit('goal', item.code)">
              <span class="status"><Check v-if="item.outcome === 'passed'" /><X v-else-if="item.outcome === 'failed'" />{{ outcome[item.outcome] }}</span>
              <span class="check-name">
                <b>{{ item.code }}</b> {{ title(item.code) }}<ArrowUpRight aria-hidden="true" />
                <template v-if="item.code === 'B4' && row.kind === 'run'">（仅当前实现）</template>
              </span>
              <span v-if="item.diagnostic !== outcome[item.outcome]" class="meta">{{ item.diagnostic }}</span>
              <small>{{ item.ms == null ? '—' : item.ms + ' ms' }}</small>
            </button>
          </div>
          <details v-if="row.public_example" class="public" open>
            <summary>公开样例 · 输入与输出</summary>
            <p class="explain">这里只列出题面的一组输入。整项是否通过，请查看上方各条检查结果。</p>
            <div><section><h4>输入</h4><pre>{{ row.public_example.input.trim() }}</pre></section>
              <section><h4>预期输出</h4><pre>{{ row.public_example.expected.trim() }}</pre>
                <h4>实际输出</h4><pre>{{ row.public_example.actual.trim() }}</pre></section></div>
          </details>
          <p v-if="row.verdict === 'passed' && row.kind === 'submission'" class="explain">{{ scope[info.mode] }}。未验证实机、编解码或并发。</p>
          <div class="wb-wrap">
            <button v-if="row.submission_id" class="wb-link" @click="emit('compare', row)">查看提交差异</button>
            <button v-if="row.kind !== 'run' && run" class="wb-link" @click="choose(run)">最近试跑</button>
            <button v-if="latest && latest.submission_id !== row.submission_id" class="wb-link" @click="choose(latest)">最近提交</button>
            <button v-if="summary.status === 'completed'" class="wb-link" @click="show('recap')">查看本轮复盘 <ArrowUpRight /></button>
          </div>
        </div>
      </template>
      <template v-else-if="screen === 'history'">
        <div v-if="!history.length" class="output-empty"><History /><div><strong>还没有正式提交</strong><p>公开试跑和自动保存不会增加正式提交次数。</p></div></div>
        <article v-for="item in [...history].reverse()" :key="item.submission_id!" class="record" :data-submission="item.submission_id">
          <button class="record-title" @click="choose(item)"><strong>第 {{ item.sequence_no }} 次 · #{{ item.submission_id }}</strong>
            <span :class="item.verdict === 'passed' ? 'passed' : item.status === 'finished' ? 'failed' : ''">{{ resultName(item) }}</span>
            <small>修订 {{ item.draft_revision }} · {{ displayTime(item.accepted_at) }}</small></button>
          <div class="wb-wrap">
            <button class="wb-link" @click="choose(item)">报告</button>
            <button class="wb-link" data-action="snapshot" @click="emit('compare', item)"><FileDiff />差异</button>
            <button v-if="writable" class="wb-link" data-action="restore" :disabled="busy" @click="emit('restore', item)"><RotateCcw />恢复</button>
          </div>
        </article>
      </template>
      <div v-else class="recap" data-testid="recap">
        <div class="wb-wrap headline">
          <strong>{{ summary.task }} · 第 {{ summary.round_no }} 轮</strong>
          <span class="wb-tag">{{ summary.status === 'completed' ? '已完成' : summary.status === 'stopped' ? '已停止' : '进行中' }}</span>
          <span v-if="summary.completed_at" class="meta">{{ displayTime(summary.completed_at) }} 完成</span>
        </div>
        <p>首次验收　<strong>{{ summary.first_verdict ? verdictName[summary.first_verdict] : summary.first_status === 'pending' ? '待结算' : '尚未提交' }}</strong>
          <span class="split"></span>有效尝试　<strong>{{ summary.effective_attempts }} 次</strong></p>
        <p>知识点　{{ info.topics.join(' · ') }}</p>
        <template v-if="selectedPair.end">
          <p v-if="selectedPair.start">第 {{ selectedPair.start.sequence_no }} 次至第 {{ selectedPair.end.sequence_no }} 次提交</p>
          <div v-for="check in selectedPair.end.checks" :key="check.code" class="review-row">
            <button @click="emit('goal', check.code)">{{ check.code }}　{{ title(check.code) }}</button>
            <span v-if="before(check.code)">{{ outcome[before(check.code)!] }} → </span>
            <b :class="check.outcome">{{ outcome[check.outcome] }}</b>
            <p v-if="check.outcome === 'failed'" class="explain">{{ check.diagnostic }}</p>
          </div>
          <button class="wb-link" @click="emit('compare', selectedPair.end, selectedPair.start)"><FileDiff />
            {{ selectedPair.start ? '对比前后两次提交' : '对比起始工程' }}</button>
          <button class="wb-link" @click="choose(selectedPair.end)">查看报告与耗时</button>
        </template>
        <p class="explain">本题检查范围为{{ scope[info.mode] }}。仅使用离线合成帧，未覆盖真实相机、编解码或并发。</p>
        <button class="wb-btn" @click="emit('back')">返回项目</button>
      </div>
    </div>
  </section>
</template>

<style scoped>
.report-pane { height: 100%; display: flex; flex-direction: column; font-size: 13px; }
.report-head { display: flex; gap: 20px; align-items: center; min-height: 44px; padding: 0 12px 0 16px; border-bottom: 1px solid var(--wb-line); background: var(--wb-surface); }
.report-head > button { height: 100%; display: flex; align-items: center; gap: 7px; color: var(--wb-dim); font-size: 14px; border-bottom: 2px solid transparent; padding: 2px 2px 0; white-space: nowrap; }
.report-head > button:hover { color: var(--wb-green); }
.report-head > button[aria-pressed="true"] { font-weight: 600; color: var(--wb-green); border-color: var(--wb-green); }
.report-head > button span { color: var(--wb-dim); background: #e9efed; padding: 0 5px; font: 12px/18px var(--wb-mono); border-radius: 6px; }
.report-tools { display: flex; margin-left: auto; }
.report-tools svg { width: 15px; }
.report-body { flex: 1; padding: 13px 18px 18px; overflow: auto; overflow-wrap: anywhere; overscroll-behavior: contain; }
.output-empty { min-height: 88px; display: flex; gap: 14px; justify-content: center; align-items: center; color: var(--wb-dim); height: 100%; }
.output-empty svg { height: 22px; width: 22px; color: var(--wb-green); }
.output-empty strong { color: var(--wb-ink); font-size: 15px; }
.output-empty p { margin: 4px 0; }
.trial-hint kbd { margin-right: 4px; color: var(--wb-green); }
.headline { gap: 5px 11px; }
.headline strong { font-size: 15px; }
.pending { color: #315da2; }
.passed { color: #136649; }
.failed { color: #aa3e2c; }
.old { font-size: 12px; color: #8f5517; background: #fff4d9; padding: 2px 7px; border-radius: 4px; }
.meta, .explain { color: var(--wb-dim); }
.facts { margin: 5px 0; font-size: 12px; gap: 0 14px; }
.explain { margin: 6px 0; line-height: 1.65; }
.compiler { display: flex; flex-wrap: wrap; gap: 5px; align-items: center; padding: 4px 8px; border-radius: 7px; background: #fff3ef; color: #8e3225; }
.compiler button { color: inherit; text-decoration: underline; white-space: normal; text-align: left; }
.checks { margin: 9px 0 4px; }
.checks button { width: 100%; display: grid; grid-template-columns: 74px minmax(120px, .9fr) 1.6fr 66px; gap: 7px; text-align: left; padding: 9px 6px; border-top: 1px solid #edf0ef; font-size: 13px; }
.checks button:hover, .record-title:hover, .review-row button:hover { background: #f1f8f4; }
.checks .status { display: flex; gap: 4px; align-items: center; }
.check-name { color: var(--wb-green); }
.check-name b { font: 600 13px var(--wb-mono); margin-right: 6px; }
.check-name svg { display: inline-block; vertical-align: -2px; margin-left: 4px; }
.checks button:is(:hover,:focus-visible) .check-name { text-decoration: underline; text-underline-offset: 3px; }
.checks svg { width: 14px; height: 14px; }
.checks small { grid-column: -2; grid-row: 1; color: var(--wb-dim); font: 12px var(--wb-mono); align-self: center; text-align: right; }
.public { padding: 8px 0; }
.public summary { cursor: pointer; font-weight: 600; }
.public > div { display: grid; gap: 10px; grid-template-columns: minmax(0,1fr) minmax(0,2fr); }
.public h4 { margin: 5px 0; font-weight: 500; }
.public pre { font: 12px/1.6 var(--wb-mono); border-radius: 5px; padding: 9px; background: #f5f8f7; margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; }
.record { display: flex; align-items: center; flex-wrap: wrap; justify-content: space-between; gap: 8px; padding: 8px 0; border-bottom: 1px solid var(--wb-line); }
.record-title { display: flex; flex-wrap: wrap; gap: 6px 14px; align-items: center; text-align: left; border-radius: 6px; min-height: 36px; }
.record-title small { color: var(--wb-dim); font-size: 12px; }
.recap > p { margin: 9px 0; }
.split { margin-left: 22px; }
.review-row { border-top: 1px solid var(--wb-line); padding: 8px 0; }
.review-row button { margin-right: 14px; text-align: left; }
@media(max-width: 1050px) {
  .checks button { grid-template-columns: 65px 1fr 56px; }
  .checks .meta { grid-row: 2; grid-column: 1/-1; }
}
@media(max-width: 840px) {
  .trial-hint kbd { display: none; }
  .checks button { min-height: 44px; }
  .report-head { gap: 13px; padding: 0 7px 0 13px; min-height: 46px; }
  .report-head > button { gap: 4px; }
  .report-head .desktop-action { display: none; }
  .report-body { padding: 14px; }
  .output-empty { align-items: flex-start; padding: 22px 12px; height: auto; }
  .public > div { grid-template-columns: 1fr; }
  .record-title { min-height: 44px; }
  .review-row button { min-height: 40px; }
}
@media(max-width: 375px) {
  .report-head { gap: 8px; padding-inline: 8px; }
  .report-head > button:first-child > svg { display: none; }
}
</style>
