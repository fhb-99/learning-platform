export type DailyCounts = { date: string; daily_attempts: number; review_attempts: number }
type Period = { start: string; end: string; daily: number; review: number }

export function buildTrend(days: DailyCounts[]) {
  const mode = days.length <= 31 ? 'day' : days.length <= 98 ? 'week' : 'month'
  const periods: Period[] = []
  // 后端已补齐逐日序列。长区间只相加原始次数，首尾不满一周或一月时保留实际边界。
  days.forEach((day, index) => {
    let current = periods.at(-1)
    const startsNew = mode === 'day' || (mode === 'week' ? index % 7 === 0 : current?.start.slice(0, 7) !== day.date.slice(0, 7))
    if (!current || startsNew) {
      current = { start: day.date, end: day.date, daily: 0, review: 0 }
      periods.push(current)
    }
    current.end = day.date
    current.daily += day.daily_attempts
    current.review += day.review_attempts
  })
  return { mode, periods }
}
