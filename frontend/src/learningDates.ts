import { account } from './session'

export function localToday() {
  return new Intl.DateTimeFormat('en-CA', {
    timeZone: account.value?.timezone ?? 'Asia/Singapore', year: 'numeric', month: '2-digit', day: '2-digit',
  }).format(new Date())
}

export function shiftDay(day: string, offset: number) {
  // 以整日计算日期，不把后端的本地日期转换为浏览器时区。
  return new Date(Date.parse(day) + offset * 86400000).toISOString().slice(0, 10)
}

export function displayDate(day: string, reference = localToday()) {
  const [year, month, date] = day.split('-')
  return (year === reference.slice(0, 4) ? '' : year + '年') + Number(month) + '月' + Number(date) + '日'
}

export function shortDate(day: string) {
  return Number(day.slice(5, 7)) + '/' + Number(day.slice(8))
}
