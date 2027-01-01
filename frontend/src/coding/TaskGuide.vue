<script setup lang="ts">
import { computed, ref } from 'vue'
import {
  ArrowDown, ArrowUp, ArrowUpRight, CircleCheck, CircleX, ClipboardCheck, Clock3, FileCode2,
  ListChecks, SquareTerminal,
} from '@lucide/vue'
import { modeLabel, type Result, type TaskPackage } from './model'
import TaskExample from './TaskExample.vue'

const props = defineProps<{ info: TaskPackage; last?: Result; previous?: boolean; preview?: boolean; writable?: boolean }>()
const emit = defineEmits<{ open: [path: string]; evidence: [] }>()
const content = ref<HTMLElement>()
const acceptance = ref<HTMLElement>()
const title = computed(() => props.info.statement.match(/^#\s+\S+\s+(.+)$/m)?.[1] || props.info.title)
function plain(value: string) { return value.replace(/\[([^\]]+)\]\([^)]+\)/g, '$1').replaceAll('`', '') }

// 只为已核准的三份 v1 题面提供导读。样例和逐项验收直接使用所领版本。
const briefs: Record<string, { description: string; steps: [string, string][] }> = {
  'HT-C001': {
    description: '补全 FrameCache，让录像端能读到最近 N 帧。',
    steps: [
      ['push', '按到达顺序写入，超出容量就移除最早一帧。'],
      ['getFrames', '返回完整快照，不改变缓存内容。'],
      ['clear', '清空所有帧，保留原容量。'],
    ],
  },
  'HT-F001': {
    description: '让同一个 FrameCache 接收多台相机的帧，每个通道独立保留最近 N 帧。',
    steps: [
      ['写入', '按 location 分路，超限时只移除本路最早的帧。'],
      ['查询与清空', '只操作指定通道。未知通道返回空，清空时不报错。'],
      ['旧接口', '无参查询和清空仍只作用于通道 1。'],
    ],
  },
  'HT-B001': {
    description: '第二台相机写入时，通道 1 没有新帧却丢了旧帧。请找出原因并修复。',
    steps: [
      ['复现', '重放 replay.txt，记录首次偏差。'],
      ['修复', '每路独立保留最近 N 帧，兼容旧接口。'],
      ['补测', '让测试能在故障版触发断言失败。'],
      ['说明', '写明根因、改动与验证依据。'],
    ],
  },
}
const brief = computed(() => props.info.version === 1 ? briefs[props.info.task] : undefined)
const goals = computed(() => props.info.requirements.map(goal => ({
  ...goal, check: props.last?.checks.find(item => item.code === goal.code),
})))
function checkLabel(check: Result['checks'][number]) {
  if (check.outcome === 'failed') return '未通过'
  if (check.outcome === 'not_run') return '未执行'
  if (check.code === 'B4' && props.last?.kind === 'run') return '当前实现通过'
  return check.code === 'B5' ? '材料齐全' : '通过'
}
function jump(item?: HTMLElement, block: ScrollLogicalPosition = 'start') {
  item?.focus({ preventScroll: true })
  item?.scrollIntoView({ block })
}
function locate(code: string) {
  jump(content.value?.querySelector<HTMLElement>(`[data-goal="${code}"]`) ?? undefined, 'center')
}
defineExpose({ locate })
</script>

<template>
  <div ref="content" class="guide" :class="{ preview }" tabindex="-1">
    <header>
      <h1 v-if="!preview">{{ title }}</h1>
      <div class="wb-wrap tags">
        <span>{{ modeLabel[info.mode] }}</span><span>L{{ info.difficulty }}</span>
        <span><Clock3 aria-hidden="true" />约 {{ info.minutes }} 分钟</span>
        <button class="jump" @click="jump(acceptance)">查看验收 <ArrowDown aria-hidden="true" /></button>
      </div>
    </header>

    <section class="brief">
      <p class="description">{{ brief?.description ?? plain(info.statement.split(/\n\s*\n/)[2] || info.title) }}</p>
      <div v-if="brief" class="requirements">
        <div class="wb-wrap">
          <h2><ListChecks aria-hidden="true" />任务要求</h2>
          <button v-if="info.mode === 'bugfix' && !preview" class="jump" @click="emit('evidence')">
            {{ writable ? '填写' : '查看' }}复现与说明 <ArrowUpRight aria-hidden="true" />
          </button>
        </div>
        <dl :class="{ methods: info.mode === 'implementation' }">
          <template v-for="[action, detail] in brief.steps" :key="action">
            <dt>{{ action }}</dt><dd>{{ detail }}</dd>
          </template>
        </dl>
      </div>
    </section>

    <section class="sample">
      <h2><SquareTerminal aria-hidden="true" />公开样例</h2>
      <TaskExample :example="info.example" />
    </section>

    <section class="scope">
      <h2><FileCode2 aria-hidden="true" />{{ preview || writable ? '允许修改' : '本轮文件（只读）' }}</h2>
      <template v-for="path in info.editable_paths" :key="path">
        <div v-if="preview" class="wb-mono">{{ path }}</div>
        <button v-else class="path" @click="emit('open', path)">
          {{ path }} <small v-if="path.startsWith('tests/')">补测</small><ArrowUpRight aria-hidden="true" />
        </button>
      </template>
      <p class="wb-note">保留公开接口、帧字段、业务入口和录像端。其余文件只读。</p>
      <details v-if="info.mode === 'bugfix'" open>
        <summary>补测规则</summary>
        <p>在 learnerTests() 中用 begin 创建缓存、push 写入帧、expectIds 校验顺序。下面只演示单帧断言。</p>
        <pre>begin(1);
push({7, 21, 5000, true});
expectIds(7, {21});</pre>
        <p class="wb-note">仅测试区限制为这三种调用，可写注释，使用十进制字面量。容量 1 至 128，最多 64 条操作，每次断言最多 128 帧。保留头文件引用和函数签名。</p>
      </details>
      <details>
        <summary>接口与运行环境</summary>
        <template v-if="!preview">
          <button class="path" @click="emit('open', 'include/FrameCache.h')">include/FrameCache.h<ArrowUpRight aria-hidden="true" /></button>
          <button class="path" @click="emit('open', 'README.md')">本地工程说明<ArrowUpRight aria-hidden="true" /></button>
        </template>
        <p>在线使用 Linux、GCC 13.3 和 C++17。每个文件最多 16 KiB，合计 32 KiB。单次编译上限 20 秒、512 MiB，运行上限 5 秒、128 MiB。</p>
        <p>只处理单线程合成帧元数据，不涉及实际相机、编解码和并发访问。</p>
      </details>
      <details>
        <summary>任务信息与前置条件</summary>
        <p>{{ info.module }} · {{ info.study_days.join(' / ') }} · v{{ info.version }}<template v-if="info.round_no"> · 第 {{ info.round_no }} 轮</template></p>
        <p>{{ info.reason }}</p>
        <p>前置任务　{{ info.prerequisites.join('、') || '无' }}</p>
      </details>
    </section>

    <section ref="acceptance" class="acceptance" tabindex="-1">
      <div class="wb-wrap">
        <h2><ClipboardCheck aria-hidden="true" />验收要求</h2>
        <button class="jump" @click="jump(content)">返回题面 <ArrowUp aria-hidden="true" /></button>
      </div>
      <p v-if="last" class="wb-note">{{ previous ? '先前版本' : '当前版本' }} · {{ last.kind === 'run' ? '公开试跑' : '正式提交' }} #{{ last.run_id ?? last.submission_id }}</p>
      <ol>
        <li v-for="goal in goals" :key="goal.code" :data-goal="goal.code" tabindex="-1">
          <b :class="goal.check?.outcome">{{ goal.code }}</b>
          <div>
            <div class="wb-wrap">
              <strong>{{ plain(goal.title) }}</strong>
              <span v-if="goal.check" :class="goal.check.outcome" class="outcome">
                <CircleCheck v-if="goal.check.outcome === 'passed'" aria-hidden="true" />
                <CircleX v-if="goal.check.outcome === 'failed'" aria-hidden="true" />
                {{ checkLabel(goal.check) }}
              </span>
              <span v-else-if="last?.kind === 'run' && ['B1', 'B5'].includes(goal.code)" class="outcome">仅正式验收</span>
            </div>
            <p>{{ goal.code === 'B4' ? '同一份测试在故障版触发断言失败，在参考版和当前修复版均通过。' : plain(goal.description) }}</p>
            <p v-if="goal.code === 'B4' && last?.kind === 'run'">当前仅试跑修复版，能否发现原故障须在正式验收时判断。</p>
          </div>
        </li>
      </ol>
    </section>
  </div>
</template>

<style scoped>
.guide { container-type: inline-size; padding: 20px 24px 32px; overflow-wrap: anywhere; font-size: 14px; line-height: 1.7; }
.guide.preview { padding: 0; }
.guide:focus { outline: none; }
.tags { font-size: 13px; color: var(--wb-dim); gap: 4px 12px; }
.tags span, button.jump { display: inline-flex; align-items: center; gap: 4px; }
.tags span:first-child { color: var(--wb-green); font-weight: 600; }
.tags svg, button.jump svg { height: 15px; width: 15px; }
button.jump { margin-left: auto; font-size: 13px; min-height: 32px; font-weight: 500; color: var(--wb-green); border-radius: 4px; }
button:is(.jump, .path):hover { text-decoration: underline; text-underline-offset: 3px; }
h1 { font-size: 24px; margin: 0; font-weight: 650; letter-spacing: 0; line-height: 1.4; text-wrap: balance; }
h2 { display: flex; align-items: center; gap: 8px; font-size: 16px; margin: 0; font-weight: 650; }
h2 svg { color: var(--wb-green); }
p { margin: 6px 0; color: var(--wb-body); }
p.description { margin: 8px 0 12px; font-size: 16px; color: var(--wb-ink); line-height: 1.65; text-wrap: balance; }
.requirements { background: var(--wb-soft); border-radius: 10px; padding: 14px 16px 16px; }
.requirements h2 { color: var(--wb-green); }
dl { display: grid; grid-template-columns: max-content minmax(0, 1fr); gap: 8px 16px; margin: 8px 0 0; }
dt { color: var(--wb-green); font-weight: 600; }
.methods dt { font-family: var(--wb-mono); }
dd { margin: 0; text-wrap: pretty; }
.requirements button.jump { margin-block: -6px; }
.sample, .scope, .acceptance { margin-top: 20px; }
.sample h2, .scope h2 { margin-bottom: 8px; }
button.path { display: flex; align-items: center; gap: 8px; color: var(--wb-green); font: 14px/1.5 var(--wb-mono); padding: 6px 0; text-align: left; max-width: 100%; }
button.path svg { width: 15px; }
button.path small { font: 12px sans-serif; }
details { border-bottom: 1px solid var(--wb-line); }
summary { cursor: pointer; font-weight: 550; line-height: 44px; }
summary:hover { color: var(--wb-green); }
pre { background: var(--wb-surface); padding: 12px; border-radius: 8px; white-space: pre-wrap; margin: 8px 0; font: 13px/1.6 var(--wb-mono); }
.acceptance { scroll-margin-top: 16px; }
.acceptance:focus-visible, .guide:focus-visible header { outline: 2px solid var(--wb-green); outline-offset: 3px; border-radius: 4px; }
ol { padding: 0; margin: 0; }
li { display: flex; gap: 12px; list-style: none; padding: 12px 0; }
li + li { border-top: 1px solid var(--wb-line); }
li b { border-radius: 5px; background: #eef2f4; color: #445e70; flex: none; align-self: flex-start; font: 600 13px/24px var(--wb-mono); text-align: center; min-width: 32px; }
li:focus { background: var(--wb-surface); outline: 2px solid var(--wb-green); outline-offset: 4px; border-radius: 4px; }
li p { margin: 4px 0 0; text-wrap: pretty; }
.outcome { display: inline-flex; align-items: center; gap: 4px; white-space: nowrap; padding: 1px 6px; border-radius: 4px; font-size: 12px; color: var(--wb-dim); }
.outcome svg { height: 14px; width: 14px; }
li .passed { color: #106447; background: #e8f7ee; }
li .failed { color: #a33d2a; background: #fff0ea; }
@media(max-width: 1110px) { .guide { padding: 16px 16px 28px; } }
@media(max-width: 840px) { button.path, button.jump { min-height: 44px; } }
@container (max-width: 380px) {
  h1 { font-size: 21px; }
  .requirements { padding: 12px; }
  dl { gap: 8px 12px; }
  .tags { column-gap: 8px; }
}
</style>
