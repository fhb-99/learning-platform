import { computed, onBeforeUnmount, ref, shallowRef, watch, type Ref } from 'vue'
import { ApiError, errorMessage } from '../session'
import { coding, formOf, parseEvidence, sameMaterial, type Draft, type Material } from './model'

export type Restore = { source: 'starter' | 'previous' } | { source: 'submission'; submission_id: number }

export function useDraft(initial: Draft, writable: Ref<boolean>) {
  const saved = shallowRef(initial)
  const files = ref({ ...initial.files })
  const form = ref(formOf(initial.evidence))
  const conflict = shallowRef<Draft>()
  const failure = ref('')
  // 写请求丢失回执时，撤销回旧内容也不能推断服务端仍是该版本。
  const uncertain = ref(false)
  const saving = ref(false)
  const restoring = ref(false)
  const offline = ref(!navigator.onLine)
  const generation = ref(0)
  const base = `/assignments/${initial.assignment_id}/draft`
  const version = { task_version_id: initial.task_version_id }
  let timer: number | undefined
  let alive = true
  let queue = Promise.resolve()

  function snapshot(): Material {
    return { files: { ...files.value }, evidence: parseEvidence(form.value) }
  }
  const dirty = computed(() => {
    try { return !sameMaterial(snapshot(), saved.value) }
    catch { return true }
  })
  const state = computed(() => conflict.value ? '版本冲突' : saving.value ? '保存中'
    : failure.value || uncertain.value ? '保存失败' : dirty.value ? '有未保存更改' : '已保存')
  const mustStay = computed(() => dirty.value || uncertain.value || saving.value || restoring.value || !!conflict.value)

  function schedule() {
    window.clearTimeout(timer)
    if (alive && dirty.value && writable.value && !offline.value && !conflict.value && !restoring.value) {
      timer = window.setTimeout(() => { void save() }, 2300)
    }
  }
  watch([files, form], () => {
    if (!uncertain.value) failure.value = ''
    schedule()
  }, { deep: true })
  watch(dirty, changed => { if (changed) schedule() })

  function replace(draft: Draft) {
    saved.value = draft
    files.value = { ...draft.files }
    form.value = formOf(draft.evidence)
    generation.value++
    conflict.value = undefined
    uncertain.value = false
    failure.value = ''
  }

  function validate(next: Draft) {
    if (next.assignment_id !== initial.assignment_id || next.task_version_id !== initial.task_version_id) {
      throw new Error('任务或版本不一致，请保留本地内容并重新进入。')
    }
    return next
  }
  function localError(cause: unknown) {
    return cause instanceof Error && !(cause instanceof TypeError || cause instanceof DOMException)
      ? cause.message : errorMessage(cause)
  }

  // 所有写入串行执行。保存成功只推进服务端基线，不能用迟到的响应覆盖新输入。
  function serial(work: () => Promise<Draft | undefined>) {
    window.clearTimeout(timer)
    const job = queue.then(async () => {
      if (!alive || !writable.value || conflict.value) return
      if (offline.value) {
        failure.value = '网络已断开，恢复连接后请重试。'
        return
      }
      saving.value = true
      failure.value = ''
      try { return await work() }
      catch (e) {
        if (!alive) return
        failure.value = localError(e)
        return
      } finally { saving.value = false }
    })
    queue = job.then(() => {})
    return job
  }

  async function verify(material: Material) {
    const remote = validate(await coding<Draft>(base))
    if (!alive) return false
    uncertain.value = false
    if (remote.revision === saved.value.revision) return true
    if (remote.revision > saved.value.revision && sameMaterial(material, remote)) {
      saved.value = remote
      return true
    }
    conflict.value = remote
    window.clearTimeout(timer)
    return false
  }

  function checkRemote() {
    return serial(async () => await verify(snapshot()) ? saved.value : undefined)
  }
  async function write(material: Material, restore?: Restore) {
    if (!restore && (uncertain.value || sameMaterial(material, saved.value))) {
      // 即使本页没改过，也可能有其他标签页更新。运行前必须核对修订。
      if (!await verify(material)) return
      if (sameMaterial(material, saved.value)) return saved.value
    }
    const current = saved.value
    const common = { ...version, base_revision: current.revision }
    try {
      const response = restore ? await coding<Draft>(base + '/restore', { ...common, ...restore })
        : await coding<Draft>(base, { ...common, ...material }, 'PUT')
      if (!alive) return
      const next = validate(response)
      if (next.revision <= current.revision || (!restore && !sameMaterial(material, next))) {
        throw new Error('保存回执与发送内容不一致，请重新核对。')
      }
      if (restore) replace(next)
      else saved.value = next
      return next
    } catch (e) {
      if (!alive) return
      if (!(e instanceof ApiError) || e.status >= 500) uncertain.value = true
      if (e instanceof ApiError && e.status === 409) {
        uncertain.value = true
        if (!await verify(material)) return
        if (!restore && current !== saved.value) return saved.value
      }
      throw e
    }
  }

  function save() {
    try {
      const frozen = snapshot()
      return serial(() => write(frozen))
    } catch (e) {
      failure.value = localError(e)
      return Promise.resolve(undefined)
    }
  }

  async function restore(from: Restore) {
    if (restoring.value || conflict.value || !writable.value) return
    restoring.value = true
    try {
      const frozen = snapshot()
      return await serial(async () => {
        if (!await write(frozen) || !alive) return
        return write(frozen, from)
      })
    } catch (e) { failure.value = localError(e) }
    finally { restoring.value = false }
  }

  function resolve(keepLocal: boolean) {
    const other = conflict.value
    if (!other) return
    if (!keepLocal) return replace(other)
    saved.value = other
    conflict.value = undefined
    return save()
  }

  function connection() {
    offline.value = !navigator.onLine
    if (!offline.value && (dirty.value || uncertain.value) && !conflict.value) void save()
  }
  function warn(event: BeforeUnloadEvent) {
    if (!mustStay.value) return
    event.preventDefault()
    event.returnValue = true
  }
  window.addEventListener('offline', connection)
  window.addEventListener('online', connection)
  window.addEventListener('beforeunload', warn)
  onBeforeUnmount(() => {
    alive = false
    window.clearTimeout(timer)
    window.removeEventListener('offline', connection)
    window.removeEventListener('online', connection)
    window.removeEventListener('beforeunload', warn)
  })
  return { files, form, saved, conflict, failure, saving, restoring, offline, generation, state, dirty,
    mustStay, save, restore, resolve, snapshot, checkRemote }
}
