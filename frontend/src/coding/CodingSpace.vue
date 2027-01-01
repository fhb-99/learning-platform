<script setup lang="ts">
import { computed, defineAsyncComponent, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import { account, api, ApiError, clearSession, errorMessage, type Account } from '../session'
import { coding, type Directory, type Summary, type Draft, type TaskPackage } from './model'
import ProjectDirectory from './ProjectDirectory.vue'
import './coding.css'

defineProps<{ logoutError: string; loggingOut: boolean }>()
const emit = defineEmits<{ studio: [value: boolean]; logout: [] }>()
const Studio = defineAsyncComponent(() => import('./Studio.vue'))
const data = shallowRef<Directory>()
const workspace = shallowRef<{ info: TaskPackage; initial: Summary; draft: Draft }>()
const busy = ref(false)
const error = ref('')
const unavailable = ref(false)
const params = new URLSearchParams(location.hash.slice(1))
const assignmentId = ref(Number(params.get('assignment')) || 0)
const suggestedFile = ref(params.get('file') ?? '')
const owner = account.value
const valid = () => alive && owner === account.value
let alive = true

function setRoute(id = 0, path?: string) {
  if (!valid()) return
  assignmentId.value = id
  const route = new URLSearchParams({ view: 'coding' })
  if (id) route.set('assignment', String(id))
  if (id && path) route.set('file', path)
  history.replaceState(null, '', '#' + route)
  emit('studio', !!id)
}
async function request(job: () => Promise<void>) {
  if (busy.value || !valid()) return
  busy.value = true
  error.value = ''
  unavailable.value = false
  try { await job() }
  catch (cause) {
    if (!valid()) return
    unavailable.value = !assignmentId.value && !data.value && cause instanceof ApiError && cause.status === 404
    error.value = unavailable.value ? '当前服务未开启项目实战。请使用本机练习环境，其他学习功能可照常使用。'
      : errorMessage(cause)
  } finally { busy.value = false }
}

function browse() {
  if (!valid() || busy.value) return
  workspace.value = undefined
  suggestedFile.value = ''
  setRoute()
  void request(async () => {
    const list = await coding<Directory>('/tasks')
    if (valid()) data.value = list
  })
}

async function load(id: number) {
  if (!valid()) return
  setRoute(id, suggestedFile.value)
  const path = `/assignments/${id}`
  const [info, initial, draft] = await Promise.all([
    coding<TaskPackage>(path + '/package'), coding<Summary>(path), coding<Draft>(path + '/draft'),
  ])
  if (!valid()) return
  if ([info, initial, draft].some(item => item.assignment_id !== id || item.task_version_id !== info.task_version_id)
      || info.editable_paths.some(key => !(key in draft.files))) {
    throw new ApiError('任务和草稿的版本不一致，请重新打开。', 409)
  }
  workspace.value = { info, initial, draft }
  window.scrollTo({top: 0})
}
function start(task?: string, repeat = false) {
  void request(async () => {
    const item = await coding<Summary>('/assignments', task ? { task, repeat } : {})
    suggestedFile.value = ''
    await load(item.assignment_id)
  })
}
function retry() {
  if (assignmentId.value) void request(() => load(assignmentId.value))
  else browse()
}
const current = computed(() => workspace.value?.initial.assignment_id)
const routeFile = (file: string) => { if (current.value) setRoute(current.value, file) }

async function checkAccount() {
  if (!valid() || document.hidden || !navigator.onLine) return
  try {
    const session = await api<Account>('/auth/me')
    if (valid() && (owner?.username !== session.username || owner.csrf_token !== session.csrf_token)) {
      clearSession('登录账号已切换，请重新登录。')
    }
  } catch { /* 会话过期由请求层处理。断网期间不清除未保存的编辑。 */ }
}

onMounted(() => {
  retry()
  window.addEventListener('focus', checkAccount)
  window.addEventListener('pageshow', checkAccount)
  document.addEventListener('visibilitychange', checkAccount)
})
onBeforeUnmount(() => {
  alive = false
  window.removeEventListener('focus', checkAccount)
  window.removeEventListener('pageshow', checkAccount)
  document.removeEventListener('visibilitychange', checkAccount)
})
</script>

<template>
  <div class="wb">
    <Suspense v-if="workspace">
      <Studio :key="workspace.initial.assignment_id" v-bind="workspace" :suggested-file="suggestedFile"
        :logging-out="loggingOut" :logout-error="logoutError" @back="browse" @file="routeFile" @logout="emit('logout')" />
      <template #fallback><div class="wb-placeholder" role="status">正在加载代码编辑器…</div></template>
    </Suspense>
    <template v-else-if="!assignmentId">
      <div class="topbar"><span>学习空间 <span class="breadcrumb-divider">/</span> 项目实战</span></div>
      <div class="page-content">
        <h1>项目实战</h1>
        <div v-if="error" class="wb-placeholder" role="alert">
          <p>{{ error }}</p><button class="wb-btn" @click="retry">重新连接</button>
        </div>
        <ProjectDirectory v-if="data" :data="data" :busy="busy" @start="start" @open="id => request(() => load(id))" />
        <div v-else-if="busy" class="wb-placeholder" role="status">正在读取实战项目…</div>
      </div>
    </template>
    <div v-else class="wb-placeholder">
      <p v-if="busy" role="status">正在读取本轮工程和草稿…</p>
      <template v-else><p role="alert">{{ error }}</p>
        <button class="wb-btn" @click="browse">返回项目</button>
        <button class="wb-primary" @click="retry">重新打开</button>
      </template>
    </div>
  </div>
</template>
