// 全部股票的两种小图：一排分档柱子 spread()，行业对比的一行横条 stripe()。样式在 css/spread.css。
// 只画传进来的数，不分档、不换算。柱子从零起画，高度只按只数；档的宽窄不画，写成字。

import { el } from './ui.js'
import { fixed } from './figures.js'

const count = n => fixed(n, 0)
/** 念出来的档名：10～20 念成 10 到 20，-5 念成负 5。 */
const aloud = s => String(s).replace(/\s*[～~–]\s*/g, ' 到 ').replace(/(^|\s)[-−](?=\d)/g, '$1负')

/**
 * 分档柱子。
 * bars:  [{ label: '10 以下', n: 161, tone?: 'up' | 'down' | 'flat', cut?: true }, …]  从小到大
 *        tone 只给涨跌幅、净流入这种说涨跌的数；cut：0 的界线在这一根的左边
 * none:  { label: '没有', n: 1721 } | null
 * mark:  { at: 2 | 'none', label: '贵州茅台 23.01 倍' } | null   选的那只在第几根
 * picked: null | 下标 | 'none'      onpick(picked)：再点一次同一根就是取消
 * name:  '市盈率'                   念给读屏听的，不画出来
 * 返回 { root, update({ bars, none, mark, picked, name }) }，没传的那几样不变。
 */
export function spread(options) {
  const s = { bars: [], none: null, mark: null, picked: null, name: '', onpick: null, ...options }
  const row = el('div', { class: 'sp-row', role: 'group' })
  const root = el('div', { class: 'spread' }, row, el('p', { class: 'sp-note' }, '每一档宽窄不一样，柱子只表示这一档有几只股票。'))
  let cols = [], shape = '', here = 0

  const pick = c => {
    if (!c.n && s.picked !== c.key) return          // 一只都没有的，点了也没东西看
    s.picked = s.picked === c.key ? null : c.key
    draw()
    s.onpick?.(s.picked)
  }
  /** 一排里只有一根能用 Tab 走到，其余用方向键。 */
  const stand = (i, focus) => {
    here = Math.max(0, Math.min(cols.length - 1, i))
    cols.forEach((c, k) => { c.node.tabIndex = k === here ? 0 : -1 })
    if (focus) cols[here].node.focus()
  }
  row.addEventListener('keydown', e => {
    if (e.ctrlKey || e.metaKey || e.altKey) return
    const to = { ArrowRight: here + 1, ArrowDown: here + 1, ArrowLeft: here - 1, ArrowUp: here - 1, Home: 0, End: cols.length - 1 }[e.key]
    if (to === undefined) return
    e.preventDefault(); stand(to, true)
  })

  function column(key, label, cls) {
    // ～ 后面可以换行，窄的时候断在这里，不从数字中间断
    const words = String(label).split(/(?<=[～~–])/).flatMap((w, i) => (i ? [el('wbr'), w] : [w]))
    const c = { key, n: 0, bar: el('i', { class: 'sp-bar' }), num: el('span', { class: 'sp-n' }) }
    c.track = el('span', { class: 'sp-track' }, c.bar, c.num)
    c.node = el('button', { type: 'button', class: cls, onclick: () => { stand(cols.indexOf(c)); pick(c) } },
      c.track, el('span', { class: 'sp-label' }, el('span', {}, words)))
    return c
  }

  function draw() {
    const list = s.bars.map((b, i) => ({ ...b, key: i })), all = s.none ? [...list, { ...s.none, key: 'none' }] : list
    // 档名一样就是同一排柱子：节点留着，只改高度。档名变了是另一个数，重新摆，不假装是同一排在变
    const now = JSON.stringify(all.map(b => [b.key, b.label, !!b.cut]))
    if (now !== shape) {
      const held = row.contains(document.activeElement)
      cols = all.map(b => column(b.key, b.label, `sp-col${b.key === 'none' ? ' sp-none' : ''}${b.cut ? ' sp-cut' : ''}`))
      row.replaceChildren(...cols.map(c => c.node))
      row.style.setProperty('--cols', list.length)
      shape = now
      stand(s.picked === null ? 0 : cols.findIndex(c => c.key === s.picked), held)
    }
    const top = Math.max(1, ...all.map(b => b.n))
    row.setAttribute('aria-label', `${s.name ? `${s.name}，` : ''}每一档有几只股票。左右键一档一档走，回车只看这一档`)
    row.classList.toggle('sp-picked', s.picked !== null)
    row.classList.toggle('sp-marked', !!s.mark)
    cols.forEach((c, i) => {
      const b = all[i], mine = s.mark && s.mark.at === c.key, on = s.picked === c.key
      c.n = b.n
      c.bar.style.setProperty('--f', b.n / top)
      c.bar.className = `sp-bar${b.n ? '' : ' sp-zero'}${b.tone ? ` sp-${b.tone}` : ''}`
      c.num.textContent = count(b.n)
      c.node.setAttribute('aria-pressed', on)
      c.node.toggleAttribute('data-empty', !b.n)
      c.node.setAttribute('aria-label', `${s.name} ${aloud(b.label)}，${count(b.n)} 只${mine ? `，${s.mark.label} 在这里` : ''}`.trim())
      c.node.querySelector('.sp-mark')?.remove()
      c.node.classList.toggle('sp-mine', !!mine)
      // 字往左挪的比例等于它在整排里的位置：最左那根往右伸，最右那根往左伸，不会出界
      if (mine) c.track.append(el('span', { class: 'sp-mark', style: `--at:${(i + .5) / cols.length}` }, el('span', {}, s.mark.label)))
    })
  }

  draw()
  return { root, update(next = {}) { for (const k of Object.keys(next)) if (next[k] !== undefined) s[k] = next[k]; draw() } }
}

const mid = list => { const a = [...list].sort((x, y) => x - y), i = a.length >> 1; return a.length % 2 ? a[i] : (a[i - 1] + a[i]) / 2 }

/**
 * 给一组横条定一把共用的尺：rows 是 [{ lo, mid, hi }, …]，返回 { min, max, ticks }，原样传给 stripe() 和 axis()。
 * 都不小于 0 时从 0 起。离大家太远的（超过横条一般长度的 8 倍）不参与定尺，免得别的全挤在一头；它自己画到头，写出真数。
 */
export function ruler(rows) {
  const r = rows.filter(x => [x.lo, x.mid, x.hi].every(Number.isFinite))
  if (!r.length) return { min: 0, max: 1, ticks: [0, 1] }
  const c = mid(r.map(x => x.mid)), far = 8 * mid(r.map(x => x.hi - x.lo)) || Infinity
  const top = Math.max(0, ...r.map(x => x.hi).filter(v => v <= c + far)), low = Math.min(0, ...r.map(x => x.lo).filter(v => v >= c - far))
  const raw = (top - low) / 4 || 1, ten = 10 ** Math.floor(Math.log10(raw)), step = ten * [1, 2, 2.5, 5, 10].find(k => k * ten >= raw * .999)
  const a = Math.floor(low / step + 1e-9), z = Math.max(a + 1, Math.ceil(top / step - 1e-9))
  const ticks = Array.from({ length: z - a + 1 }, (_, i) => +((a + i) * step).toPrecision(12))
  return { min: ticks[0], max: ticks.at(-1), ticks }
}

const place = (v, min, max) => Math.min(1, Math.max(0, (v - min) / (max - min))) * 100

/** 横条上面的那把尺。f：数 → 字。 */
export function axis({ min, max, ticks, f = String }) {
  return el('div', { class: 'st-axis', 'aria-hidden': 'true' }, ticks.map((t, i) =>
    el('span', { class: i ? (i === ticks.length - 1 ? 'st-last' : '') : 'st-first', style: `left:${place(t, min, max)}%` }, f(t))))
}

/**
 * 一行里的横条：中间一半的股票从 lo 到 hi，竖线是正中间那只。min、max 是整把尺的两头，别的行用同一把。
 * 超出尺子的画到头、收成箭头，旁边写出真数。ticks 给了就画浅刻度线；f：数 → 字，写真数和念给读屏听用。
 */
export function stripe({ lo, mid, hi, min, max, ticks = [], f = v => String(+v.toFixed(2)) }) {
  if (![lo, mid, hi].every(Number.isFinite)) return el('div', { class: 'stripe st-empty' }, '没有数')
  const at = v => place(v, min, max), l = at(lo), h = at(hi), under = lo < min, over = hi > max
  // 窄的时候只写两头的真数，免得字把横条盖住；所以同一行里要另写正中间的数
  const out = [(mid > max || mid < min) && el('span', { class: 'st-far-mid' }, `正中间 ${f(mid)}，`), under && `从 ${f(lo)}`, under && over && ' ', over && `到 ${f(hi)}`].filter(Boolean)
  return el('div', { class: 'stripe', role: 'img', 'aria-label': `中间一半的股票在 ${f(lo)} 到 ${f(hi)}，正中间那只 ${f(mid)}` },
    ticks.map(t => el('i', { class: t === 0 ? 'st-tick st-zero' : 'st-tick', style: `left:${at(t)}%` })),
    el('i', { class: `st-box${under ? ' st-under' : ''}${over ? ' st-over' : ''}`, style: `left:${l}%;width:${h - l}%` }),
    mid >= min && mid <= max && el('i', { class: 'st-mid', style: `left:${at(mid)}%` }),
    out.length > 0 && el('span', { class: `st-far${over ? '' : ' st-left'}` }, out))
}
