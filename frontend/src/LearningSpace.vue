<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import DailyPractice from './DailyPractice.vue'
import ReviewPractice from './ReviewPractice.vue'
import LearningHistory from './LearningHistory.vue'
import LearningExport from './LearningExport.vue'
import LearningSummary from './LearningSummary.vue'
import QuestionAdmin from './QuestionAdmin.vue'
import UiIcon from './UiIcon.vue'
import { account, api, errorMessage } from './session'
import { displayDate } from './learningDates'

type Domain = { code: string; name: string }
type Track = { id: number; name: string }
const sections = [
  { id: 'practice', name: '每日练习', short: '练习', group: '学习' },
  { id: 'review', name: '个人复习', short: '复习', group: '学习' },
  { id: 'history', name: '学习记录', short: '记录', group: '学习数据' },
  { id: 'summary', name: '学习汇总', group: '学习数据' },
  { id: 'export', name: '数据导出', group: '学习数据' },
  { id: 'admin', name: '题库管理', group: '管理' },
] as const
type View = typeof sections[number]['id']
const available = computed(() => sections.filter(item => item.id !== 'admin' || account.value?.is_admin))
const groups = computed(() => [...new Set(available.value.map(item => item.group))])
const initial = new URLSearchParams(location.hash.slice(1))
const view = ref<View>(available.value.find(item => item.id === initial.get('view'))?.id ?? 'practice')
const title = computed(() => available.value.find(item => item.id === view.value)?.name)
const menu = ref<HTMLDialogElement>()
const main = ref<HTMLElement>()
const busy = ref(false)
const loggingOut = ref(false)
const locked = computed(() => busy.value || loggingOut.value)
const logoutError = ref('')
const loading = ref(false)
const healthy = ref(false)
const ready = ref(false)
const checkedAt = ref('')
const connectionError = ref('')
const domains = ref<Domain[]>([])
const domain = ref(initial.get('domain') ?? '')
const scoped = computed(() => !['export', 'summary'].includes(view.value))
const needsTrack = computed(() => view.value === 'practice' || view.value === 'admin')
const tracks = ref<Track[]>([])
const track = ref(0)
const trackError = ref('')
const fetchingTracks = ref(false)
const selectedTracks = new Map<string, number>()
if (domain.value && initial.get('track')) selectedTracks.set(domain.value, Number(initial.get('track')))
const day = ref('')
const refresh = ref(0)
let trackRequest = 0

async function logout() {
  if (locked.value) return
  loggingOut.value = true
  logoutError.value = ''
  try {
    await api('/auth/logout', { method: 'POST' })
    account.value = null
  } catch (cause) { logoutError.value = errorMessage(cause) }
  finally { loggingOut.value = false }
}

function openMenu(event: MouseEvent) {
  // WebKit 触摸按钮时不会自动聚焦，先确定弹窗关闭后的返回位置。
  const trigger = event.currentTarget as HTMLButtonElement
  trigger.focus({ preventScroll: true })
  menu.value?.showModal()
}

function navigate(target: View) {
  if (locked.value) return
  menu.value?.close()
  if (view.value === target) return
  view.value = target
  nextTick(() => {
    window.scrollTo(0, 0)
    main.value?.focus({ preventScroll: true })
  })
}

function saveLocation(reset = false) {
  const params = reset ? new URLSearchParams() : new URLSearchParams(location.hash.slice(1))
  params.set('view', view.value)
  params.set('domain', domain.value)
  if (track.value && tracks.value.length > 1) params.set('track', String(track.value))
  else params.delete('track')
  history.replaceState(null, '', '#' + params)
}

function chooseTrack(id: number) {
  if (!tracks.value.some(item => item.id === id)) return
  track.value = id
  selectedTracks.set(domain.value, id)
  day.value = ''
  saveLocation()
}

async function loadTracks() {
  // 先切断旧方向和题目的关联。失败后只重试当前领域，请求乱序也不能串题。
  const request = ++trackRequest
  tracks.value = []
  track.value = 0
  trackError.value = ''
  fetchingTracks.value = false
  day.value = ''
  if (!domain.value || !needsTrack.value || !domains.value.length) return
  fetchingTracks.value = true
  try {
    const data = await api<Track[]>('/tracks?domain_code=' + encodeURIComponent(domain.value))
    if (request !== trackRequest) return
    tracks.value = data
    const previous = selectedTracks.get(domain.value)
    if (data.length) chooseTrack(data.find(item => item.id === previous)?.id ?? data[0].id)
  } catch (cause) {
    if (request === trackRequest) trackError.value = errorMessage(cause)
  } finally {
    if (request === trackRequest) fetchingTracks.value = false
  }
}

watch([view, domain], () => {
  void loadTracks()
  saveLocation(true)
}, { flush: 'sync' })
watch(title, value => { document.title = value + ' · 知识练习' }, { immediate: true })

async function checkConnection() {
  if (loading.value || locked.value) return
  const user = account.value
  loading.value = true
  healthy.value = ready.value = false
  connectionError.value = ''
  try {
    const options = { signal: AbortSignal.timeout(8000) }
    const health = await fetch('/api/health', options)
    healthy.value = health.ok && (await health.json()).status === 'ok'
    if (!healthy.value) throw new Error('暂时无法连接业务服务。')
    const readiness = await fetch('/api/ready', options)
    ready.value = readiness.ok && (await readiness.json()).status === 'ok'
    if (!ready.value) throw new Error('数据服务尚未就绪。')
    const response = await fetch('/api/v1/domains', options)
    if (!response.ok) throw new Error('暂时无法读取知识领域。')
    const data: Domain[] = await response.json()
    // 主动检查服务不卸载正在填写的表单，也不覆盖作答反馈。
    if (locked.value || user !== account.value) return
    const firstLoad = !domains.value.length
    domains.value = data
    if (!data.some(item => item.code === domain.value)) domain.value = data[0]?.code ?? ''
    else if (firstLoad) {
      saveLocation()
      void loadTracks()
    }
  } catch (cause) {
    connectionError.value = cause instanceof Error && cause.name === 'Error'
      ? cause.message : '连接失败或超时，请稍后重试。'
  } finally {
    checkedAt.value = new Date().toLocaleString('zh-CN', { hour12: false })
    loading.value = false
  }
}

onMounted(checkConnection)
onBeforeUnmount(() => { ++trackRequest })
</script>

<template>
  <a class="skip-link" href="#main-content" @click.prevent="main?.focus()">跳转到主要内容</a>
  <div class="app-shell">
    <aside class="app-sidebar">
      <div class="brand"><UiIcon name="book" />知识练习</div>
      <nav class="feature-nav" aria-label="功能导航">
        <div v-for="group in groups" :key="group">
          <p class="nav-label">{{ group }}</p>
          <button v-for="item in available.filter(entry => entry.group === group)" :key="item.id"
            :aria-current="view === item.id ? 'page' : undefined" :disabled="locked" @click="navigate(item.id)">
            <UiIcon :name="item.id" />{{ item.name }}
          </button>
        </div>
      </nav>
      <button v-if="account" class="account-trigger" :aria-label="'账号菜单，' + account.username"
        aria-haspopup="dialog" @click="openMenu">
        <span class="avatar">{{ account.username[0]?.toUpperCase() }}</span>
        <span class="account-name">{{ account.username }}</span><UiIcon name="more" />
      </button>
    </aside>

    <main id="main-content" ref="main" tabindex="-1" class="page-content" :class="'view-' + view">
      <header class="page-heading">
        <h1>{{ title }}</h1>
        <time v-if="day" :datetime="day">{{ displayDate(day) }}<span class="week">{{ ['周日','周一','周二','周三','周四','周五','周六'][new Date(day).getUTCDay()] }}</span></time>
      </header>

      <div v-if="!domains.length && (loading || connectionError || scoped)" class="empty-state">
        <p v-if="loading" role="status">正在加载学习空间…</p>
        <p v-else-if="connectionError" class="error" role="alert">{{ connectionError }}</p>
        <p v-else>暂无可用的知识领域。</p>
        <button v-if="!loading" class="secondary-button" @click="checkConnection">重新加载</button>
      </div>
      <template v-else>
        <div v-if="scoped" class="context-bar">
          <div class="scope">
            <label class="scope-choice">
              <span>{{ domains.find(item => item.code === domain)?.name }}</span><UiIcon name="down" />
              <select v-model="domain" aria-label="知识领域" :disabled="locked">
                <option v-for="item in domains" :key="item.code" :value="item.code">{{ item.name }}</option>
              </select>
            </label>
            <template v-if="needsTrack && track">
              <span aria-hidden="true" class="scope-divider">/</span>
              <label v-if="tracks.length > 1" class="scope-choice">
                <span>{{ tracks.find(item => item.id === track)?.name }}</span><UiIcon name="down" />
                <select :value="track" aria-label="学习方向" :disabled="locked" @change="chooseTrack(Number(($event.target as HTMLSelectElement).value))">
                  <option v-for="item in tracks" :key="item.id" :value="item.id">{{ item.name }}</option>
                </select>
              </label>
              <span v-else><span class="visually-hidden">学习方向</span>{{ tracks[0].name }}</span>
            </template>
          </div>
          <div v-if="view === 'practice' && track" class="task-tools">
            <span>单选题</span>
            <button class="icon-button" aria-label="重新加载今日题目" title="重新加载今日题目" :disabled="locked" @click="refresh++"><UiIcon name="refresh" /></button>
          </div>
        </div>
        <p v-if="fetchingTracks" class="message" role="status">正在读取学习方向…</p>
        <div v-else-if="needsTrack && !track" class="empty-state">
          <p v-if="trackError" class="error" role="alert">{{ trackError }}</p>
          <p v-else>当前领域暂无学习方向，可以切换其他领域。</p>
          <button class="secondary-button" @click="loadTracks">重新加载学习方向</button>
        </div>
        <DailyPractice v-else-if="view === 'practice'" :key="domain + ':' + track" :track-id="track" :refresh="refresh"
          @date="day = $event" @busy="busy = $event" @navigate="navigate" />
        <ReviewPractice v-else-if="view === 'review'" :key="domain" :domain-code="domain"
          @date="day = $event" @busy="busy = $event" @navigate="navigate" />
        <LearningHistory v-else-if="view === 'history'" :key="domain" :domain-code="domain" @navigate="navigate" />
        <LearningSummary v-else-if="view === 'summary'" :domains="domains" @navigate="navigate" />
        <LearningExport v-else-if="view === 'export'" @busy="busy = $event" />
        <QuestionAdmin v-else-if="view === 'admin' && account?.is_admin" :key="domain + ':' + track"
          :domain-code="domain" :track-id="track" @busy="busy = $event" />
      </template>
    </main>

    <nav class="mobile-nav" aria-label="学习导航">
      <button v-for="item in sections.slice(0, 3)" :key="item.id" :disabled="locked"
        :aria-current="view === item.id ? 'page' : undefined" @click="navigate(item.id)">
        <UiIcon :name="item.id" />{{ 'short' in item && item.short }}
      </button>
      <button aria-haspopup="dialog" :class="{ active: !['practice','review','history'].includes(view) }" @click="openMenu">
        <UiIcon name="more" />更多
      </button>
    </nav>

    <dialog ref="menu" class="account-menu" aria-label="账号与更多功能" @click.self="menu?.close()">
      <div class="menu-body">
        <div class="menu-header"><strong>{{ account?.username }}</strong>
          <button autofocus class="icon-button" aria-label="关闭菜单" @click="menu?.close()"><UiIcon name="close" /></button>
        </div>
        <p class="muted">学习时区 · {{ account?.timezone }}</p>
        <nav class="more-links" aria-label="更多功能">
          <button v-for="item in available.slice(3)" :key="item.id" :disabled="locked"
            :aria-current="view === item.id ? 'page' : undefined" @click="navigate(item.id)">
            <UiIcon :name="item.id" />{{ item.name }}
          </button>
        </nav>
        <details class="service-details">
          <summary>服务状态</summary>
          <p role="status">{{ loading ? '正在检查…' : '上次检查 ' + checkedAt }}</p>
          <template v-if="!loading">
            <p>业务服务{{ healthy ? '已连接' : '未连接' }} · 数据服务{{ ready ? '已就绪' : '未就绪' }}</p>
            <p v-if="connectionError" class="error">{{ connectionError }}</p>
          </template>
          <button class="text-button" :disabled="loading || locked" @click="checkConnection">重新检查</button>
        </details>
        <button class="logout" :disabled="locked" @click="logout">{{ loggingOut ? '正在退出…' : '退出登录' }}</button>
        <p v-if="logoutError" class="error" role="alert">{{ logoutError }}</p>
      </div>
    </dialog>
  </div>
</template>
