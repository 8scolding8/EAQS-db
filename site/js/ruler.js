// 覆盖尺（设计简报的招牌元素）：一条轨道从「来源能回溯到的那天」画到「数据截止日」，
// 库里现有的那一段冰蓝实心，其余是淡墨斜纹（库里还没有）。第一眼就看出「来源有多久的历史，库里只有哪一段」。
import { el, day } from './ui.js'

/** 8 位日期、6 位月份、2026Q3 → 当天 0 点的毫秒数（只用来比例尺）。 */
export function stamp(v) {
  if (!v) return null
  const s = String(v)
  let m
  if ((m = /^(\d{4})(\d{2})(\d{2})$/.exec(s))) return Date.UTC(+m[1], +m[2] - 1, +m[3])
  if ((m = /^(\d{4})(\d{2})$/.exec(s))) return Date.UTC(+m[1], +m[2] - 1, 1)
  if ((m = /^(\d{4})Q([1-4])$/.exec(s))) return Date.UTC(+m[1], (+m[2] - 1) * 3, 1)
  return null
}

/**
 * @param {{start?: string, first?: string, last?: string, end?: string, kind?: string}} span
 *   start 来源能回溯到哪天（登记的起点）；first、last 库里现有的起止；end 数据截止日（轨道的右端）
 * @param {'mini'|'big'} size
 */
export function ruler({ start, first, last, end }, size = 'mini') {
  const a = stamp(start) ?? stamp(first)
  const z = Math.max(stamp(end) ?? 0, stamp(last) ?? 0) || null
  const f = stamp(first), l = stamp(last)
  const box = el('div', { class: `ruler ${size}` })
  if (!a || !z || z <= a) {
    box.append(el('div', { class: 'track' }, f && l ? el('span', { class: 'have', style: 'right:0;width:100%' }) : null))
  } else {
    const pct = t => Math.max(0, Math.min(100, (t - a) / (z - a) * 100))
    const track = el('div', { class: 'track' })
    if (f && l) {
      const left = pct(f), width = Math.max(pct(l) - left, 0)
      track.append(el('span', { class: 'have', style: `right:${Math.max(0, 100 - left - width).toFixed(3)}%;width:max(4px, ${width.toFixed(3)}%)` }))
    }
    box.append(track)
  }
  if (!stamp(start) && f) box.classList.add('nostart')  // 来源起点没登记：轨道左端虚线
  const label = !f ? '库里没有数据'
    : `库里现有 ${day(first)} 至 ${day(last)}` + (stamp(start) ? `，来源可回溯到 ${day(start)}` : '，来源起点未登记')
  box.setAttribute('role', 'img')
  box.setAttribute('aria-label', label)
  box.title = label
  if (size === 'big') {
    box.append(el('div', { class: 'ends' },
      el('span', {}, stamp(start) ? day(start) : '起点未登记'),
      el('span', {}, day(end ?? last))))
  }
  return box
}
