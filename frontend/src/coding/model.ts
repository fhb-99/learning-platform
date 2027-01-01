import { api } from '../session'

export type TaskMode = 'implementation' | 'feature' | 'bugfix'
export const modeLabel = { implementation: '代码实现', feature: '需求开发', bugfix: '缺陷修复' }
export type Round = {
  assignment_id: number; round_no: number; version: number
  status: 'active' | 'completed' | 'stopped'
}
export type Task = {
  task: string; title: string; mode: TaskMode; difficulty: number; minutes: number
  module: string; topics: string[]; prerequisites: string[]; study_days: string[]
  task_version_id: number; version: number; status: 'available' | 'active' | 'completed' | 'locked'
  assignment_id: number | null; round_no: number; reason: string; rounds: Round[]; can_repeat: boolean
}
export type Directory = {
  editor: boolean; project: { code: string; name: string; scenario: string } | null
  tasks: Task[]; next_task: string | null; empty_reason: string | null
}
export type Files = Record<string, string>
export type TaskPackage = Task & {
  editor: boolean; statement: string
  requirements: { code: string; title: string; description: string }[]
  example: { input: string; expected: string }; editable_paths: string[]; files: Files
}
export type Summary = Round & {
  task: string; task_version_id: number; reason: string; source: string
  completed_at: string | null; draft_revision: number
  latest_run_id: number | null; latest_submission_id: number | null
  first_status: 'none' | 'pending' | 'settled'; first_verdict: Verdict | null; effective_attempts: number
}
export const questions = [
  ['cause', '根因', '哪种状态变化造成了异常？'],
  ['scope', '影响范围', '哪些输入或调用者会受到影响？'],
  ['changes', '修改内容', '改动了哪些逻辑，保留了哪些行为？'],
  ['evidence', '验证依据', '哪条断言能在原版发现问题，并在修复版通过？'],
  ['limitations', '未覆盖环境', '还有哪些场景未验证？'],
] as const
export type Explanation = Partial<Record<typeof questions[number][0], string>>
export type Evidence = {
  reproduction?: { input?: string; first_difference?: {
    read?: number; location?: number; expected?: number[]; actual?: number[]
  } }
  explanation?: Explanation
}
export type Material = { files: Files; evidence: Evidence | null }
export type Draft = Material & {
  assignment_id: number; task_version_id: number; revision: number; content_hash: string; saved_at: string
}
export type Snapshot = Material & {
  assignment_id: number; task_version_id: number; submission_id: number
  draft_revision: number; content_hash: string; accepted_at: string
}
export type Verdict = 'passed' | 'failed' | 'compile_error' | 'runtime_error' | 'resource_limit'
export type Result = {
  assignment_id: number; task: string; task_version_id: number; version: number
  snapshot_id: number; draft_revision: number; content_hash: string
  kind: 'run' | 'submission'; run_id: number | null; submission_id: number | null
  sequence_no: number | null; batch_no: number; status: 'queued' | 'running' | 'finished' | 'interrupted'
  accepted_at: string; local_date: string; queue_seconds: number | null; execution_seconds: number | null
  verdict: Verdict | null; diagnostic: string; compiler_message?: string | null
  public_example?: { input: string; expected: string; actual: string } | null
  location: { file: string; line: number; column: number } | null
  checks: { code: string; outcome: 'passed' | 'failed' | 'not_run'; diagnostic: string; ms: number | null }[]
}
export const verdictName = {
  passed: '通过', failed: '未通过', compile_error: '编译失败',
  runtime_error: '运行异常', resource_limit: '超出资源限制',
}
export function resultName(row: Result) {
  if (row.verdict) return verdictName[row.verdict]
  return row.status === 'interrupted' ? '评测中断' : row.status === 'running' ? '评测中' : '排队中'
}
export const isPending = (r: Result) => r.status === 'queued' || r.status === 'running'
export const fileName = (path: string) => path.split('/').at(-1) ?? path
export const displayTime = (raw: string) => new Date(/[zZ]|[+-]\d\d:\d\d$/.test(raw) ? raw : raw + 'Z')
  .toLocaleString('zh-CN', {month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false})

export function coding<T>(path: string, body?: object, method = 'POST') {
  return api<T>('/coding' + path, body ? { method, body: JSON.stringify(body) } : {})
}

// 输入框保留尚未打完的逗号或负号，提交时才解析，避免数字被改写或缺失。
export type EvidenceForm = Record<'input' | 'read' | 'location' | 'expected' | 'actual' | keyof Explanation, string>
export function formOf(value: Evidence | null): EvidenceForm {
  const exp = value?.explanation
  const d = value?.reproduction?.first_difference
  const list = (n?: number[]) => n ? n.join(', ') || '[]' : ''
  return {
    input: value?.reproduction?.input ?? '', read: d?.read?.toString() ?? '',
    location: d?.location?.toString() ?? '', expected: list(d?.expected), actual: list(d?.actual),
    cause: exp?.cause ?? '', scope: exp?.scope ?? '', changes: exp?.changes ?? '',
    evidence: exp?.evidence ?? '', limitations: exp?.limitations ?? '',
  }
}

export function parseEvidence(form: EvidenceForm): Evidence | null {
  const number = (text: string) => {
    if (!/^-?\d+$/.test(text.trim()) || !Number.isSafeInteger(Number(text))) throw new Error('查询次数、通道和帧号须为整数，多个帧号用逗号分开。')
    return Number(text)
  }
  const list = (raw: string) => raw.trim() === '[]' ? [] : raw.trim().split(/\s*[,，、]\s*|\s+/).map(number)
  const difference = {
    ...(form.read.trim() && {read: number(form.read)}),
    ...(form.location.trim() && {location: number(form.location)}),
    ...(form.expected.trim() && {expected: list(form.expected)}),
    ...(form.actual.trim() && {actual: list(form.actual)}),
  }
  const reproduction = {
    ...(form.input && {input: form.input}),
    ...(Object.keys(difference).length && { first_difference: difference }),
  }
  const explanation: Explanation = {}
  for (const [key] of questions) if (form[key]) explanation[key] = form[key]
  return Object.keys(explanation).length || Object.keys(reproduction).length
    ? { ...(Object.keys(reproduction).length && { reproduction }), ...(Object.keys(explanation).length && { explanation }) } : null
}

export function sameMaterial(a: Material, b: Material) {
  const names = Object.keys(a.files)
  return names.length === Object.keys(b.files).length && names.every(key => a.files[key] === b.files[key])
    && JSON.stringify(formOf(a.evidence)) === JSON.stringify(formOf(b.evidence))
}
