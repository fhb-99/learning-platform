import { computed, onBeforeUnmount, ref, shallowRef } from 'vue'
import { ApiError, errorMessage } from '../session'
import { coding, isPending, type Draft, type Result, type Summary } from './model'

type Ticket = { path: string; body: object }
type Save = () => Promise<Draft | undefined>

export function useReports(initial: Summary, save: Save, checkRemote: Save) {
  const path = `/assignments/${initial.assignment_id}`
  const summary = shallowRef(initial)
  const history = shallowRef<Result[]>([])
  const run = shallowRef<Result>()
  const choice = shallowRef<Result>()
  const current = computed(() => {
    const row = choice.value
    if (row?.kind === 'submission') {
      return history.value.find(item => item.submission_id === row.submission_id) ?? row
    }
    if (row && run.value?.snapshot_id !== row.snapshot_id) return row
    const last = history.value.at(-1)
    if (!last || row || (run.value && run.value.snapshot_id > last.snapshot_id)) return run.value
    return last
  })
  const busy = ref(false)
  const error = ref('')
  const lookupError = ref('')
  const pendingRequest = shallowRef<Ticket>()
  let timer: number | undefined
  let serial = 0
  let alive = true

  // 按受理次序选择最新报告。详情中的旧记录保持选中，晚到的结果只能更新自身。
  async function refresh() {
    const token = ++serial
    window.clearTimeout(timer)
    try {
      // 先查历史，再读取汇总。两次查询之间结算的作业在前者仍为待定，必会再轮询。
      const rows = await coding<{items: Result[]}>(path + '/submissions')
      if (token !== serial) return
      const status = await coding<Summary>(path)
      if (token !== serial) return
      const preview = status.latest_run_id ? await coding<Result>('/runs/' + status.latest_run_id) : undefined
      if (token !== serial) return
      summary.value = status
      history.value = rows.items
      run.value = preview
      lookupError.value = ''
      const waiting = rows.items.some(isPending) || (preview && isPending(preview))
      const added = status.latest_submission_id !== (rows.items.at(-1)?.submission_id ?? null)
      if (waiting || added) timer = window.setTimeout(refresh, 1350)
    } catch (cause) {
      if (token !== serial) return
      lookupError.value = errorMessage(cause)
      if (!(cause instanceof ApiError) || cause.status >= 500) timer = window.setTimeout(refresh, 4500)
    }
  }

  async function send(ticket: Ticket) {
    error.value = ''
    try {
      const result = await coding<Result>(ticket.path, ticket.body)
      if (!alive) return
      pendingRequest.value = undefined
      choice.value = undefined
      if (result.kind === 'run') run.value = result
      else history.value = [...history.value.filter(row => row.submission_id !== result.submission_id), result]
        .sort((a, b) => a.sequence_no! - b.sequence_no!)
      void refresh()
    } catch (cause) {
      if (!alive) return
      error.value = errorMessage(cause)
      // 不明确是否已受理时保留同一请求标识与完整快照。重试绝不能取新的编辑内容。
      if (!(cause instanceof ApiError) || cause.status >= 500) {
        pendingRequest.value = ticket
      } else pendingRequest.value = undefined
      if (cause instanceof ApiError && cause.status === 409) void checkRemote()
      void refresh()
    }
  }

  async function evaluate(kind: Result['kind']) {
    if (busy.value || pendingRequest.value) return
    busy.value = true
    error.value = ''
    try {
      const draft = await save()
      if (!draft || !alive) return
      await send({ path: path + (kind === 'run' ? '/runs' : '/submissions'), body: {
        task_version_id: draft.task_version_id, draft_revision: draft.revision,
        files: draft.files, evidence: draft.evidence, idempotency_key: crypto.randomUUID(),
      } })
    } finally { busy.value = false }
  }

  async function retry(row?: Result) {
    if (busy.value) return
    const ticket = row?.submission_id ? {path: `/submissions/${row.submission_id}/retry`, body: {}}
      : pendingRequest.value
    if (!ticket) return
    busy.value = true
    try { await send(ticket) }
    finally { busy.value = false }
  }

  void refresh()
  onBeforeUnmount(() => {
    alive = false
    serial++
    window.clearTimeout(timer)
    pendingRequest.value = undefined
  })
  return { summary, history, current, choice, run, error, lookupError, busy, pendingRequest, evaluate, retry, refresh }
}
