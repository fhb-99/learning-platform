<script setup lang="ts">
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import {
  ArrowLeft, BookOpen, Check, ChevronsRight, CloudCheck, CloudOff, CodeXml,
  FileCode2, FileDiff as DiffIcon, Files, FlaskConical, History, Keyboard, LoaderCircle, LockKeyhole,
  LogOut, PanelLeftClose, PanelLeftOpen, Play, Redo2, RotateCcw, Save, Search, Send, Terminal, Undo2,
} from '@lucide/vue'
import { account, ApiError, errorMessage } from '../session'
import { coding, fileName, sameMaterial, type Draft, type Material, type Result, type Snapshot, type Summary, type TaskPackage } from './model'
import { useDraft, type Restore } from './useDraft'
import { useReports } from './useReports'
import TaskGuide from './TaskGuide.vue'
import FileTree from './FileTree.vue'
import BugEvidence from './BugEvidence.vue'
import ReportPane from './ReportPane.vue'
import Modal from './Modal.vue'
import FileDiff from './FileDiff.vue'
import './studio.css'

const SourceEditor = defineAsyncComponent(() => import('./SourceEditor.vue'))

const props = defineProps<{
  info: TaskPackage; initial: Summary; draft: Draft; suggestedFile: string
  loggingOut: boolean; logoutError: string
}>()
const emit = defineEmits<{ back: []; logout: []; file: [name: string] }>()
const { info } = props
const status = ref(props.initial.status)
const writable = computed(() => info.editor && status.value === 'active')
const {
  files, form, saved, conflict, failure, saving, restoring, offline, generation, state, dirty, mustStay,
  save, restore, resolve, snapshot, checkRemote,
} = useDraft(props.draft, writable)
const {
  summary, history, current, choice, run, error, lookupError, busy, pendingRequest, evaluate, retry, refresh,
} = useReports(props.initial, save, checkRemote)
watch(summary, item => { status.value = item.status })
const previous = computed(() => dirty.value || current.value?.draft_revision !== saved.value.revision)
const loading = ref(false)
const ready = computed(() => writable.value && !busy.value && !restoring.value && !conflict.value && !loading.value
  && !pendingRequest.value && !offline.value && !props.loggingOut)
const starter = { files: Object.fromEntries(info.editable_paths.map(name => [name, info.files[name]])), evidence: null }
const assignment = `/assignments/${props.initial.assignment_id}`
const path = ref(Object.hasOwn(info.files, props.suggestedFile) ? props.suggestedFile : 'src/FrameCache.cpp')
const tabPaths = computed(() => info.editable_paths.includes(path.value) ? info.editable_paths : [...info.editable_paths, path.value])
const readonly = computed(() => !writable.value || !info.editable_paths.includes(path.value) || restoring.value || props.loggingOut)
const text = computed(() => files.value[path.value] ?? info.files[path.value])
const bytes = computed(() => new TextEncoder().encode(text.value).length)
const position = ref({line: 1, column: 1, undo: false, redo: false})
const editor = ref<InstanceType<typeof SourceEditor>>()
const guide = ref<InstanceType<typeof TaskGuide>>()
const evidence = ref<InstanceType<typeof BugEvidence>>()
const reports = ref<InstanceType<typeof ReportPane>>()
const panels = [
  {id: 'task', name: '需求', icon: BookOpen}, {id: 'files', name: '文件', icon: Files},
  {id: 'editor', name: '编辑', icon: CodeXml}, {id: 'results', name: '结果', icon: Terminal},
] as const
type Panel = typeof panels[number]['id']
type Left = 'task' | 'files' | 'evidence'
const mobile = ref<Panel>(status.value === 'completed' ? 'results' : props.suggestedFile ? 'editor' : 'task')
const left = ref<Left>('task')
const hideLeft = ref(false)
const collapsed = ref(false)
const expanded = ref(status.value === 'completed')
const issue = ref('')
const activeTab = ref<HTMLElement>()
const copied = ref(false)
let alive = true

function switchLeft(id: Left) {
  hideLeft.value = false
  left.value = id
  mobile.value = id === 'files' ? 'files' : 'task'
}
function choosePanel(id: Panel) {
  if (id === 'task' || id === 'files') switchLeft(id)
  else {
    mobile.value = id
    if (id === 'editor') void editor.value?.focus()
  }
}
function openFile(name: string, line?: number, column?: number) {
  if (!Object.hasOwn(info.files, name)) return
  path.value = name
  mobile.value = 'editor'
  expanded.value = false
  emit('file', name)
  void editor.value?.focus(line, column)
}
async function locateGoal(code: string) {
  const isEvidence = code === 'B1' || code === 'B5'
  switchLeft(isEvidence ? 'evidence' : 'task')
  await nextTick()
  if (isEvidence) evidence.value?.locate(code)
  else guide.value?.locate(code)
}
function locate(row: Result) {
  const point = row.location
  if (point) openFile(point.file, point.line, point.column)
  if (previous.value) issue.value = '定位来自先前版本，当前文件的行号可能已经变化。'
}
async function scrollTab() {
  await nextTick()
  activeTab.value?.querySelector('[aria-current="true"]')?.scrollIntoView({block: 'nearest', inline: 'nearest'})
}
// 从需求区切回窄屏编辑器时，文件可能没变，但标签栏刚刚恢复可见。
watch([path, mobile], scrollTab)
function viewOutput() {
  mobile.value = 'results'
  collapsed.value = false
  choice.value = undefined
  reports.value?.show('result')
}
function runTests() {
  if (!ready.value) return
  viewOutput()
  void evaluate('run')
}
function toggleHeight() {
  expanded.value = !expanded.value
  collapsed.value = false
}
function toggleCollapse() {
  collapsed.value = !collapsed.value
  expanded.value = false
}

type Difference = { base: Material; target: Material; from: string; to: string }
type Action = 'submit' | 'restore' | 'local' | 'remote' | 'back' | 'logout'
type WindowState = {
  title: string; description?: string; action?: Action; confirm?: string; diff?: Difference; restore?: Restore; shortcuts?: boolean
}
const modal = shallowRef<WindowState>()
function compare(item: Partial<WindowState> = {}) {
  try {
    modal.value = { title: '工程差异', diff: {
      base: starter, target: snapshot(), from: '起始工程', to: '当前编辑',
    }, ...item }
  } catch (e) { issue.value = (e as Error).message }
}
function submit() {
  if (!ready.value) return
  compare({title: '确认提交验收', action: 'submit', confirm: '提交验收',
    description: `${info.task} · v${info.version} · 第 ${info.round_no} 轮。将保存并提交全部可编辑文件${info.mode === 'bugfix' ? '和复现说明' : ''}。正式评测会记录本次尝试，通过后结束本轮。`})
}
async function fetchSnapshot(row: Result) {
  const value = await coding<Snapshot>(`/submissions/${row.submission_id}/snapshot`)
  if (value.assignment_id !== props.initial.assignment_id || value.task_version_id !== info.task_version_id
    || value.submission_id !== row.submission_id || value.draft_revision !== row.draft_revision) {
    throw new ApiError('历史快照与本轮不一致。', 409)
  }
  return value
}
async function loadChange(job: () => Promise<WindowState>) {
  if (loading.value) return
  loading.value = true
  issue.value = ''
  try {
    const item = await job()
    if (alive && !modal.value) modal.value = item
  } catch (cause) { issue.value = cause instanceof Error && cause.constructor === Error ? cause.message : errorMessage(cause) }
  finally { loading.value = false }
}
function compareHistory(row: Result, before?: Result) {
  void loadChange(async () => {
    const target = await fetchSnapshot(row)
    if (before || status.value === 'completed') {
      return {title: '提交差异', diff: {
        base: before ? await fetchSnapshot(before) : starter, target,
        from: before ? '提交 #' + before.submission_id : '起始工程', to: '提交 #' + row.submission_id,
      }}
    }
    return {title: '历史提交与当前编辑', diff: {base: target, target: snapshot(), from: '提交 #' + row.submission_id, to: '当前编辑'}}
  })
}
function confirmRestore(row?: Result, previousDraft = false) {
  void loadChange(async () => {
    const previous = saved.value
    const frozen = snapshot()
    const target = row ? await fetchSnapshot(row) : !previousDraft ? starter : dirty.value
      ? previous : await coding<Draft>(assignment + '/draft?revision=' + (previous.revision - 1))
    if (saved.value !== previous || !sameMaterial(frozen, snapshot())) {
      throw new ApiError('读取历史期间草稿发生了变化，请根据最新内容重新对比。', 409)
    }
    const name = row ? '提交 #' + row.submission_id : previousDraft ? '上一版草稿' : '起始工程'
    return {
      title: row ? '恢复历史提交' : previousDraft ? '恢复上一版草稿' : '重置工程',
      action: 'restore', confirm: row || previousDraft ? '确认恢复' : '确认重置',
      description: '将先保存当前编辑，再用' + name + '替换本轮全部可编辑文件和说明。恢复会新增草稿，原提交与报告不变。',
      restore: row ? {source: 'submission', submission_id: row.submission_id!} : {source: previousDraft ? 'previous' : 'starter'},
      diff: { base: frozen, target, from: '当前编辑', to: name },
    }
  })
}
function resolveConflict(local: boolean) {
  const remote = conflict.value
  if (!remote) return
  const theirs = '服务端修订 ' + remote.revision
  const ours = '本地编辑'
  try {
    modal.value = {
      title: local ? '保留本地内容' : '载入服务端草稿',
      description: local ? '将本地全部文件和说明另存为下一版，服务端现有修订仍可恢复。'
        : '将用服务端的文件和说明替换本地未保存的内容，此操作会丢弃本地编辑。',
      confirm: local ? '保留本地并保存' : '载入服务端', action: local ? 'local' : 'remote',
      diff: local ? {base: remote, target: snapshot(), from: theirs, to: ours}
        : {base: snapshot(), target: remote, from: ours, to: theirs},
    }
  } catch (e) { issue.value = (e as Error).message }
}
function leave(action: 'back' | 'logout') {
  if (mustStay.value || busy.value || pendingRequest.value) {
    modal.value = { title: action === 'back' ? '返回项目？' : '退出登录？', action, confirm: '确认离开',
      description: '仍有未同步的更改或待确认的请求。离开会清除本页未保存的内容，已受理的评测会继续运行。' }
  } else if (action === 'back') emit('back')
  else emit('logout')
}
function confirm() {
  const op = modal.value
  modal.value = undefined
  if (!op) return
  switch (op.action) {
    case 'submit':
      if (ready.value) { viewOutput(); void evaluate('submission') }
      break
    case 'restore': if (op.restore && ready.value) void restore(op.restore); break
    case 'local': case 'remote': void resolve(op.action === 'local'); break
    case 'back': emit('back'); break
    case 'logout': emit('logout'); break
  }
}
async function copyChanges() {
  try {
    await navigator.clipboard.writeText(JSON.stringify({files: files.value, form: form.value}, null, 2))
    copied.value = true
  } catch { issue.value = '当前浏览器不允许写入剪贴板，请在编辑区选择并复制。' }
}
function keys(event: KeyboardEvent) {
  if (event.isComposing || modal.value || !(event.ctrlKey || event.metaKey) || event.altKey) return
  if (event.key.toLowerCase() === 's') {
    event.preventDefault()
    event.stopPropagation()
    if (writable.value && !conflict.value && !restoring.value) void save()
  } else if (event.key === 'Enter') {
    event.preventDefault()
    // 编辑器默认把 Mod-Enter 解释为插入空行，必须在捕获阶段先处理试跑。
    event.stopPropagation()
    if (event.shiftKey) submit()
    else runTests()
  } else if (event.shiftKey && /^Digit[1-4]$/.test(event.code)) {
    event.preventDefault()
    event.stopPropagation()
    const panel = panels[Number(event.code.at(-1)) - 1].id
    choosePanel(panel)
    if (panel === 'results') {
      if (collapsed.value) toggleCollapse()
      void nextTick(() => document.querySelector<HTMLButtonElement>('[data-action="result"]')?.focus())
    }
  }
}
onMounted(() => {
  window.addEventListener('keydown', keys, true)
  window.addEventListener('resize', scrollTab)
  emit('file', path.value)
  void scrollTab()
})
onBeforeUnmount(() => {
  alive = false
  window.removeEventListener('keydown', keys, true)
  window.removeEventListener('resize', scrollTab)
})
</script>

<template>
  <div data-testid="workspace" class="studio" :data-mobile="mobile">
    <header class="studio-top">
      <div class="studio-identity">
        <button class="wb-icon" aria-label="返回项目" title="返回项目" data-action="back" @click="leave('back')"><ArrowLeft /></button>
        <span class="studio-project">项目实战</span><ChevronsRight class="studio-divider" />
        <strong class="wb-mono">{{ info.task }}</strong>
        <span class="version">v{{ info.version }} · 第 {{ info.round_no }} 轮</span>
        <span v-if="status === 'completed'" class="wb-tag"><Check />已完成</span>
      </div>
      <div class="studio-actions">
        <span data-testid="save-state" class="save-state" aria-live="polite"
          :class="{ attention: failure || conflict || dirty || offline }" :title="'修订 ' + saved.revision">
          <CloudOff v-if="offline || failure || conflict" /><LoaderCircle v-else-if="saving" class="wb-spinning" />
          <CloudCheck v-else-if="!dirty" />
          <span>{{ state }}</span>
        </span>
        <button class="wb-icon save" title="保存草稿 (Ctrl+S)" aria-label="保存草稿" data-action="save"
          :disabled="!writable || restoring || !!conflict || saving || loggingOut" @click="save"><Save /></button>
        <div class="studio-sep"></div>
        <button class="wb-btn test-action" title="运行公开测试 (Ctrl+Enter)" aria-label="运行公开测试" data-action="run" :disabled="!ready" @click="runTests">
          <Play /> <span>运行<span class="full-label">公开测试</span></span>
        </button>
        <button class="wb-primary" title="提交验收 (Ctrl+Shift+Enter)" aria-label="提交验收" data-action="submit" :disabled="!ready" @click="submit">
          <Send /> <span>提交<span class="full-label">验收</span></span>
        </button>
      </div>
      <button class="wb-icon leave-session" data-action="logout" :title="account?.username + ' · 退出登录'" aria-label="退出登录" :disabled="loggingOut" @click="leave('logout')"><LogOut /></button>
    </header>
    <div class="studio-messages">
      <div v-if="logoutError" class="wb-notice" role="alert">{{ logoutError }}</div>
      <div v-if="!writable && !dirty" class="wb-notice done-note">
        <template v-if="status === 'completed'">本轮已完成，当前草稿只读。<button @click="mobile = 'results'; reports?.show('recap')">查看复盘</button><button @click="leave('back')">返回项目</button></template>
        <template v-else>当前账号或轮次仅支持查看工程与已有记录。</template>
      </div>
      <div v-if="!writable && dirty" class="wb-notice" role="alert">
        本轮已结束，以下是未提交的本地编辑。请在离开前复制。<button @click="copyChanges">{{ copied ? '已复制' : '复制全部修改' }}</button>
      </div>
      <div v-else-if="conflict" class="wb-notice" role="alert">
        服务端已有修订 {{ conflict.revision }}，本地内容仍保留。
        <button data-action="keep-local" @click="resolveConflict(true)">对比并保留本地</button>
        <button data-action="use-remote" @click="resolveConflict(false)">载入服务端</button>
      </div>
      <div v-else-if="offline || failure" class="wb-notice" role="alert">
        {{ offline ? '网络已断开。' : failure }} 编辑留在当前页面，刷新可能丢失。
        <button data-action="retry-save" @click="save">重新保存</button>
      </div>
      <div v-if="error || issue" class="wb-notice" role="alert">
        {{ issue || error }}
        <template v-if="pendingRequest">受理状态待确认。<button data-action="retry-request" @click="viewOutput(); retry()">重试原请求</button></template>
        <button v-else @click="issue = ''; error = ''">关闭</button>
      </div>
      <div v-if="loading" class="wb-notice" role="status">正在读取历史版本…</div>
    </div>

    <nav class="studio-mobile-nav" aria-label="工作台区域">
      <button v-for="p in panels" :key="p.id" :data-panel="p.id" :aria-pressed="mobile === p.id" @click="choosePanel(p.id)">
        <component :is="p.icon" />{{ p.name }}
      </button>
    </nav>
    <div class="studio-body" :class="{ 'no-left': hideLeft, 'result-expanded': expanded, 'result-collapsed': collapsed }">
      <aside class="studio-left" aria-label="任务和工程">
        <nav class="studio-menu" aria-label="阅读区">
          <button data-panel="task" :aria-pressed="left === 'task'" @click="switchLeft('task')"><BookOpen />任务要求</button>
          <button data-panel="files" :aria-pressed="left === 'files'" @click="switchLeft('files')"><Files />工程文件</button>
          <button v-if="info.mode === 'bugfix'" data-action="evidence" :aria-pressed="left === 'evidence'" @click="switchLeft('evidence')"><FlaskConical />复现与说明</button>
        </nav>
        <section class="left-scroll" aria-label="任务要求" v-show="left === 'task'">
          <TaskGuide ref="guide" :info="info" :last="current" :previous="previous" :writable="writable"
            @open="openFile" @evidence="locateGoal('B1')" />
        </section>
        <section class="left-scroll" v-show="left === 'files'"><FileTree :info="info" :files="files" :path="path" :readonly="!writable" @open="openFile" /></section>
        <section v-if="info.mode === 'bugfix'" class="left-scroll" v-show="left === 'evidence'">
          <BugEvidence ref="evidence" v-model="form" :readonly="!writable || restoring || loggingOut" :input="info.example.input" @open="openFile" />
        </section>
      </aside>
      <section class="studio-editor" aria-label="编辑与阅读">
        <div class="studio-files">
          <button class="wb-icon hide-task" :aria-label="hideLeft ? '显示任务' : '收起任务'" :title="hideLeft ? '显示任务' : '收起任务'" @click="hideLeft = !hideLeft">
            <PanelLeftOpen v-if="hideLeft" /><PanelLeftClose v-else />
          </button>
          <div class="file-tabs" ref="activeTab">
            <button v-for="tab in tabPaths" :key="tab" :data-tab="tab" :aria-current="path === tab" :title="tab" @click="openFile(tab)">
              <LockKeyhole v-if="!info.editable_paths.includes(tab) || !writable" /><FlaskConical v-else-if="tab.startsWith('tests/')" /><FileCode2 v-else />
              {{ fileName(tab) }}<b v-if="tab in files && files[tab] !== info.files[tab]" aria-label="与起始工程不同"></b>
            </button>
          </div>
          <button class="wb-link compare" data-action="compare" title="与起始工程对比" @click="compare()"><DiffIcon />差异</button>
        </div>
        <div class="studio-tools">
          <span class="wb-mono file-path" :title="path">{{ path }}</span>
          <span class="wb-tag file-access" :class="{ readonly }">{{ readonly ? '只读' : path.startsWith('tests/') ? '补测区' : '可编辑' }}</span>
          <div class="bar-tools">
            <button class="wb-icon" aria-label="搜索" title="搜索 (Ctrl+F)" @click="editor?.command('search')"><Search /></button>
            <button class="wb-icon" aria-label="撤销" title="撤销 (Ctrl+Z)" :disabled="readonly || !position.undo" @click="editor?.command('undo')"><Undo2 /></button>
            <button class="wb-icon" aria-label="重做" title="重做 (Ctrl+Y)" :disabled="readonly || !position.redo" @click="editor?.command('redo')"><Redo2 /></button>
            <div class="studio-sep"></div>
            <button class="wb-icon" data-action="previous" aria-label="恢复上一版草稿" title="恢复上一版草稿" :disabled="!ready || saving || (saved.revision < 2 && !dirty)" @click="confirmRestore(undefined, true)"><History /></button>
            <button class="wb-icon" data-action="reset" aria-label="重置工程" title="重置工程" :disabled="!ready" @click="confirmRestore()"><RotateCcw /></button>
          </div>
        </div>
        <SourceEditor ref="editor" :path="path" :text="text" :readonly="readonly" :generation="generation"
          @edit="(name, value) => { files[name] = value }"
          @position="(line, column, undo, redo) => position = {line, column, undo, redo}" />
        <div class="editor-bottom">
          <span>第 {{ position.line }} 行，第 {{ position.column }} 列</span>
          <span>修订 {{ saved.revision }}</span><span class="lang">{{ /\.(cpp|h)$/.test(path) ? 'C++17' : '文本' }} · UTF-8</span>
          <span class="counter" :class="{ exceeded: bytes > 16384 && !readonly }">{{ (bytes / 1024).toFixed(1) }}{{ readonly ? '' : ' / 16' }} KiB</span>
          <button class="wb-icon" aria-label="键盘快捷键" title="键盘快捷键" @click="modal = {title: '键盘快捷键', shortcuts: true}"><Keyboard /></button>
        </div>
      </section>
      <div class="studio-results">
        <ReportPane ref="reports" :info="info" :summary="summary" :row="current" :run="run" :history="history"
          :previous="previous" :writable="writable" :busy="busy || restoring || !!pendingRequest" :lookup-error="lookupError"
          :collapsed="collapsed" :expanded="expanded" @collapse="toggleCollapse" @expand="toggleHeight"
          @select="choice = $event" @refresh="refresh" @restore="confirmRestore" @compare="compareHistory"
          @retry="row => { viewOutput(); retry(row) }" @goal="locateGoal" @locate="locate" @back="leave('back')" />
      </div>
    </div>
    <Modal v-if="modal" :title="modal.title" :wide="!!modal.diff" @close="modal = undefined">
      <p v-if="modal.description">{{ modal.description }}</p>
      <FileDiff v-if="modal.diff" v-bind="modal.diff" />
      <div v-if="modal.shortcuts" class="shortcuts">
        <div>保存草稿 <kbd>Ctrl + S</kbd></div><div>运行公开测试 <kbd>Ctrl + Enter</kbd></div>
        <div>确认提交前查看差异 <kbd>Ctrl + Shift + Enter</kbd></div>
        <div>需求 / 文件 / 编辑 / 结果 <kbd>Ctrl + Shift + 1 至 4</kbd></div>
        <div>查找、跳转到行 <kbd>Ctrl + F / G</kbd></div><div>撤销、重做 <kbd>Ctrl + Z / Y</kbd></div>
        <div>缩进、减少缩进 <kbd>Tab / Shift + Tab</kbd></div><div>移出编辑器 <kbd>Esc 然后 Tab</kbd></div>
        <p class="wb-note">macOS 中使用 ⌘ 代替 Ctrl。</p>
      </div>
      <template #actions>
        <button class="wb-btn" @click="modal = undefined">{{ modal.action ? '取消' : '关闭' }}</button>
        <button v-if="modal.action" class="wb-primary" data-action="confirm" @click="confirm">{{ modal.confirm }}</button>
      </template>
    </Modal>
  </div>
</template>
