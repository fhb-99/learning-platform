<script setup lang="ts">
import { computed, reactive, ref, shallowRef } from 'vue'
import {
  ArrowRight, Bug, Check, ChevronRight, Clock3, CodeXml, History, Layers,
  LockKeyhole, RotateCcw, SlidersHorizontal, Workflow,
} from '@lucide/vue'
import { errorMessage } from '../session'
import { coding, modeLabel, type Directory, type Task, type TaskPackage } from './model'
import Modal from './Modal.vue'
import CameraDiagram from './CameraDiagram.vue'
import TaskGuide from './TaskGuide.vue'

const props = defineProps<{ data: Directory; busy: boolean }>()
const emit = defineEmits<{ start: [task?: string, repeat?: boolean]; open: [id: number] }>()
const icons = { implementation: Layers, feature: Workflow, bugfix: Bug }
const status = { locked: '待解锁', available: '未开始', active: '进行中', completed: '已完成' }
const fresh = () => ({ mode: '', difficulty: 0, minutes: 0, module: '' })
const filters = reactive(fresh())
const expanded = ref(false)
const selected = shallowRef<Task>()
const preview = shallowRef<TaskPackage>()
const failure = ref('')
const repeat = ref(false)
const moduleOptions = computed(() => [...new Set(props.data.tasks.map(item => item.module))])
const completed = computed(() => props.data.tasks.filter(t => t.rounds.some(r => r.status === 'completed')).length)
const recommended = computed(() => props.data.tasks.find(t => t.task === props.data.next_task))
const list = computed(() => props.data.tasks.filter(t =>
  (!filters.mode || filters.mode === t.mode) && (!filters.difficulty || filters.difficulty === t.difficulty)
  && (!filters.minutes || t.minutes <= filters.minutes) && (!filters.module || t.module === filters.module)))

async function show(task: Task, again = false) {
  selected.value = task
  repeat.value = again
  preview.value = undefined
  failure.value = ''
  if (again) return
  try {
    const result = await coding<TaskPackage>('/tasks/' + task.task)
    if (selected.value === task) preview.value = result
  } catch (cause) { if (selected.value === task) failure.value = errorMessage(cause) }
}
function enter(task: Task, again = false) {
  selected.value = undefined
  if (task.assignment_id && !again) emit('open', task.assignment_id)
  else emit('start', task.task, again)
}
</script>

<template>
  <div class="directory" :aria-busy="busy">
    <div v-if="!data.project" class="wb-placeholder">{{ data.empty_reason || '当前暂无已发布的实战项目。' }}</div>
    <template v-else>
      <header class="banner">
        <div>
          <div class="label"><CodeXml /> HONTAI <span> / </span> C++17</div>
          <h2>{{ data.project.name }}</h2>
          <p>从单路缓存到多相机录像，逐步完成实现、扩展和排错。</p>
          <div class="wb-wrap progress">
            <span>已完成 {{ completed }} / {{ data.tasks.length }} 项</span>
            <div class="track" aria-hidden="true"><i v-for="n in data.tasks.length" :key="n" :class="{ done: n <= completed }"></i></div>
          </div>
          <button v-if="recommended && data.editor" class="wb-primary" :disabled="busy" @click="emit('start')">
            {{ recommended.status === 'active' ? '继续上次练习' : '领取下一项' }} <ArrowRight />
          </button>
          <span v-else-if="data.empty_reason" class="wb-tag">{{ data.empty_reason }}</span>
        </div>
        <CameraDiagram class="diagram" />
      </header>
      <div v-if="!data.editor" class="wb-notice">
        当前账号可阅读公开题面和已有记录。在线编辑和评测仅向本机指定练习账号开放。
      </div>
      <section class="task-list" aria-label="项目任务">
        <div class="list-top">
          <h2>实战任务 <small>{{ list.length }}</small></h2>
          <button class="wb-btn" :aria-expanded="expanded" @click="expanded = !expanded"><SlidersHorizontal />{{ list.length === data.tasks.length ? '筛选' : '已筛选' }}</button>
        </div>
        <div v-if="expanded" class="filters wb-wrap">
          <select v-model="filters.module" aria-label="模块"><option value="">全部模块</option><option v-for="name in moduleOptions" :key="name">{{ name }}</option></select>
          <select v-model="filters.mode" aria-label="模式"><option value="">全部模式</option><option v-for="(label, key) in modeLabel" :key="key" :value="key">{{ label }}</option></select>
          <select v-model="filters.difficulty" aria-label="难度"><option :value="0">全部难度</option><option v-for="n in 3" :key="n" :value="n">L{{ n }}</option></select>
          <select v-model="filters.minutes" aria-label="预计时长"><option :value="0">不限时长</option><option v-for="n in [30, 60, 90]" :key="n" :value="n">{{ n }} 分钟内</option></select>
          <button class="wb-link" @click="Object.assign(filters, fresh())">清空筛选</button>
        </div>
        <div v-if="!list.length" class="wb-placeholder">没有匹配的任务。<button class="wb-link" @click="Object.assign(filters, fresh())">清空筛选</button></div>
        <article v-for="task in list" :key="task.task" :data-task="task.task">
          <div class="icon" :class="task.mode"><component :is="icons[task.mode]" /></div>
          <div class="main">
            <div class="card-meta">
              <span class="wb-mono">{{ task.task }}</span><span>{{ modeLabel[task.mode] }}</span>
              <span>L{{ task.difficulty }}</span><span><Clock3 />约 {{ task.minutes }} 分钟</span>
            </div>
            <h3><button @click="show(task)">{{ task.title }} <ChevronRight /></button>
              <span v-if="task.status !== 'available'" class="wb-tag">
                <Check v-if="task.status === 'completed'" /><LockKeyhole v-if="task.status === 'locked'" />{{ status[task.status] }}
              </span>
            </h3>
            <div class="wb-note">{{ task.topics.join(' · ') }} <span class="days">{{ task.study_days.join(' / ') }}</span></div>
            <div v-if="task.status === 'locked'" class="wb-note">{{ task.reason }} {{ task.prerequisites.join('、') }}</div>
            <div v-if="task.status === 'completed' && !task.can_repeat" class="wb-note">本版本已停发，可查看原有记录。</div>
          </div>
          <div class="card-actions wb-wrap">
            <button v-if="task.can_repeat && data.editor" class="wb-link" @click="show(task, true)"><RotateCcw />重新练习</button>
            <button v-if="task.rounds.length > 1" class="wb-link" @click="show(task)"><History />全部轮次</button>
            <button v-if="task.status !== 'locked' && (data.editor || task.assignment_id)" data-action="open" class="wb-btn" :disabled="busy" @click="enter(task)">
              {{ task.status === 'completed' ? '查看复盘' : task.assignment_id ? '继续练习' : '开始练习' }} <ArrowRight />
            </button>
            <button v-else class="wb-btn" @click="show(task)">查看详情</button>
          </div>
        </article>
      </section>
    </template>
    <Modal v-if="selected" :title="repeat ? '重新练习' : selected.title" @close="selected = undefined">
      <p class="wb-note">{{ selected.task }} · v{{ selected.version }} · {{ selected.module }} · {{ selected.study_days.join('、') }}</p>
      <p v-if="repeat">将从起始工程创建新一轮「{{ selected.title }}」。已完成的草稿、提交和报告都会保留。</p>
      <template v-else>
        <p v-if="selected.status === 'locked'" class="wb-notice">{{ selected.reason }} {{ selected.prerequisites.join('、') }}</p>
        <template v-if="selected.rounds.length">
          <p>我的练习记录</p>
          <button v-for="r in selected.rounds" :key="r.assignment_id" class="wb-btn record" @click="emit('open', r.assignment_id); selected = undefined">
            第 {{ r.round_no }} 轮 · v{{ r.version }} · {{ r.status === 'active' ? '进行中' : r.status === 'completed' ? '已完成' : '已停止' }} <ChevronRight />
          </button>
        </template>
        <div v-if="failure" role="alert">{{ failure }}</div>
        <TaskGuide v-else-if="preview" :info="preview" preview />
        <p v-else role="status">正在读取公开题面…</p>
      </template>
      <template #actions>
        <button class="wb-btn" @click="selected = undefined">关闭</button>
        <button v-if="selected.status !== 'locked' && data.editor" class="wb-primary" data-action="confirm" :disabled="busy" @click="enter(selected, repeat)">{{ repeat ? '开始新一轮' : selected.assignment_id ? '打开工作台' : '开始练习' }}</button>
      </template>
    </Modal>
  </div>
</template>

<style scoped>
.directory { max-width: 1160px; padding: 19px 0 35px; }
.banner { display: flex; gap: 12px; align-items: center; justify-content: space-between; background: linear-gradient(115deg,#eff7ef,#dfefe5); padding: 25px 32px; border-radius: 20px; border: 1px solid #d9e9dc; }
.label { color: var(--wb-green); font: 600 12px/1.5 var(--wb-mono); letter-spacing: .12em; display: flex; gap: 9px; align-items: center; }
.label span { opacity: .5; }
.banner h2 { font-size: 26px; font-weight: 600; margin: 6px 0 0; }
.banner p { color: #4b665a; margin: 5px 0 11px; line-height: 1.75; }
.progress { font-size: 13px; color: #3b5b50; margin-bottom: 18px; }
.track { display: flex; gap: 3px; width: 86px; }
.track i { height: 5px; flex: 1; background: #c4dbd0; border-radius: 4px; }
.track i.done { background: #23765c; }
.banner .wb-primary { padding: 0 18px; min-height: 40px; gap: 14px; font-size: 14px; }
.diagram { width: 39%; max-width: 410px; flex: none; }
.wb-notice { margin-top: 16px; border-radius: 10px; }
.task-list { background: white; border-radius: 18px; border: 1px solid var(--wb-line); margin-top: 22px; }
.list-top { display: flex; align-items: center; justify-content: space-between; padding: 15px 24px; }
.list-top h2 { margin: 0; font-size: 17px; font-weight: 600; }
.list-top small { margin-left: 5px; font: 13px var(--wb-mono); color: var(--wb-dim); }
.filters { padding: 0 24px 16px; }
.filters select { font-family: inherit; font-size: 13px; border: 1px solid var(--wb-line); border-radius: 8px; padding: 8px; color: inherit; background: white; min-height: 36px; }
article { border-top: 1px solid var(--wb-line); display: flex; align-items: center; padding: 19px 24px; gap: 17px; }
.icon { display: grid; place-items: center; flex: none; height: 46px; width: 46px; border-radius: 13px; background: #e5f3eb; color: #207654; }
.icon svg { width: 23px; height: 23px; }
.feature { background: #e8effc; color: #3764a0; }
.bugfix { background: #fff2e1; color: #985824; }
.main { flex: 1; min-width: 0; }
.card-meta { display: flex; align-items: center; flex-wrap: wrap; gap: 3px 14px; font-size: 12px; color: var(--wb-dim); }
.card-meta span, .main h3, .main h3 button { display: flex; align-items: center; gap: 5px; }
.card-meta svg, .wb-tag svg { width: 14px; height: 14px; }
.main h3 { flex-wrap: wrap; font-size: 17px; font-weight: 600; margin: 6px 0 4px; }
.main h3 button:hover { color: var(--wb-green); }
.main h3 button svg { color: #869993; }
.days { margin-left: 10px; font: 12px var(--wb-mono); }
.card-actions { justify-content: flex-end; }
.record { margin: 0 6px 8px 0; }
@media(max-width: 1020px) {
  .banner { padding: 22px; }
  .icon { height: 36px; width: 36px; }
  article { gap: 13px; padding: 18px; }
  .card-actions { flex-direction: column-reverse; }
}
@media(max-width: 750px) {
  .banner { position: relative; padding: 20px; }
  .diagram { position: absolute; bottom: 7px; right: 10px; width: 37%; max-width: 200px; }
  .banner h2 { font-size: 22px; }
  .banner p { font-size: 13px; margin-bottom: 17px; }
  .banner .progress { flex-direction: column; align-items: flex-start; }
  .track { width: 118px; }
  .list-top { padding: 12px 15px; }
  article { display: grid; grid-template-columns: auto 1fr; gap: 8px 12px; align-items: start; padding: 16px; }
  .card-actions { grid-column: 1/-1; justify-content: flex-end; flex-direction: row; }
  .main h3 { font-size: 16px; }
  .main h3 button { min-height: 44px; text-align: left; }
  .card-meta { gap: 4px 9px; }
  .filters { padding: 0 15px 15px; }
  .filters select { font-size: 16px; min-height: 44px; }
}
</style>
