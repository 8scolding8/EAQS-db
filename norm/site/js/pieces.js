// 几页共用的画法：一行数、走势小线、大数字、每天的数、很长的历史。
// 数怎么写、怎么比都在 figures.js；这里只管画。颜色全部用 css 里的令牌。
import { el, svg, append, icon, announce } from './ui.js'
import { scale, versus, against, diff, say, short, when, brief, weekday, tone, signed, written, isReport, streak, lasting, paint, LOST, fixed, asGiven, sumUp, asWhole, most, rhythm, EVERY, holes, timeOf } from './figures.js'
import { perStock, spans } from './finder.js'
import { itemHref, manyHref, tableHref } from './state.js'
import { eventHref } from './take.js'
import { sourceOf } from './model.js'

const still = matchMedia('(prefers-reduced-motion: reduce)')
/** 这一块刚换过内容：淡入 180 毫秒，不挪位置。只给人点出来的变化和刚读到的数用，打字时不用。 */
export const fade = node => { if (!still.matches) node?.animate?.([{ opacity: .1 }, { opacity: 1 }], { duration: 180, easing: 'ease-out' }) }

// ---------------------------------------------------------------- 荧光笔、悬停说明

/** 名字里和搜索词对上的字涂上荧光笔。 */
export function marked(text, words = []) {
  const out = []
  let i = 0
  for (const [a, b] of spans(text, words)) { out.push(text.slice(i, a), el('mark', {}, text.slice(a, b))); i = b }
  return [...out, text.slice(i)]
}

const hints = new WeakMap()
/** 鼠标停在这个节点上时要说的几句（hint.js 显示）。make 到要显示时才算。 */
export const hint = (node, make) => { hints.set(node, make); node.dataset.hint = ''; return node }   // hint.js 照这个标记认：不是一行数的（首页那张小表的格子）也停得出来
export const hintOf = node => hints.get(node)?.() ?? null

// ---------------------------------------------------------------- 走势小线

const place = (v, lo, hi, top, bottom) => (hi === lo ? (top + bottom) / 2 : bottom - (v - lo) / (hi - lo) * (bottom - top))

/** 连成线，空了一大段的地方断开。pts 是 [[横, 纵], …]，cut 是从哪几个点重新起笔（figures.js 的 holes）。fill 是线下面那块淡色。 */
function strokes(pts, cut) {
  const runs = []
  pts.forEach((p, i) => { if (!i || cut.has(i)) runs.push([]); runs.at(-1).push(p) })
  const at = r => r.map(p => p.join(' ')).join('L')
  return { ln: runs.map(r => `M${at(r)}${r.length > 1 ? '' : 'h.01'}`).join(''), fill: runs.map(r => `M${r[0][0]} 100L${at(r)}L${r.at(-1)[0]} 100Z`).join('') }
}
const cuts = l => new Set(holes(l.map(x => x[0])))

/** 一行里的走势：最近二十来期，末端一个点。只看样子，不标数。bars：财报是从年初累计的数，画成从零起的小柱子（连成线会像在大起大落）。 */
export function spark(series, dir = 0, bars = false) {
  const l = series.slice(-24)
  if (l.length < 2) return null
  if (bars && l.every(x => x[1] >= 0)) {
    const top = Math.max(...l.map(x => x[1])) || 1
    return el('span', { class: 'sp bars', 'aria-hidden': 'true' }, l.map((x, i) => el('i', { class: i === l.length - 1 ? tone(dir) : null, style: `height:${Math.max(6, x[1] / top * 100).toFixed(0)}%` })))
  }
  const v = l.map(x => x[1]), lo = Math.min(...v), hi = Math.max(...v), y = n => place(n, lo, hi, 10, 90).toFixed(1)
  const box = el('span', { class: 'sp', 'aria-hidden': 'true' }, svg('svg', { viewBox: `0 0 ${l.length - 1} 100`, preserveAspectRatio: 'none' }), el('i', { class: tone(dir) }))
  svg('path', { d: strokes(v.map((n, i) => [i, y(n)]), cuts(l)).ln }, box.firstChild)
  box.style.setProperty('--y', `${y(v.at(-1))}%`)
  return box
}

// ---------------------------------------------------------------- 一行数

/** 榜单、名单有多少：48 只涨停股、209 份预告。 */
export const counted = c => `${fixed(c.count, 0)} ${c.each || '条'}`

/** 「中国CPI年率(%)(年度)(十一月)」→ 十一月：财经日历的事件名，最后一个括号是说的哪一期。 */
export const periodOf = event => /[（(]([^（()）]+)[)）]$/.exec(event ?? '')?.[1] ?? ''

/** 全部里那一个数怎么来的，一句大白话。 */
const HOW = { mid: '从低到高排，正中间的那个', updown: '从低到高排，正中间的那个', sum: '全部加起来' }
/** 一行里几样东西的说明，悬停时显示。 */
function about(c, who, series) {
  if (c.whole && (series?.length || c.count != null)) {
    const a = c.all, unit = c.stock ? '只股票' : a?.each ?? '条', s = series?.at(-1)
    return [`${c.all?.whole ?? '全部股票'}的${c.name}`, c.plain, `${when(c, s?.[0] ?? c.day)}，${s ? `${s[0] === c.all?.day ? `${fixed(a.have, 0)} ${unit}有数，` : ''}这里写的是${HOW[a.middle] ?? '最近的一个'}` : `${counted(c)}${c.top ? `，${most(c)}的是${c.top[0]}` : '，每一个各是多少点进去看'}`}`]
  }
  if (c.stand) return [c.name, c.plain, `${periodOf(c.stand.event)}的数，${when(c, c.stand.day)} 公布。每一期的历史还没有数据`]
  const s = series?.at(-1), k = s && scale(c, s[1]), w = s && versus(c, series)
  return [`${who ? `${who} ` : ''}${c.name}`, c.plain,
    s ? `${when(c, s[0])}${w ? `，${signed(c) && !isReport(c) ? `${w.than}是 ${written(c, k, w.was)} ${k.u}` : against(c, k, w)}` : ''}`
      : c.count ? `${c.day ? `${when(c, c.day)}，` : ''}${counted(c)}${c.top ? `，最多的是 ${c.top[0]}` : ''}` : c.has ? '点进去是整张表' : '库里还没有这个数']
}

/**
 * 一行数：名字，走势（就是名字和数中间那条引线），最新的数。整行是一个链接。
 * 说的是一种数（市盈率）、没说看谁的：写全部股票的中位数或合计，名字后面写明是哪一样；没有这两样的写有几个、最大的是谁。
 * lead：一组里领头的那个，数字放大。whose：几个对象混在一起时，把是谁写在前面。own、date：这一组已经写过的对象和日期，行里不再重复。words：搜索词，涂荧光笔。
 */
export function row(state, c, { code = c.code, lead = false, own = '', date = '', words = [], note = false, whose = false, solo = null } = {}) {
  if (c.every && !code) c = asWhole(c)
  const who = state.who(c, code), how = c.whole ? sumUp(c) : ''
  const by = how ? el('i', { class: 'o' }, how) : who && who !== own ? el('i', { class: 'o' }, marked(who, words)) : null, name = el('span', { class: 'n' }, whose && by ? (how ? [el('b', { class: 'w' }, c.all.whole ?? '全部股票'), c.name, by] : [el('b', { class: 'w' }, by.textContent), c.name]) : [marked(c.name, words), by])
  const line = el('span', { class: 'm' }), value = el('span', { class: 'v' })
  const a = el('a', { class: `row${lead ? ' lead' : ''}`, href: solo ? tableHref(c.table, c.field, { k: solo.code }) : how && c.series.at(-1)[0] < c.all.day ? manyHref(c, 'all', { d: c.series.at(-1)[0] }) : itemHref(c, code),   // 最近一天的数还不全时，写的是前一天的，点进去也开在那一天
    'data-k': `${c.table}.${c.field}|${code}` }, name, line, value)
  if (note) a.append(el('span', { class: 'note-1' }, c.plain))
  let series = null
  hint(a, () => about(c, who, series))
  if (c.stand) {   // 还没有历史，财经日历里有最近公布的一次
    const k = scale(c, c.stand.value, [c.stand.value, c.stand.was ?? 0])
    a.classList.add('list')
    name.append(el('i', { class: 'o' }, `${periodOf(c.stand.event)}，只有这一期`))
    value.append(el('b', {}, asGiven(k, c.stand.value)), k.u ? el('small', {}, k.u) : '')
  } else if (c.series || c.other || perStock(c) && code) {
    const got = state.series.recent(c, code)
    if (Array.isArray(got)) fill(got)
    else {
      a.classList.add('busy')
      value.append(el('b', {}, '····'))
      got.then(s => { fill(s); a.classList.add('fresh') }, () => { a.classList.remove('busy'); value.replaceChildren(el('em', {}, '没读到')) })
    }
  } else if (solo) {   // 搜的是一只股票：给它自己的记录，不给全市场那天的
    a.classList.add('list')
    value.append(el('em', {}, `看${solo.name}的记录`))
  } else if (c.top) {
    const k = scale(c, c.top[1])
    a.classList.add('list')
    if (c.top[0]) name.append(el('i', { class: 'o' }, `${c.whole ? `${most(c)} ` : ''}${c.top[0]}`))
    value.append(el('b', { class: signed(c) ? tone(c.top[1]) : '' }, c.whole ? written(c, k, c.top[1]) : k.f(c.top[1])), k.u ? el('small', {}, k.u) : '')
    dated()
  } else {
    a.classList.add('list')
    if (!c.has) a.classList.add('none')
    value.append(el('em', {}, c.has ? (c.count == null ? '看整张表' : counted(c)) : '还没有数据'))
    if (c.has) dated()
  }
  return a

  /** 没有走势的那几种行：日子和这一组的不一样就写出来。 */
  function dated() { const d = c.all?.day ?? c.day; if (d && date && brief(c, d) !== date) name.append(el('time', {}, brief(c, d))) }
  function fill(s) {
    series = s
    a.classList.remove('busy')
    if (!s.length) return void value.replaceChildren(el('em', {}, '没有'))
    const [t, v] = s.at(-1), k = scale(c, v, s.map(x => x[1])), w = versus(c, s)
    line.replaceChildren(spark(s, signed(c) ? (paint(c, s.at(-1)) ? v : 0) : w?.dir, isReport(c)) ?? '')
    value.replaceChildren(el('b', { class: paint(c, s.at(-1)) }, written(c, k, v)), k.u ? el('small', {}, k.u) : '')
    if (brief(c, t) !== date) (lead ? value : name).append(el('time', {}, brief(c, t)))
  }
}

/** 只看名字：一个名字一个链接，停住出最新的数和说明。 */
export function nameOnly(state, c) {
  if (c.every) c = asWhole(c)
  const code = c.code, who = state.who(c, code), a = el('a', { class: `nm${c.has || c.stand ? '' : ' none'}`, href: itemHref(c, code) }, c.name, c.has || c.stand ? null : el('small', {}, '还没有'))
  return hint(a, () => {
    const s = c.series, l = s?.length ? s : null, k = l && scale(c, l.at(-1)[1], l.map(x => x[1])), lines = about(c, who, l)
    return l ? [`${lines[0]}　${written(c, k, l.at(-1)[1])} ${k.u}`, ...lines.slice(1)] : c.stand ? [`${c.name}　${asGiven(scale(c, c.stand.value), c.stand.value)} ${scale(c, c.stand.value).u}`, ...lines.slice(1)] : lines
  })
}

/** 一组里出现最多的那个日期，写在组名旁边；和它不一样的行自己写。 */
export function commonDate(list) {
  const n = new Map()
  for (const c of list) { const t = c.series?.at(-1)?.[0]; if (t) { const b = brief(c, t); n.set(b, (n.get(b) ?? 0) + 1) } }
  return [...n].sort((a, b) => b[1] - a[1])[0]?.[0] ?? ''
}

/** 标题后面的星：点一下放进首页的「我常看的」，再点拿出来。code 空着就是全部股票的那一条。 */
export function star(state, c, code) {
  const b = el('button', { type: 'button', class: 'star', 'aria-pressed': String(state.isFav(c, code)), onclick: () => {
    const on = state.toggleFav(c, code)
    if (on === null) { announce('最多放 12 个，先拿掉一个'); b.querySelector('span').textContent = '最多放 12 个，先拿掉一个'; return }
    b.setAttribute('aria-pressed', String(on))
    say()
  } }, icon('star'), el('span', {}))
  const say = () => { b.querySelector('span').textContent = !state.isFav(c, code) ? '放进我常看的' : state.kept ? '在「我常看的」里' : '在「我常看的」里，但浏览器不让存，刷新后会没有' }
  say()
  return b
}

// ---------------------------------------------------------------- 大数字和它的几句话

/** 还没有历史的指标：最近公布的那一次，写明哪一期、哪天公布、从哪来。 */
export function standIn(c) {
  const s = c.stand, k = scale(c, s.value, [s.value, s.was ?? 0]), d = s.was === null ? null : diff(c, s.value, s.was, k)
  return [el('p', { class: 'big' }, el('b', {}, asGiven(k, s.value)), k.u ? el('small', {}, k.u) : null),
    el('p', { class: 'chgs' }, el('time', {}, `${periodOf(s.event)}，${when(c, s.day)} 公布`), d ? el('span', { class: `chg ${tone(d.dir)}` }, d.dir ? say(d, '上一期') : `和上一期一样`) : null),
    el('p', { class: 'why-1' }, `库里现在只有最近公布的这一期，出自「`, el('a', { href: eventHref(s) }, '财经日历'), `」。每一期的历史还没有下载。`)]
}

export function big(c, series) {
  const [, v] = series.at(-1), k = scale(c, v, series.slice(-12).map(x => x[1]))
  return el('p', { class: 'big' }, el('b', { class: paint(c, series.at(-1)) }, written(c, k, v)), k.u ? el('small', {}, k.u) : null)
}

/** 大数字下面几句，[[涨 1 跌 -1 不分 0, 字], …]：比上一次怎样，比这一段开头怎样，连着几次。 */
function changes(c, l) {
  const [t, v] = l.at(-1), k = scale(c, v, l.map(x => x[1])), w = versus(c, l), run = isReport(c) ? { n: 0 } : streak(l), out = []
  if (signed(c) && l.at(-1)[2] === LOST) return [[0, '去年同期是亏的，这个百分比没有意义，要看归母净利润的金额']]
  if (signed(c) && !isReport(c)) return w ? [[0, `${w.than}是 ${written(c, k, w.was)} ${k.u}`]] : []
  if (w) out.push([w.loss ? 0 : w.dir, against(c, k, w)])
  if (!isReport(c) && l.length > 2) { const far = diff(c, v, l[0][1], k); if (far.dir) out.push([far.dir, say(far, ` ${/^\d{8}$/.test(t) && l[0][0].slice(0, 4) !== t.slice(0, 4) ? when(c, l[0][0]) : brief(c, l[0][0])} `)]) }
  if (run.n > 2) out.push([run.dir, lasting(c, k, run, l)])
  return out
}

/** 大数字下面那一行：哪天的、几句变化、是不是比别的数旧。tail 接在最后（「复制这句话」）。 */
export function verdict(c, series, end, tail = null) {
  const l = series.slice(-40), t = l.at(-1)[0], often = rhythm(l), daily = !often || often === '日'   // 按月、按季的写的是期末那一天，不说周几，也不说它旧
  return el('p', { class: 'chgs' }, el('time', {}, when(c, t), weekday(t) && !isReport(c) && (daily || often === '周') ? ` ${weekday(t)}` : ''), changes(c, l).map(([dir, text]) => el('span', { class: `chg ${tone(dir)}` }, text)),
    daily && /^\d{8}$/.test(t) && end && t < end && !isReport(c) ? el('span', { class: 'chg flat' }, `这个数目前只到这天，别的数到 ${end.slice(4, 6)}-${end.slice(6)}`) : null, tail)
}

/** 直接看来源原始数据的数（没有转进规范层）：标题旁边标出来。 */
export const rawTag = c => (c.layer === 'raw' ? el('span', { class: 'src lay trial', title: '来源给什么就是什么，没有改成规范层的列名和单位' }, '来源原始数据') : null)

/** 能直接发给同事的一句话：贵州茅台 市盈率（近12个月），2026-12-17 是 23.01 倍，比前一天跌 0.13%，……。 */
export function sentence(c, who, series) {
  const l = series.slice(-40), [t, v] = l.at(-1), k = scale(c, v, series.slice(-12).map(x => x[1]))
  return `${who ? `${who} ` : ''}${c.name}，${when(c, t)} 是 ${written(c, k, v)}${k.u ? ` ${k.u}` : ''}${changes(c, l).map(x => `，${x[1]}`).join('')}（来源：${sourceOf(c.t)}）。`
}

// ---------------------------------------------------------------- 每天的数：图和数是一件东西

/**
 * 最近几期，一期一列：上面是图，下面是数、和上一次比、日期。最近一期的点是黄的。
 * 财报是从年初累计的数，画成从零起的柱子（连成线会像在大起大落）；别的画线。
 */
export function ledger(c, series, { small = false, max = 10 } = {}) {
  const l = series.slice(-max), off = series.length - l.length, v = l.map(x => x[1]), k = scale(c, v.at(-1), v)
  const bars = isReport(c) && v.every(x => x >= 0), lo = bars ? 0 : Math.min(...v), hi = Math.max(...v), y = n => place(n, lo, hi, 12, bars ? 100 : 88)
  const box = el('div', { class: `led${small ? ' small' : ''}${bars ? ' bars' : ''}`, style: `--n:${l.length}` })
  if (l.length > 1 && !bars) {
    const path = strokes(v.map((n, i) => [i + .5, y(n).toFixed(2)]), cuts(l)), g = svg('svg', { viewBox: `0 0 ${l.length} 100`, preserveAspectRatio: 'none', 'aria-hidden': 'true' }, box)
    svg('path', { class: 'fill', d: path.fill }, g)
    svg('path', { class: 'ln', d: path.ln }, g)
  }
  append(box, [el('ol', {}, l.map(([t, n], i) => {
    const w = signed(c) && l[i][2] === LOST ? { loss: true, dir: 0 } : versus(c, series, i + off, k)
    const li = el('li', { class: i === l.length - 1 ? 'now' : null },
      l.length > 1 ? el('i', { class: bars ? 'bar' : 'dot', 'aria-hidden': 'true' }) : null,
      el('b', { class: paint(c, l[i]) || null }, written(c, k, n)),
      signed(c) && !isReport(c) ? null : el('small', { class: w ? tone(w.dir) : 'flat' }, w ? short(w) : '—'),
      el('time', {}, isReport(c) ? when(c, t).replace(' 年', ' ') : brief(c, t)))
    li.style.setProperty('--y', (y(n) / 100).toFixed(4))
    return li
  }))])
  const than = signed(c) && !isReport(c) ? '' : isReport(c) ? (c.yoy ? '小字是比去年同期' : '小字是比去年同期公布的数') : '小字是比前一次'
  const name = n => (isReport(c) ? '每一期的数' : l.length === 1 ? '现有的数' : off || n < l.length ? `最近 ${n} 次` : EVERY[rhythm(series)] ?? '每一期的数'), head = document.createTextNode(name(l.length))
  fit(box, n => { head.data = name(n) })
  return [el('p', { class: 'cap' }, el('span', {}, head, k.u ? el('i', {}, `单位 ${k.u}`) : null),
    l.length > 1 && than ? el('span', {}, than) : null), box]
}

/** 一格放不下一个数就少列几天：最早的先收起来，上面的线只画露出来的那一段。手机上一天一行，不用收。said(n)：现在列了几天。 */
function fit(box, said) {
  if (!globalThis.ResizeObserver) return
  const all = [...box.querySelectorAll('li')], line = box.querySelector('svg')
  let need = 0, was = all.length
  new ResizeObserver(() => {
    const wide = box.clientWidth, down = innerWidth <= 720
    if (!wide) return
    if (!down) need ||= Math.max(...all.flatMap(x => [...x.querySelectorAll('b, small, time')].map(n => n.offsetWidth))) + 5   // 量一次：收起来的那几格量不到
    const n = down ? all.length : Math.max(1, Math.min(all.length, Math.floor(wide / need)))
    if (n === was) return
    was = n
    all.forEach((x, i) => { x.hidden = i < all.length - n })
    box.style.setProperty('--n', n)
    if (line) line.style.width = `${all.length / n * 100}%`
    said(n)
  }).observe(box)
}

/**
 * 很长的历史（10 年国债从 2002 年起）：选看多长，鼠标指哪天读哪天，左右键也能走。
 * 横着按日子的远近排，不是一个数占一格：缺了七个月就空出七个月，线在那里断开，下面写明缺的是哪一段。
 * onRange(从, 到)：选的时间段变了，旁边的代码跟着变。
 */
export function long(c, all, onRange) {
  const end = all.at(-1)[0], back = n => `${end.slice(0, 4) - n}${end.slice(4)}`
  const spans = [['最近 40 次', all.slice(-40)], ['近一年', all.filter(x => x[0] >= back(1))], ['近五年', all.filter(x => x[0] >= back(5))], ['全部', all]]
    .filter(([, l], i, a) => l.length > 1 && (i === a.length - 1 || l.length < all.length))
  const g = svg('svg', { viewBox: '0 0 1000 100', preserveAspectRatio: 'none', 'aria-hidden': 'true' }), hair = el('i', { class: 'hair' }), dot = el('i', { class: 'dot' })
  const plot = el('div', { class: 'plot', tabindex: '0', role: 'slider', 'aria-label': `${c.name}走势，左右键逐次看`, 'aria-orientation': 'horizontal' }, g, hair, dot)
  const read = el('p', { class: 'read', 'aria-hidden': 'true' }), ay = el('div', { class: 'ay' }), ax = el('div', { class: 'ax' }), lack = el('p', { class: 'why-1', hidden: true })
  let l, k, y, now, xs
  const point = i => {
    now = Math.max(0, Math.min(l.length - 1, i))
    const [t, v] = l[now], x = xs[now]
    hair.style.left = dot.style.left = `${x * 100}%`
    dot.style.top = `${y(v)}%`
    read.replaceChildren(el('time', {}, when(c, t)), el('b', {}, k.f(v)), k.u ? el('small', {}, k.u) : '')
    for (const [a, val] of [['aria-valuemin', 0], ['aria-valuemax', l.length - 1], ['aria-valuenow', now], ['aria-valuetext', `${when(c, t)}，${k.f(v)} ${k.u}`]]) plot.setAttribute(a, val)
  }
  /** 横着 0～1 的这个位置，最近的是第几个数。 */
  const nearest = f => { let a = 0, b = l.length - 1; while (b - a > 1) { const m = (a + b) >> 1; if (xs[m] < f) a = m; else b = m } return f - xs[a] < xs[b] - f ? a : b }
  const show = i => {
    l = spans[i][1]
    const v = l.map(x => x[1]), lo = Math.min(...v), hi = Math.max(...v)
    k = scale(c, v.at(-1), v.slice(-40))
    y = n => place(n, lo, hi, 6, 92)
    const days = l.map(x => timeOf(x[0])), t0 = days[0], t1 = days.at(-1), timed = t1 > t0 && days.every(Number.isFinite), cut = cuts(l)
    xs = days.map((d, j) => (timed ? (d - t0) / (t1 - t0) : j / (l.length - 1)))
    // 点太多时按格取：每格留最高、最低两个，尖峰不会被抽掉
    const step = Math.ceil(l.length / 500), keep = []
    for (let a = 0; a < l.length; a += step) {
      let min = a, max = a
      for (let j = a; j < Math.min(l.length, a + step); j++) { if (v[j] < v[min]) min = j; if (v[j] > v[max]) max = j }
      keep.push(...new Set([Math.min(min, max), Math.max(min, max)]))
    }
    const kept = [...new Set([...keep, ...[...cut].flatMap(j => [j - 1, j]), l.length - 1])].sort((a, b) => a - b), path = strokes(kept.map(j => [(xs[j] * 1000).toFixed(1), y(v[j]).toFixed(2)]), new Set(kept.flatMap((j, i) => (cut.has(j) ? [i] : []))))
    g.replaceChildren()
    svg('path', { class: 'fill', d: path.fill }, g)
    svg('path', { class: 'ln', d: path.ln }, g)
    const gone = [...cut].map(j => `${when(c, l[j - 1][0])} 到 ${when(c, l[j][0])}`)
    lack.hidden = !gone.length
    lack.textContent = gone.length ? `${gone.slice(-2).join('、')} 之间没有数，线在那里断开${gone.length > 2 ? `；更早还有 ${gone.length - 2} 段` : ''}。` : ''
    ay.replaceChildren(el('span', { style: `top:${y(hi)}%` }, `最高 ${k.f(hi)}`), el('span', { style: `top:${y(lo)}%` }, `最低 ${k.f(lo)}`))
    ax.replaceChildren(...[0, .25, .5, .75, 1].map(f => el('time', {}, (timed && /^\d{8}$/.test(l[0][0]) && !isReport(c) ? new Date(t0 + f * (t1 - t0)).toISOString() : when(c, l[nearest(f)][0])).slice(0, l.length > 400 ? 7 : 10))))
    tabs.querySelectorAll('button').forEach((b, j) => b.setAttribute('aria-pressed', String(j === i)))
    plot.dataset.from = l[0][0]
    plot.dataset.to = l.at(-1)[0]
    point(l.length - 1)
    onRange?.(l[0][0], l.at(-1)[0])
  }
  const tabs = el('div', { class: 'tabs', role: 'group', 'aria-label': '看多长时间' }, spans.length > 1 ? spans.map(([n], i) => el('button', { type: 'button', onclick: () => show(i) }, n)) : el('span', {}, `最近 ${all.length} 次`))
  plot.addEventListener('pointermove', e => { const r = plot.getBoundingClientRect(); point(nearest((e.clientX - r.left) / r.width)) })
  plot.addEventListener('pointerleave', () => point(l.length - 1))
  plot.addEventListener('keydown', e => {
    const to = { ArrowLeft: now - 1, ArrowRight: now + 1, Home: 0, End: l.length - 1 }[e.key]
    if (to !== undefined) { e.preventDefault(); point(to) }
  })
  show(0)
  return el('div', { class: 'long' }, el('div', { class: 'lbar' }, tabs, read), el('div', { class: 'pbox' }, plot, ay), ax, lack)
}
