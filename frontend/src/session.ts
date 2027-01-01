import { shallowRef } from 'vue'

export type Account = { username: string; timezone: string; csrf_token: string; is_admin: boolean }
export const account = shallowRef<Account | null>(null)
export const sessionNotice = shallowRef('')

// 只通知其他标签页重新核对身份，不通过浏览器存储或广播传送源码与令牌。
const sessions = typeof BroadcastChannel === 'function' ? new BroadcastChannel('learning-session') : null
export function notifySessionChanged() {
  sessions?.postMessage('changed')
}

export function clearSession(message = '') {
  sessionNotice.value = message
  const route = new URLSearchParams(location.hash.slice(1))
  if (route.get('view') === 'coding') history.replaceState(null, '', '#view=coding')
  account.value = null
}

if (sessions) sessions.onmessage = () => {
  if (account.value) clearSession('其他标签页的登录状态已改变，请重新登录。')
}

export class ApiError extends Error {
  constructor(message: string, readonly status: number) { super(message) }
}

async function request(path: string, options: RequestInit, timeout: number): Promise<Response> {
  const requestAccount = account.value
  const isCoding = path.startsWith('/coding/')
  const response = await fetch(`/api/v1${path}`, {
    ...options, credentials: 'same-origin', signal: AbortSignal.timeout(timeout),
    headers: {
      'Content-Type': 'application/json', 'X-Requested-With': 'learning-platform',
      ...(requestAccount ? { 'X-CSRF-Token': requestAccount.csrf_token } : {}),
      ...(requestAccount && isCoding ? { 'X-Coding-User': requestAccount.username } : {}),
    },
  })
  // 只让当前会话的失效响应退出登录，避免旧请求影响后来登录的账号。
  if ((response.status === 401 || (isCoding && response.status === 403)) && requestAccount && account.value === requestAccount) {
    clearSession('登录状态已失效或账号已切换，请重新登录。')
  }
  if (isCoding && requestAccount !== account.value) throw new ApiError('登录状态已改变', 401)
  if (!response.ok) {
    const data = await response.json()
    throw new ApiError(typeof data?.detail === 'string' ? data.detail : '请求未通过校验，请检查填写内容。', response.status)
  }
  return response
}

export async function api<T>(path: string, options: RequestInit = {}, timeout = 12000): Promise<T> {
  const response = await request(path, options, timeout)
  return (response.status === 204 ? null : await response.json()) as T
}

export async function exportLearningData(start: string, end: string, includeAnswers: boolean) {
  const response = await request('/exports', {
    method: 'POST',
    body: JSON.stringify({ start_date: start, end_date: end, include_answers: includeAnswers }),
  }, 60000)
  return response.blob()
}

export function errorMessage(cause: unknown) {
  return cause instanceof ApiError ? cause.message : '连接失败或超时，请重试。'
}
