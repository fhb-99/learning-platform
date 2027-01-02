import { shallowRef, watch } from 'vue'

export type Account = { username: string; timezone: string; csrf_token: string; is_admin: boolean }
export const account = shallowRef<Account | null>(null)
export const sessionNotice = shallowRef('')

// 仅在当前页面的同一登录会话中复用。登出、失效或重新登录时立即丢弃。
export const answerDrafts = new Map<string, { answer: string; pendingKey?: string }>()
watch(account, (_next, previous) => {
  answerDrafts.clear()
  // 主动退出或失效后，新会话不应继承旧账号的详情定位。
  if (previous) history.replaceState(null, '', location.pathname + location.search)
}, { flush: 'sync' })

export class ApiError extends Error {
  constructor(message: string, readonly status: number) { super(message) }
}

async function request(path: string, options: RequestInit, timeout: number): Promise<Response> {
  const requestAccount = account.value
  const response = await fetch(`/api/v1${path}`, {
    ...options, credentials: 'same-origin', signal: AbortSignal.timeout(timeout),
    headers: {
      'Content-Type': 'application/json', 'X-Requested-With': 'learning-platform',
      ...(requestAccount ? { 'X-CSRF-Token': requestAccount.csrf_token } : {}),
    },
  })
  // 只让当前会话的失效响应退出登录，避免旧请求影响后来登录的账号。
  if (response.status === 401 && requestAccount && account.value === requestAccount) {
    sessionNotice.value = '登录状态已失效，请重新登录。'
    account.value = null
  }
  if (!response.ok) {
    // 代理可能返回非 JSON 错误页，不能因此丢失已经明确的 HTTP 状态。
    const data = await response.json().catch(() => null)
    const fallback = response.status === 409 ? '数据已变化，请重新加载。'
      : response.status >= 500 ? '服务暂时不可用，请稍后重试。' : '请求未通过校验，请检查后重试。'
    throw new ApiError(typeof data?.detail === 'string' ? data.detail : fallback, response.status)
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
  if (!response.headers.get('Content-Type')?.includes('application/zip')) {
    throw new ApiError('没有收到 ZIP 文件，请稍后重新下载。', 502)
  }
  return response.blob()
}

export function errorMessage(cause: unknown) {
  return cause instanceof ApiError ? cause.message : '连接失败或超时，请重试。'
}
