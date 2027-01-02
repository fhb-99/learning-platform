<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { api, ApiError, errorMessage } from './session'
import { rememberListPosition } from './listPosition'
import UiIcon from './UiIcon.vue'

type Content = { stem: string; options: { id: string; text: string }[]; correct_answer: string; explanation: string; source: string }
type Draft = Content & { revision: number; published_version_id: number | null }
type Detail = { id: number; code: string; track_id: number; domain_code: string; latest_version: number | null; draft: Draft }
type Version = Content & { id: number; version: number; published_at: string; published_by: number | null }
type Row = { id: number; code: string; stem: string; latest_version: number | null; has_draft: boolean }
const props = defineProps<{ domainCode: string; trackId: number }>()
const emit = defineEmits<{ busy: [value: boolean] }>()
const rows = ref<Row[]>([])
const total = ref(0)
const offset = ref(0)
const loading = ref(false)
const writing = ref<'save' | 'publish' | ''>('')
const error = ref('')
const notice = ref('')
const conflict = ref(false)
const detail = ref<Detail | null>(null)
const creating = ref(false)
const code = ref('')
const versions = ref<Version[]>([])
const nextVersion = ref<number | null>(null)
const versionError = ref('')
const versionList = ref<HTMLDetailsElement>()
const publishConfirm = ref(false)
const preview = ref(false)
const draftForm = ref<HTMLFormElement>()
const position = rememberListPosition()
const blank = (): Content => ({ stem: '', options: Array.from('ABCD', id => ({ id, text: '' })), correct_answer: '', explanation: '', source: '' })
const form = ref<Content>(blank())
const editing = computed(() => creating.value || detail.value !== null)
const snapshot = computed(() => JSON.stringify([code.value, form.value]))
const baseline = ref(snapshot.value)
const dirty = computed(() => editing.value && snapshot.value !== baseline.value)
const status = computed(() => {
  if (dirty.value) return '有未保存的修改'
  if (creating.value) return '尚未填写'
  if (detail.value?.draft.published_version_id) return '已发布 v' + detail.value.latest_version
  return '草稿已保存，尚未发布'
})
let generation = 0

watch([dirty, writing], () => emit('busy', dirty.value || !!writing.value), { flush: 'sync' })
watch(snapshot, () => {
  publishConfirm.value = false
  notice.value = ''
  if (!conflict.value) error.value = ''
}, { flush: 'sync' })

function beforeUnload(event: BeforeUnloadEvent) {
  if (dirty.value || writing.value) {
    event.preventDefault()
    event.returnValue = true
  }
}

onMounted(() => {
  window.addEventListener('beforeunload', beforeUnload)
  void loadList()
})
onBeforeUnmount(() => {
  ++generation
  window.removeEventListener('beforeunload', beforeUnload)
  emit('busy', false)
})

function focus(id: string) {
  nextTick(() => document.getElementById(id)?.focus())
}

function fill(data: Detail | null) {
  const draft = data?.draft
  creating.value = !data
  detail.value = data
  code.value = data?.code ?? ''
  form.value = draft ? {
    stem: draft.stem, options: draft.options.map(({ id, text }) => ({ id, text })),
    correct_answer: draft.correct_answer, explanation: draft.explanation, source: draft.source,
  } : blank()
  baseline.value = snapshot.value
  publishConfirm.value = preview.value = conflict.value = false
  notice.value = error.value = ''
}

async function loadList(restore = false) {
  const version = ++generation
  loading.value = true
  detail.value = null
  creating.value = conflict.value = false
  rows.value = []
  error.value = notice.value = ''
  try {
    const data = await api<{ items: Row[]; total: number }>(`/admin/questions?track_id=${props.trackId}&offset=${offset.value}`)
    if (version !== generation) return
    rows.value = data.items
    total.value = data.total
  } catch (cause) {
    if (version === generation) error.value = errorMessage(cause)
  } finally {
    if (version === generation) loading.value = false
  }
  if (version === generation && restore) {
    await position.restore(rows.value.map(row => row.id), id => document.getElementById('edit-' + id))
  }
}

function page(step: number) {
  offset.value += step
  void loadList()
  window.scrollTo(0, 0)
}

async function loadVersions(more = false) {
  if (!detail.value) return
  const version = generation
  const cursor = more && nextVersion.value ? '?before_version=' + nextVersion.value : ''
  versionError.value = ''
  loading.value = true
  try {
    const data = await api<{ items: Version[]; next_cursor: number | null }>(`/admin/questions/${detail.value.id}/versions${cursor}`)
    if (version !== generation) return
    versions.value = more ? versions.value.concat(data.items) : data.items
    nextVersion.value = data.next_cursor
  } catch (cause) {
    if (version === generation) versionError.value = errorMessage(cause)
  } finally {
    if (version === generation) loading.value = false
  }
}

function showVersions() {
  if (!versionList.value) return
  versionList.value.open = true
  versionList.value.querySelector('summary')?.focus()
  versionList.value.scrollIntoView({ block: 'start' })
}

function togglePreview() {
  preview.value = !preview.value
  nextTick(() => document.getElementById('editor-heading')?.scrollIntoView({ block: 'start' }))
}

async function openQuestion(id: number, index?: number, historyOnly = false) {
  if (index !== undefined) position.remember(id, index)
  const version = ++generation
  loading.value = true
  error.value = notice.value = ''
  try {
    const data = await api<Detail>('/admin/questions/' + id)
    if (version !== generation) return
    if (data.track_id !== props.trackId || data.domain_code !== props.domainCode) {
      error.value = '题目不属于当前方向，请刷新列表。'
      return
    }
    fill(data)
    versions.value = []
    nextVersion.value = null
    await loadVersions()
    if (version !== generation) return
    await nextTick()
    if (historyOnly) showVersions()
    else {
      window.scrollTo(0, 0)
      focus('editor-heading')
    }
  } catch (cause) {
    if (version === generation) error.value = errorMessage(cause)
  } finally {
    if (version === generation) loading.value = false
  }
}

function newQuestion() {
  fill(null)
  versions.value = []
  nextVersion.value = null
  versionError.value = ''
  focus('question-code')
}

function writeError(cause: unknown) {
  conflict.value = cause instanceof ApiError && cause.status === 409 && !!detail.value
  error.value = errorMessage(cause)
  if (!(cause instanceof ApiError) || cause.status >= 500) {
    error.value = creating.value ? '无法确认是否已创建，请保留当前内容，在另一标签页核对题目标识。'
      : writing.value === 'publish' ? '无法确认发布结果，可以重试同一修订的发布。'
        : '无法确认是否保存，请保留修改内容，重新加载后核对草稿。'
  }
  if (conflict.value) publishConfirm.value = false
  focus('editor-error')
}

async function save() {
  if (writing.value || loading.value || !dirty.value || conflict.value) return
  // 窄屏预览会隐藏表单，先回到编辑视图再让浏览器定位无效字段。
  if (!draftForm.value?.checkValidity()) {
    preview.value = false
    await nextTick()
    draftForm.value?.reportValidity()
    return
  }
  writing.value = 'save'
  error.value = notice.value = ''
  try {
    if (creating.value) {
      const result = await api<{ id: number }>('/admin/questions', {
        method: 'POST', body: JSON.stringify({ ...form.value, code: code.value, track_id: props.trackId }),
      })
      // 新建接口只返回 id，继续编辑时使用首个修订号。服务端会去掉内容首尾的空白。
      const content = form.value
      fill({
        id: result.id, code: code.value, track_id: props.trackId, domain_code: props.domainCode, latest_version: null,
        draft: { revision: 1, published_version_id: null, stem: content.stem.trim(), correct_answer: content.correct_answer,
          options: content.options.map(option => ({ id: option.id, text: option.text.trim() })),
          explanation: content.explanation.trim(), source: content.source.trim() },
      })
    } else if (detail.value) {
      const draft = await api<Draft>(`/admin/questions/${detail.value.id}/draft`, {
        method: 'PUT', body: JSON.stringify({ ...form.value, revision: detail.value.draft.revision }),
      })
      fill({ ...detail.value, draft })
    }
    notice.value = '草稿已保存，可以核对后发布。'
    focus('review-publish')
  } catch (cause) { writeError(cause) }
  finally { writing.value = '' }
}

async function publish() {
  const current = detail.value
  if (!current || !publishConfirm.value || dirty.value || writing.value || loading.value || conflict.value) return
  writing.value = 'publish'
  error.value = notice.value = ''
  try {
    const result = await api<{ id: number; version: number }>(`/admin/questions/${current.id}/publish`, {
      method: 'POST', body: JSON.stringify({ revision: current.draft.revision }),
    })
    current.draft.published_version_id = result.id
    current.latest_version = result.version
    publishConfirm.value = false
    notice.value = `版本 v${result.version} 已发布。已有作答、每日题和复习沿用原版本。`
    await loadVersions()
    focus('editor-notice')
  } catch (cause) { writeError(cause) }
  finally { writing.value = '' }
}

function discard() {
  if (detail.value) void openQuestion(detail.value.id)
  else void loadList()
}
</script>

<template>
  <div v-if="!editing" class="bank">
    <div class="toolbar">
      <span v-if="!loading && !error">{{ total }} 道题目</span>
      <span v-else-if="loading" role="status" class="muted">正在读取题库…</span>
      <p v-else class="error" role="alert">{{ error }}</p>
      <div class="actions">
        <button class="icon-button" aria-label="刷新列表" title="刷新列表" :disabled="loading" @click="loadList()"><UiIcon name="refresh" /></button>
        <button class="primary-button" :disabled="loading" @click="newQuestion">新建题目</button>
      </div>
    </div>
    <p v-if="!total && !loading && !error" class="message">这个方向还没有题目，可以先新建一份草稿。</p>
    <table v-if="rows.length">
      <caption class="visually-hidden">当前方向的题库</caption>
      <thead><tr><th>题目</th><th>题目标识</th><th>状态</th><th>最新版本</th><th><span class="visually-hidden">操作</span></th></tr></thead>
      <tbody>
        <tr v-for="(row, index) in rows" :key="row.id">
          <td class="bank-stem"><span>{{ row.stem || '尚未填写题干' }}</span></td>
          <td class="bank-code">{{ row.code }}</td>
          <td :class="{ success: !row.has_draft && row.latest_version }">{{ row.has_draft ? row.latest_version ? '有新草稿' : '草稿' : row.latest_version ? '已发布' : '未发布' }}</td>
          <td class="bank-version">{{ row.latest_version ? 'v' + row.latest_version : '暂无版本' }}</td>
          <td class="operations">
            <button :id="'edit-' + row.id" class="text-button" :aria-label="'编辑，' + row.code" :disabled="loading" @click="openQuestion(row.id, index)">编辑</button>
            <button v-if="row.latest_version" class="text-button" :aria-label="'查看版本，' + row.code" :disabled="loading" @click="openQuestion(row.id, index, true)">查看版本</button>
          </td>
        </tr>
      </tbody>
    </table>
    <div v-if="total > 20" class="pager">
      <button class="secondary-button" :disabled="!offset || loading" @click="page(-20)">上一页</button>
      <span>{{ offset + 1 }}–{{ Math.min(offset + 20, total) }} / {{ total }}</span>
      <button class="secondary-button" :disabled="loading || offset + 20 >= total" @click="page(20)">下一页</button>
    </div>
  </div>

  <div v-else class="editor" :class="{ previewing: preview }">
    <div class="toolbar">
      <button class="text-button" :disabled="dirty || !!writing || loading" @click="loadList(true)"><UiIcon name="back" />返回题目列表</button>
      <button v-if="detail" class="text-button" @click="showVersions">历史版本</button>
    </div>
    <div class="editor-heading">
      <h2 id="editor-heading" tabindex="-1">{{ creating ? '新建题目' : '编辑题目' }}</h2>
      <span class="muted" role="status">{{ status }}<template v-if="detail"> · 修订 {{ detail.draft.revision }}</template></span>
      <button class="text-button preview-toggle" :aria-pressed="preview" @click="togglePreview">{{ preview ? '返回编辑' : '预览题目' }}</button>
    </div>
    <div class="editor-layout">
      <form id="draft-form" ref="draftForm" novalidate @submit.prevent="save">
        <fieldset :disabled="!!writing || loading">
          <label>题目标识
            <input id="question-code" v-model="code" :disabled="!creating" maxlength="64" pattern="[a-z0-9][a-z0-9_\-]{2,63}" required placeholder="如 computer-network-001" />
          </label>
          <p v-if="creating" class="muted">3–64 位小写字母、数字、下划线或连字符，以字母或数字开头。保存后标识与方向固定。</p>
          <label>题干<textarea v-model="form.stem" maxlength="10000" rows="3" /></label>
          <label v-for="option in form.options" :key="option.id" class="edit-option">
            选项 {{ option.id }}<textarea v-model="option.text" maxlength="2000" rows="1" />
          </label>
          <label>正确答案<select v-model="form.correct_answer">
            <option value="">尚未选择</option>
            <option v-for="key in 'ABCD'" :key="key">{{ key }}</option>
          </select></label>
          <label>解析<textarea v-model="form.explanation" maxlength="10000" rows="3" /></label>
          <label>内容来源<input v-model="form.source" maxlength="255" placeholder="填写自编说明或可追溯来源" /></label>
        </fieldset>
      </form>
      <aside class="preview" aria-label="题目预览">
        <h3>题目预览</h3>
        <p class="stem">{{ form.stem || '尚未填写题干' }}</p>
        <div v-for="option in form.options" :key="option.id" class="answer-option">
          <input type="radio" disabled :checked="form.correct_answer === option.id" :aria-label="'选项 ' + option.id" />
          <span class="option-key">{{ option.id }}</span><span class="option-text">{{ option.text || '尚未填写' }}</span>
        </div>
        <p>正确答案　<strong>{{ form.correct_answer || '尚未选择' }}</strong></p>
        <p class="explanation">{{ form.explanation || '尚未填写解析' }}</p>
        <p class="muted">{{ form.source || '尚未填写来源' }}</p>
      </aside>
    </div>
    <div class="publication">
      <p v-if="dirty" class="muted">请先保存或放弃修改，再离开题目。</p>
      <p v-if="error" id="editor-error" class="error" role="alert" tabindex="-1">{{ error }}</p>
      <p v-if="notice" id="editor-notice" class="success" role="status" tabindex="-1">{{ notice }}</p>
      <div v-if="publishConfirm" class="confirm">
        <h3>发布当前草稿？</h3>
        <p>请核对题干、四个不同选项、正确答案、解析与来源。发布后将新增只读版本，已有作答和复习沿用原版本。</p>
        <div class="actions">
          <button id="confirm-publish" class="primary-button" :disabled="!!writing || dirty || loading" @click="publish">
            {{ writing === 'publish' ? '正在发布…' : '确认发布新版本' }}
          </button>
          <button class="text-button" :disabled="!!writing" @click="publishConfirm = false; focus('review-publish')">继续检查</button>
        </div>
      </div>
      <div v-else class="actions">
        <button v-if="dirty || creating || detail?.draft.published_version_id" form="draft-form" class="primary-button"
          :disabled="!dirty || !!writing || loading || conflict">{{ writing === 'save' ? '正在保存…' : '保存草稿' }}</button>
        <button v-else id="review-publish" class="primary-button" :disabled="!!writing || loading || conflict"
          @click="publishConfirm = true; focus('confirm-publish')">审核并发布</button>
        <button v-if="dirty || detail" class="text-button" :disabled="!!writing || loading" @click="discard">
          {{ dirty ? detail ? '放弃修改并重新加载' : '放弃修改并返回' : '重新加载草稿' }}
        </button>
      </div>
    </div>
    <details v-if="detail" ref="versionList" class="versions">
      <summary>已发布版本（只读）</summary>
      <p v-if="loading" class="muted" role="status">正在读取历史版本…</p>
      <div v-if="versionError">
        <p class="error" role="alert">历史版本读取失败。{{ versionError }}</p>
        <button class="secondary-button" @click="loadVersions()">重新读取历史版本</button>
      </div>
      <p v-else-if="!loading && !versions.length" class="muted">这道题尚未发布。</p>
      <details v-for="version in versions" :key="version.id" class="version">
        <summary>v{{ version.version }} · {{ new Date(version.published_at + 'Z').toLocaleString('zh-CN') }} · {{ version.published_by === null ? '历史样题导入' : '管理员 #' + version.published_by }}</summary>
        <h3>{{ version.stem }}</h3>
        <p v-for="option in version.options" :key="option.id">{{ option.id }}　{{ option.text }}</p>
        <p>正确答案　{{ version.correct_answer }}</p><p>解析　{{ version.explanation }}</p>
        <p>来源　{{ version.source }}</p>
      </details>
      <button v-if="nextVersion" class="secondary-button" :disabled="loading || !!writing" @click="loadVersions(true)">更早版本</button>
    </details>
  </div>
</template>

<style scoped>
.bank table { width: 100%; border-collapse: collapse; font-size: var(--label); }
.bank :is(th, td) { text-align: left; padding: 4px 12px; border-bottom: 1px solid var(--line); white-space: nowrap; }
.bank th { color: var(--muted); font-weight: 400; padding-block: 10px; }
.bank :is(th, td):first-child { padding-left: 0; }
.bank .bank-stem { width: 43%; white-space: normal; }
.bank-stem span { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow: hidden; }
.bank .bank-code { max-width: 17em; white-space: normal; color: var(--muted); }
.bank .operations { text-align: right; padding-right: 0; }
.operations button { min-width: var(--tap); }
.operations button + button { margin-left: 4px; }
.editor .toolbar { margin: 8px 0 16px; border-bottom: 1px solid var(--line); padding-bottom: 8px; }
.editor .toolbar button { padding-inline: 0; }
.editor-heading { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 16px; margin-bottom: 24px; }
.editor-layout { display: grid; grid-template-columns: 1fr 1fr; gap: 40px; align-items: start; }
.editor-layout > * { min-width: 0; }
.editor label { display: grid; gap: 6px; min-width: 0; font-size: var(--label); }
.editor label + label, .editor p + label { margin-top: 16px; }
.editor .edit-option { grid-template-columns: 4em minmax(0,1fr); align-items: baseline; }
.editor input:not([type=radio]), .editor textarea { width: 100%; }
.editor textarea { resize: vertical; field-sizing: content; }
.editor fieldset p { margin-top: 6px; font-size: var(--small); }
.preview-toggle { display: none; }
.preview { position: sticky; top: 24px; max-height: calc(100dvh - 48px); overflow: auto; padding: 0 4px; }
.preview h3 { margin-bottom: 16px; color: var(--muted); font-size: var(--label); }
.preview .answer-option { cursor: default; }
.preview p:not(.stem) { margin-top: 12px; }
.publication { margin: 24px 0; }
.publication p { margin-bottom: 12px; }
.confirm p { margin-block: 8px 16px; max-width: 44rem; color: var(--muted); font-size: var(--label); }
.versions { border-top: 1px solid var(--line); padding-block: 12px; }
.version { padding: 8px 0; }
.version summary { color: var(--accent); }
.version h3, .version p { white-space: pre-wrap; line-height: 1.8; margin-top: 8px; }
@media (max-width: 1119px) {
  .editor-heading { margin-bottom: 12px; }
  .editor-layout { display: block; }
  .preview-toggle { display: inline-flex; margin-left: auto; }
  .preview { display: none; position: static; overflow: visible; max-height: none; }
  .previewing .preview { display: block; }
  .previewing form, .preview h3 { display: none; }
  .editor .edit-option { grid-template-columns: 3.5em minmax(0,1fr); }
}
@media (max-width: 980px) {
  .bank table, .bank tbody { display: block; }
  .bank thead { display: none; }
  .bank tr { display: grid; grid-template-columns: auto minmax(0,1fr) auto; column-gap: 12px; align-items: center; border-top: 1px solid var(--line); padding: 16px 0 6px; }
  .bank td { border: 0; padding: 0; }
  .bank .bank-stem, .bank .bank-code { grid-column: 1 / -1; width: 100%; max-width: none; }
  .bank-stem span { font-size: var(--body); font-weight: 500; }
  .bank .bank-code { margin-block: 4px; font-size: var(--small); }
  .bank-version { color: var(--muted); }
}
</style>
