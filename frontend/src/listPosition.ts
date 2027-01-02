import { nextTick } from 'vue'

export function rememberListPosition() {
  let previous = { id: 0, index: 0, scroll: 0 }

  function remember(id: number, index: number) {
    previous = { id, index, scroll: window.scrollY }
  }

  async function restore(ids: number[], row: (id: number) => HTMLElement | null, fallback?: HTMLElement, offset = 0) {
    await nextTick()
    // 优先回到原题。复习后它可能已移出队列，此时聚焦相邻行或空状态入口。
    const nearest = Math.max(0, Math.min(previous.index - offset, ids.length - 1))
    const id = ids.includes(previous.id) ? previous.id : ids[nearest]
    const control = row(id) ?? fallback
    if (!control) return
    window.scrollTo(0, previous.scroll)
    control.focus({ preventScroll: true })
    control.scrollIntoView({ block: 'nearest' })
  }
  return { remember, restore }
}

export function locateDetail(key: 'review' | 'attempt', id: number) {
  const params = new URLSearchParams(location.hash.slice(1))
  if (id) params.set(key, String(id))
  else params.delete(key)
  history.replaceState(null, '', '#' + params)
}
