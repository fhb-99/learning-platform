<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { account, api, ApiError, errorMessage, sessionNotice, type Account } from './session'
import UiIcon from './UiIcon.vue'

const registering = ref(false)
const username = ref('')
const secrets = ref({ password: '', confirmation: '' })
const visible = ref({ password: false, confirmation: false })
const passwordFields = computed(() => registering.value ? ['password', 'confirmation'] as const : ['password'] as const)
const busy = ref(false)
const error = ref('')
const field = ref('')
const submitButton = ref<HTMLButtonElement>()
const passwordLabel = (key: string) => key === 'password' ? '密码' : '确认密码'
watch(registering, () => { document.title = (registering.value ? '创建账号' : '登录') + ' · 知识练习' }, { immediate: true })

function clearError() {
  field.value = ''
  error.value = ''
}
function switchMode() {
  registering.value = !registering.value
  secrets.value = { password: '', confirmation: '' }
  visible.value = { password: false, confirmation: false }
  clearError()
  sessionNotice.value = ''
  nextTick(() => document.getElementById('auth-username')?.focus())
}

function showError(message: string, key = '') {
  error.value = message
  field.value = key
  nextTick(() => {
    const target = key ? document.getElementById('auth-' + key) : submitButton.value
    target?.focus()
  })
}

async function authenticate() {
  if (busy.value) return
  clearError()
  if (!/^[a-z][a-z0-9_]{2,31}$/.test(username.value)) {
    return showError('用户名需为 3–32 位，以小写字母开头，只能包含小写字母、数字和下划线。', 'username')
  }
  const { password, confirmation } = secrets.value
  if (Array.from(password).length < 10 || Array.from(password).length > 128) {
    return showError('请输入 10–128 个字符的密码。', 'password')
  }
  if (registering.value && password !== confirmation) return showError('两次输入的密码不一致，请重新确认。', 'confirmation')
  busy.value = true
  try {
    const mode = registering.value ? 'register' : 'login'
    const user = await api<Account>('/auth/' + mode, {
      method: 'POST', body: JSON.stringify({ username: username.value, password }),
    })
    secrets.value = { password: '', confirmation: '' }
    sessionNotice.value = ''
    account.value = user
  } catch (cause) {
    const duplicate = registering.value && cause instanceof ApiError && cause.status === 409
    showError(errorMessage(cause), duplicate ? 'username' : '')
  } finally { busy.value = false }
}
</script>

<template>
  <main class="auth-page">
    <div class="brand"><UiIcon name="book" />知识练习</div>
    <h1>{{ registering ? '创建账号' : '登录' }}</h1>
    <p v-if="sessionNotice" class="auth-notice" role="status">{{ sessionNotice }}</p>
    <form :key="String(registering)" class="auth-form" :aria-busy="busy" novalidate @submit.prevent="authenticate" @input="clearError">
      <div>
        <label for="auth-username">用户名</label>
        <input id="auth-username" v-model="username" name="username" autocomplete="username" autocapitalize="none"
          :spellcheck="false" required pattern="[a-z][a-z0-9_]{2,31}" minlength="3" maxlength="32" :disabled="busy"
          :aria-invalid="field === 'username'" :aria-describedby="field === 'username' ? 'auth-error' : registering ? 'username-help' : undefined"
          placeholder="输入用户名" />
        <p v-if="field === 'username'" id="auth-error" class="error" role="alert">{{ error }}</p>
        <p v-else-if="registering" id="username-help" class="hint">3–32 位小写字母、数字或下划线，以字母开头。</p>
      </div>
      <div v-for="key in passwordFields" :key="key">
        <label :for="'auth-' + key">{{ passwordLabel(key) }}</label>
        <div class="password-field">
          <input :id="'auth-' + key" v-model="secrets[key]" :name="key" :type="visible[key] ? 'text' : 'password'"
            :autocomplete="registering ? 'new-password' : 'current-password'" autocapitalize="none" :spellcheck="false"
            required minlength="10" :disabled="busy" :aria-invalid="field === key"
            :aria-describedby="field === key ? 'auth-error' : registering && key === 'password' ? 'password-help' : undefined"
            :placeholder="key === 'password' ? '输入密码' : '再次输入密码'" />
          <button type="button" class="icon-button" :aria-label="(visible[key] ? '隐藏' : '显示') + passwordLabel(key)"
            :aria-controls="'auth-' + key" :disabled="busy" @click="visible[key] = !visible[key]">
            <UiIcon :name="visible[key] ? 'hide' : 'show'" />
          </button>
        </div>
        <p v-if="field === key" id="auth-error" class="error" role="alert">{{ error }}</p>
        <p v-else-if="registering && key === 'password'" id="password-help" class="hint">密码长度为 10–128 个字符。</p>
      </div>
      <p v-if="error && !field" id="auth-error" class="error" role="alert">{{ error }}</p>
      <button ref="submitButton" class="primary-button" :disabled="busy" :aria-describedby="error && !field ? 'auth-error' : undefined">
        {{ registering ? busy ? '正在创建…' : '创建账号' : busy ? '正在登录…' : '登录' }}
      </button>
    </form>
    <p class="auth-switch">{{ registering ? '已有账号？' : '还没有账号？' }}
      <button class="text-button" :disabled="busy" @click="switchMode">{{ registering ? '返回登录' : '注册账号' }}</button>
    </p>
  </main>
</template>

<style scoped>
.auth-page { width: min(380px, 100% - 40px); margin-inline: auto; padding: max(48px, 14svh) 0 calc(32px + env(safe-area-inset-bottom)); }
.brand { margin-bottom: 36px; }
.auth-notice { margin-top: 16px; color: var(--error); font-size: var(--label); }
.auth-form { display: grid; gap: 20px; margin-top: 24px; }
.auth-form label { display: block; margin: 0 0 6px; font-size: var(--control-text); font-weight: 500; }
.auth-form input { width: 100%; height: 48px; }
.auth-form input:focus { border-color: var(--accent); }
.password-field { position: relative; }
.password-field input { padding-right: 52px; }
.password-field button { position: absolute; right: 2px; top: 2px; }
.password-field button:focus-visible { outline-offset: -4px; }
.hint { color: var(--muted); font-size: var(--small); margin-top: 6px; }
.auth-form > div .error { margin-top: 6px; }
.auth-form .primary-button { min-height: 48px; margin-top: 4px; }
.auth-switch { text-align: center; color: var(--muted); font-size: var(--label); margin-top: 12px; }
@media (max-width: 700px), (max-height: 720px) {
  .auth-page { padding-top: calc(32px + env(safe-area-inset-top)); }
  .brand { margin-bottom: 24px; }
  .auth-form { gap: 16px; margin-top: 20px; }
}
</style>
