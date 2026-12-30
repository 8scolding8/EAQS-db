// 「全部股票」「我的名单」「全部指数」：同一个数，每一个各是多少。左边看（一句话、最近几天、分档、清单），右边整张拿走。
// 看到的和拿走的是一张表：行、列、单位、哪一天都一样。
import { el, icon, num, day, copy, download, failure, announce, nextFrame } from '../ui.js'
import { scale, when, brief, written, signed, tone, isReport, fixed, sumUp, asWhole } from '../figures.js'
import { toCSV, normalizeDate } from '../eaqs-data.js'
import { showDate, real } from '../snippets.js'
import { gist, edgesFor, splitter, readList, rowSay } from '../market.js'
import { perStock } from '../finder.js'
import { marked, fade, star, spark, ledger, rawTag } from '../pieces.js'
import { spread, stripe, ruler, axis } from '../spread.js'
import { manyCode, columnName } from '../many-code.js'
import { itemHref, manyHref, themeHref, titled, keyOf } from '../state.js'
import { asked, askedSay, notAlone, ofDay } from '../asked.js'

const PAGE = 50
/** 说明写的是这个数的才放：清单里写的是上证指数、螺纹钢这一个的，「全部指数」那一页不放。 */
const plainOf = own => (own.all.measure ? null : el('p', { class: 'say-1' }, own.plain))
const all = '-', usual = '*'   // 地址里 in= 的两个记号：不筛、只看常用的
/** 点进来先看哪一类：申万先看一级行业，指数先看主要的那十几个，没有定过的看全部。 */
const firstOf = c => c.all.first ?? ''
/** 没有数是因为什么。停牌、还没公布的另有一句写明是谁，这里不重复。 */
const reason = s => (s ?? '').split(/[，；。]/).filter(x => x && !/停牌|拿不到这一期/.test(x)).join('，').replace(/的(也)?没有$/, '的$1没有这个数')

/** 标题下面那一排：全部股票｜我的名单。单独一只（code）只在人自己点进来、搜进来时才有，排在最后；只有一个可看的就不放这一排。 */
export function which(state, c, on, code) {
  if (!c.all) return null
  const n = state.list.length, stock = perStock(c)
  const tab = (id, href, label, more) => el('a', { href, 'aria-current': on === id ? 'page' : null }, label, more ? el('small', {}, more) : null)
  const tabs = [
    tab('all', manyHref(c), stock ? '全部股票' : c.all.whole, `${num(c.all.rows)} ${stock ? '只' : c.all.each.slice(0, 1)}`),
    stock ? tab('list', manyHref(c, 'list'), '我的名单', n ? `${n} 只` : null) : null,
    on === 'one' && code ? tab('one', itemHref(c, code), stock ? state.nameOf(code) : state.who(c, code) || c.object) : null].filter(Boolean)
  return tabs.length > 1 ? el('nav', { class: 'which', 'aria-label': '看谁的' }, tabs) : null
}

/** 搜「所有股票的市盈率」「市盈率最低的股票」：先给一句话和排在前面的十个，要整张再点进去。dir：1 从低到高，-1 从高到低，0 照默认。 */
export function glance(state, own, dir, words, sector = null, time = null) {
  const c = titled(own), stock = perStock(own), whole = stock ? '全部股票' : own.all.whole, usual = usualDir(own), d = dir || usual
  const href = manyHref(own, 'all', { in: sector?.to ?? '', s: d === usual ? '' : `${d < 0 ? '-' : ''}${keyOf(own)}` }), hold = el('div', { class: 'peek-t' }, el('div', { class: 'skel', 'aria-hidden': 'true' }, Array.from({ length: 6 }, () => el('span'))))
  state.market.latest(own).then(m => {
    const v = m.cols[own.field], first = sector?.to ?? firstOf(own), mine = m.codes.map((_, i) => i).filter(i => !first || (first === usual ? m.usual.has(m.codes[i]) : m.tags?.[i] === first)), at = mine.filter(i => v[i] !== null).sort((a, b) => d * (v[a] - v[b]) || a - b), g = gist(at.map(i => v[i])), k = scale(c, g.mid, at.slice(0, 20).map(i => v[i])), u = k.u ? `${k.u === '%' ? '' : ' '}${k.u}` : ''
    const size = sector ? mine.filter(i => !m.gone?.has(i)).length : first ? mine.length : m.rows, unit = stock ? '只' : own.all.each.slice(0, 1)
    // 「去年所有银行股的净利润」：这一页给的是最近一期，那一期有的话给一个去处
    const ask = asked(time, own, [...new Set([...(m.days ?? []).map(x => x[0]), m.day])].sort())
    hold.replaceChildren(...(ask ? [el('p', { class: 'mend' }, ask.at ? [`下面是 ${ofDay(when(own, m.day))}。`, el('a', { href: manyHref(own, 'all', { d: ask.at, in: sector?.to ?? '' }) }, `看 ${ofDay(when(own, ask.at))}`)] : askedSay(ask, own, m.day, { first: own.t?.first }))] : []), ...(notAlone(time, own) ? [el('p', { class: 'mend' }, notAlone(time, own))] : []), el('p', { class: 'g1' }, `${when(own, m.day)}，${stock ? `${rowSay(own)[0]}${sector ? '' : ' '}` : ''}${sector ? `${sector.to}股 ` : first ? `${own.all.first_name ?? first} ` : ''}${num(size)} ${unit}${!g.n ? '，都没有这个数' : g.n === size ? '，都有数' : `里 ${num(g.n)} ${unit}有数`}${!g.n ? '' : own.all.middle === 'sum' && !sector ? `，加起来 ${(z => `${written(c, z, g.sum)} ${z.u}`)(scale(c, g.sum))}` : ['mid', 'sum', 'updown'].includes(own.all.middle) ? `，正中间那${unit}是 ${written(c, k, g.mid)}${u}` : ''}。`),
      ...(!g.n ? [reason(own.all.none) ? el('p', { class: 'why-1' }, `${reason(own.all.none)}。`) : ''] : [el('p', { class: 'cap' }, el('span', {}, d > 0 ? '最低的十个' : '最高的十个')),
      el('ol', { class: 'ten' }, at.slice(0, 10).map(i => el('li', {}, el('a', { href: itemHref(own, m.codes[i]) }, el('span', {}, m.names[i] || m.codes[i], el('small', {}, (!sector && m.tags?.[i]) || m.codes[i])), el('b', { class: signed(c) ? tone(v[i]) : null }, written(c, k, v[i]), k.u ? el('small', {}, k.u) : null)))))]))
  }, err => hold.replaceChildren(el('p', { class: 'why-1' }, `没读到：${err.message}`)))
  return [el('h1', { class: 'ttl', tabindex: '-1' }, el('span', { class: 'whose' }, sector ? `${sector.to}股` : whole), marked(c.name, words), rawTag(own)), plainOf(own),
    sector && sector.said !== sector.to.toLowerCase() ? el('p', { class: 'say-1' }, `行业照申万一级分，「${sector.said}」归在「${sector.to}」里，所以下面是${sector.to}的。`) : null, hold,
    el('p', { class: 'acts' }, el('a', { class: 'btn primary', href }, sector ? `打开全部${sector.to}股，整张下载` : `打开${whole}，整张下载`, icon('right')), sector ? el('a', { class: 'btn', href: manyHref(own) }, '看全部股票') : null)]
}
/** 点进来先看哪一头：估值从低到高，别的从高到低；定过的照定的。 */
export const usualDir = c => ((c.all.sort ?? (c.theme === '估值和市值' && !/市值|股本|股息/.test(c.name) ? 'asc' : 'desc')) === 'asc' ? 1 : -1)

export async function renderMany(main, state, key, scope, at, alive) {
  const own = state.items.find(c => keyOf(c) === key && c.all)
  if (!own) { const x = state.items.find(c => keyOf(c) === key); location.replace(x ? itemHref(x) : `#/i/${encodeURIComponent(key)}`); return null }
  if (scope === 'list' && !perStock(own)) { location.replace(manyHref(own)); return null }   // 名单里放的是股票，指数、基金没有名单
  const c = titled(own), stock = perStock(own), end = state.index.summary.data_end, whole = stock ? '全部股票' : own.all.whole, unitOf = stock ? '只' : own.all.each.slice(0, 1)
  const left = el('div', { class: 'l' }), right = el('div', { class: 'r' }, el('div', { class: 'skel', 'aria-hidden': 'true' }, el('span'), el('span'), el('span')))
  const say = el('div', { class: 'said' }), trend = el('div', { class: 'trend' }), days = el('div', { class: 'days', hidden: true }), chart = el('div', { class: 'bands' }), bar = el('div', { class: 'mbar' }), note = el('div', { class: 'mnote' }), body = el('div', { class: 'mlist' })
  left.append(el('nav', { class: 'crumb', 'aria-label': '位置' }, el('a', { class: 'up1', href: '#/', title: '按 Esc 也能退回去' }, icon('right'), '全部的数'), el('a', { href: themeHref(own.theme) }, own.theme)),
    el('h1', { class: 'ttl', tabindex: '-1' }, el('span', { class: 'whose' }, scope === 'list' ? '我的名单' : whole), c.name, rawTag(own), own.every && scope !== 'list' ? star(state, own, '') : null),
    plainOf(own) ?? '', which(state, own, scope) ?? '')
  main.replaceChildren(el('article', { class: 'one many' }, left, right))
  if (scope === 'list' && (!state.list.length || at.edit)) { editor(); right.replaceChildren(); return null }
  left.append(el('div', { class: 'gist' }, say, trend), days, chart, bar, note, body)
  // 点一行和点名字一样，和另外两种大表同一个做法；正在选字的不算
  body.addEventListener('click', e => { const tr = e.target.closest('tbody tr'); if (tr && !e.target.closest('a, button') && !String(getSelection())) tr.querySelector('.nm1')?.click() })
  body.append(el('div', { class: 'skel', 'aria-hidden': 'true' }, Array.from({ length: 8 }, () => el('span'))))

  // ---------------------------------------------------------------- 看什么：哪一天、哪几列、哪些行

  const shares = own.all, find = k => state.items.find(x => x.all && keyOf(x) === k && !!x.stock === stock)
  let base, on = null, want = at.d || null, cols = [], group = at.in === all ? '' : at.in || firstOf(own), by = at.by === '1' && stock, band = at.b === undefined || at.b === null ? null : at.b === 'none' ? 'none' : +at.b, word = '', shown = PAGE
  let sort = at.s ? { k: at.s.replace(/^-/, ''), dir: at.s.startsWith('-') ? -1 : 1 } : { k: key, dir: usualDir(own) }
  let typing = false, rows = [], picked = [], take = null, bars = null, split = null
  const extra = String(at.w ?? '').split(',').filter(Boolean).map(find).filter(x => x && x !== own)

  /** want 是选的那一天，on、base、cols 是画在页面上的那一天。先读到一边，全读完了、又还是最后一次选的，才一起换上；晚回来的旧的扔掉。返回换上了没有。 */
  let turn = 0, gap = null, reading = null   // reading：正在换成哪一天、加哪一列（写在页面上的话）；这时候画面上还是旧的，什么都不给拿走
  async function load() {
    const me = ++turn, asked = want
    let sheet = await state.market.sheet(own, asked)
    const none = asked && !sheet.rows ? asked : null   // 地址里写的那天没有数：给最近一天的，并写明
    if (none) sheet = await state.market.sheet(own)
    const d0 = sheet.day
    const next = await Promise.all([own, ...extra].map(async x => {
      // 不同步的用它自己那一天：每天的数配财报用最近一期，融资余额晚一天公布就用前一天的，表头写明
      const t = titled(x), days = x === own ? null : (await state.market.latest(x)).days.map(r => r[0]), d = !days || days.includes(d0) ? d0 : isReport(x) === isReport(own) ? days.filter(k => k <= d0).at(-1) ?? days[0] : x.all.day
      const v = await state.market.column(x, d, sheet.codes)
      return { c: t, own: x, k: keyOf(x), day: d, v }
    }))
    if (me !== turn) return false
    base = sheet; on = want = d0; cols = next; gap = none
    return true
  }
  const belongs = (m, i, g = group) => !g || (g === usual ? m.usual?.has(m.codes[i]) : m.tags?.[i] === g)
  const groupName = () => (group === usual ? shares.first_name : group)
  const inScope = () => {
    const mine = scope === 'list' ? new Set(state.list) : null
    return base.codes.map((_, i) => i).filter(i => (!mine || mine.has(base.codes[i])) && belongs(base, i))
  }
  /** 这一天一行都没有的（停牌、还没公布）：和「有行、没有这个数」不是一回事。全部股票里不列它们，下面一句写明是谁；自己的名单里照样留着。 */
  const absent = i => !!base.gone?.has(i)

  // ---------------------------------------------------------------- 画

  /** 重画以后，键盘停在刚才那个地方（按 data-focus 找）；那个东西没有了，就停到 other 说的地方。焦点本来不在左边的不动它。 */
  function hold(render, other = 'count') {
    const a = document.activeElement, mine = left.contains(a), k = mine ? a.dataset.focus : null
    render()
    if (!mine || left.contains(document.activeElement)) return
    const n = [k, other, 'count'].map(x => x && left.querySelector(`[data-focus="${CSS.escape(x)}"]`)).find(Boolean)
    n?.focus({ preventScroll: true })
  }
  /** 清单上面的一句话：没有这一天、没读到。 */
  const tell = (...x) => note.replaceChildren(...x)
  const missing = () => tell(...(gap ? [el('p', { class: 'why-1', role: 'status' }, `没有 ${when(own, gap)} 的数：${isReport(own) ? '库里还没有这一期' : '那天没开市，或者库里还没有'}。下面是最近的 ${when(own, on)}。`)] : []))

  function draw() {
    const v = cols[0].v, whole = inScope(), all = scope === 'list' ? whole : whole.filter(i => !absent(i)), edges = shares.edges ?? edgesFor(v)
    rows = all
    split = edges.length > 1 ? splitter(edges, v, signed(c)) : null
    if (typeof band === 'number' && !split?.bands[band]) band = null
    const got = all.filter(i => v[i] !== null), g = gist(got.map(i => v[i])), k = scaleOf(cols[0], all)
    picked = all.filter(i => (band === null || (band === 'none' ? v[i] === null && !absent(i) : v[i] !== null && split.of(v[i]) === band)) && hits(i))
    sentence(all, whole.filter(absent), g, k)
    trends()
    bands(all, v)
    controls()
    by ? industries(all) : list()
    take?.sync()
    remember()
  }
  const hits = i => { const w = word.trim().toLowerCase(); return !w || base.codes[i].toLowerCase().startsWith(w) || (base.names[i] ?? '').toLowerCase().includes(w) || (base.py?.[i] ?? '').startsWith(w) }
  /** 一列用同一个单位，照偏大的那些数定（照正中间的定，工商银行的利润会写成 28,564,000 万元）；小数位看一批数。 */
  function scaleOf(col, idx) {
    const v = idx.map(i => col.v[i]).filter(x => x !== null)
    if (!v.length) return scale(col.c, 0)
    const s = [...v].sort((a, b) => Math.abs(a) - Math.abs(b)), step = Math.max(1, Math.floor(v.length / 40))
    return scale(col.c, s[Math.floor(s.length * .75)], v.filter((_, i) => i % step === 0).slice(0, 40))
  }

  function sentence(all, gone, g, k) {
    const here = all.filter(i => !absent(i)).length, none = here - g.n, u = k.u ? `${k.u === '%' ? '' : ' '}${k.u}` : '', n1 = n => `${num(n)} ${unitOf}`
    const who = scope === 'list' ? `我的名单 ${n1(all.length)}` : `${!stock || group && !gone.length ? '' : !gone.length ? '全部 ' : `${rowSay(own)[0]}${group ? '' : ' '}`}${group ? `${groupName()}${stock ? '股' : ''} ` : ''}${n1(here)}`
    const middle = shares.middle ?? 'none', at = v => `${written(c, k, v)}${u}`, i1 = v => all.find(i => cols[0].v[i] === v)
    const mid = !g.n ? '' : middle === 'sum' ? `，加起来 ${sumSay(own, g.sum)}` : middle === 'updown' ? `，涨 ${n1(g.up)}、跌 ${n1(g.down)}${g.flat ? `、没变 ${n1(g.flat)}` : ''}，正中间那只 ${at(g.mid)}`
      : middle === 'top' && g.n > 1 ? `，${signed(c) || c.unit === '%' ? '最高' : '最多'}的是${base.names[i1(g.hi)]} ${at(g.hi)}，${signed(c) || c.unit === '%' ? '最低' : '最少'}的是${base.names[i1(g.lo)]} ${at(g.lo)}`
      : middle === 'mid' && g.n > 4 ? `，正中间那${unitOf}是 ${at(g.mid)}，一半比它低、一半比它高` : ''
    // 这一天有一批没有数，加起来会少一截：说清楚，别拿它和前一天比。走势里也没有画这一天（eaqs_db/finder.py 的 _steady）
    const short = past && !group && past[0][0] < on && !past.some(x => x[0] === on) ? past.filter(x => x[0] < on).at(-1)[0] : null
    say.replaceChildren(el('p', { class: 'g1' }, `${when(own, on)}，${who}${none || gone.length && scope === 'list' ? `里 ${n1(g.n)}有数` : '，都有数'}${mid}。`),
      short ? el('p', { class: 'mend' }, `这一天有一批没有数，${middle === 'sum' ? '加起来比实际少' : '正中间那个不准'}，不要和前一天比。最近数齐的是 ${when(own, short)}，`, el('a', { href: manyHref(own, 'all', { d: short }) }, '看那一天')) : '',
      el('p', { class: 'notes' }, none > 0 ? el('span', {}, el('button', { type: 'button', class: 'lk', 'data-focus': 'none', onclick: () => hold(() => { band = band === 'none' ? null : 'none'; shown = PAGE; draw() }) }, `没有数的 ${n1(none)}`), `：${reason(shares.none) || '来源这一天没有给'}。`) : null,
      gone.length && (scope === 'list' || gone.length < all.length / 2) ? el('span', {}, `另有 ${n1(gone.length)}${rowSay(own)[1]}${rowSay(own)[3] ?? ''}${gone.length <= 6 ? `：${gone.map(i => base.names[i]).join('、')}` : ''}。`) : null,
      shares.know && !group && scope !== 'list' ? el('span', {}, shares.know) : null))
  }
  /** 一句话右边：最近几天的中位数或者合计怎么走。只有看着全部的时候才画（挑了行业、名单，就不是同一批了）；点开是每一天的数。 */
  const past = scope === 'all' && own.every && own.series?.length > 1 ? own.series : null
  let open = false
  function trends() {
    const on1 = past && group === firstOf(own) && (!stock || !group)
    trend.replaceChildren(); days.hidden = !on1 || !open
    if (!on1) return
    const what = sumUp(own), l = past, n = l.length
    const b = el('button', { type: 'button', class: 'tr1', 'data-focus': 'trend', 'aria-expanded': String(open), onclick: () => hold(() => { open = !open; trends(); if (open) fade(days) }) },
      el('span', { class: 'tr-h' }, `最近 ${n} ${isReport(own) ? '期' : '天'}的${what}`, icon('down', open ? 'up' : '')), spark(l, 0, isReport(own)), el('span', { class: 'tr-d' }, el('time', {}, brief(own, l.at(-Math.min(n, 24))[0])), el('time', {}, brief(own, l.at(-1)[0]))))
    trend.append(b)
    if (open) days.replaceChildren(...ledger(asWhole(c), l, { small: true, max: 10 }))
  }
  const sumSay = (x, v) => { const k = scale(titled(x), v); return `${written(titled(x), k, v)} ${k.u}` }

  function bands(all, v) {
    if (!split || all.length < 60) { chart.replaceChildren(); bars = null; if (band !== null && band !== 'none') band = null; return }
    const n = split.bands.map(() => 0); let none = 0
    for (const i of all) if (v[i] !== null) n[split.of(v[i])]++; else if (!absent(i)) none++
    const next = { name: c.name, bars: n.map((x, i) => ({ label: bandSay(i), n: x, tone: split.bands[i].side === undefined ? undefined : ['down', 'flat', 'up'][split.bands[i].side + 1], cut: split.bands[i].cut || undefined })), none: v.some((x, i) => x === null && !absent(i)) ? { label: '没有', n: none } : null, picked: band }
    if (bars) return bars.update(next)
    const u = bandScale().u
    bars = spread({ ...next, onpick: i => { band = i; shown = PAGE; draw(); announce(i === null ? '看全部' : `只看${i === 'none' ? '没有数的' : ` ${bandSay(i)}`}，${picked.length} ${unitOf}`) } })
    chart.replaceChildren(el('p', { class: 'cap' }, el('span', {}, `${c.name}各段有多少${unitOf}`, u && u !== '%' ? el('i', {}, `单位 ${u}`) : null), el('span', { class: 'hint' }, '点一根，下面只看这一段'), fold()), bars.root)
  }
  /** 手机上柱子先收着（many.css），这个按钮只在手机上露出来。已经点了一根的打开着。 */
  function fold() {
    if (band !== null) chart.classList.add('open')
    const on = () => chart.classList.contains('open'), b = el('button', { type: 'button', class: 'lk fold', onclick: () => { chart.classList.toggle('open'); say(); if (on()) fade(bars.root) } }), say = () => { b.textContent = on() ? '收起' : '看分布'; b.setAttribute('aria-expanded', String(on())) }
    say()
    return b
  }
  const bandScale = () => { const e = split.bands.map(b => Math.abs(b.lo ?? 0)).filter(Boolean).sort((a, b) => a - b); return scale(c, e[Math.floor(e.length / 2)] ?? 1) }
  /** 10 以下、10～20、200 以上；说涨跌的写跌 1～3%、没涨没跌、涨 1～3%。 */
  function bandSay(i) {
    const { lo, hi, side } = split.bands[i], k = bandScale(), p = k.u === '%' ? '%' : '', n = v => fixed(v * k.k, 0, 4), rise = /涨跌/.test(c.name)
    if (side === 0) return rise ? '没涨没跌' : '0'
    if (side && rise) { const [a, b] = side > 0 ? [lo, hi] : [-hi, lo === null ? null : -lo], w = side > 0 ? '涨' : '跌'; return b === null ? `${w} ${n(a)}${p} 以上` : `${w} ${n(a)}～${n(b)}${p}` }
    return lo === null ? `${n(hi)}${p} 以下` : hi === null ? `${n(lo)}${p} 以上` : `${n(lo)}～${n(hi)}${p}`
  }

  const ofWhat = () => base.tag ?? '看哪些'
  // 「找」那个框从头到尾是同一个：正在打字时换日子的数到了，别的控件换新，它不动（拿掉再放回去，光标会丢，拼音也会断）
  const seekIn = el('input', { type: 'text', 'aria-label': '找', autocomplete: 'off', spellcheck: 'false', placeholder: stock ? '名字、代码、拼音' : '名字、代码', oninput: e => { word = e.target.value; shown = PAGE; if (by) by = false; typing = true; draw(); typing = false } }), seek = el('label', { class: 'fd' }, el('span', {}, '找'), seekIn)
  let renew = false   // 换了日子、列：控件要换新，哪怕正在打字
  function controls() {
    if (!renew && bar.contains(document.activeElement) && bar.firstChild) { const n = bar.querySelector('.count'); if (n) n.textContent = countSay(); marks(); return }
    const kinds = base.tags ? [...new Set(base.tags.filter(Boolean))].sort((a, b) => a.localeCompare(b, 'zh')) : []
    const pick = (label, value, options, onchange) => el('label', {}, el('span', {}, label), el('select', { 'aria-label': label, 'data-focus': label, onchange: e => onchange(e.target.value) }, options.map(([v, t]) => el('option', { value: v, selected: v === value }, t))))
    const kin = (shares.with ?? []).map(find).filter(Boolean), used = new Set(cols.map(x => x.k)), others = state.items.filter(x => x.all && !!x.stock === stock && x !== own && (stock || x.table === own.table))
    const parts = [
      base.days.length > 1 ? pick(isReport(own) ? '哪一期' : '哪一天', on, [...base.days].reverse().map(([d, n]) => [d, `${when(own, d)}　${num(n)} ${unitOf}`]), v => { want = v; again() }) : null,
      kinds.length > 1 || base.usual ? pick(ofWhat(), group, [...(base.usual ? [[usual, `${shares.first_name} ${num(base.codes.filter(x => base.usual.has(x)).length)} ${unitOf}`]] : []), ['', stock ? '全部' : `全部 ${num(base.codes.length)} ${unitOf}`], ...(kinds.length > 1 ? kinds.map(k => [k, k]) : [])], v => { group = v; band = null; shown = PAGE; draw() }) : null,
      stock && kinds.length > 1 && !group && scope !== 'list' ? el('div', { class: 'seg', role: 'group', 'aria-label': '怎么列' }, [[false, '按股票'], [true, '按行业']].map(([x, t]) => el('button', { type: 'button', 'data-by': x ? '1' : '', onclick: () => { by = x; draw() } }, t))) : null,
      seek,
      others.length ? el('details', { class: 'menu add' }, el('summary', { 'data-focus': 'add' }, '再加一个数'), el('div', { class: 'pop' }, kin.length ? el('p', { class: 'hd' }, '常放在一起看的') : null, el('div', { class: 'chips' }, kin.map(addable)), el('p', { class: 'hd' }, kin.length ? '其他' : '能放在一起的'), el('div', { class: 'chips' }, others.filter(x => !kin.includes(x)).map(addable)))) : null,
      scope === 'list' ? el('a', { class: 'btn sm', href: manyHref(own, 'list', { edit: 1 }) }, '改名单') : null,
    ].filter(Boolean), i = parts.indexOf(seek)
    renew = false
    if (document.activeElement === seekIn) {
      for (const n of [...bar.children]) if (n !== seek) n.remove()
      seek.before(...parts.slice(0, i)); seek.after(...parts.slice(i + 1))
    } else { seekIn.value = word; bar.replaceChildren(...parts) }
    marks()
    function addable(x) { const k = keyOf(x), at2 = used.has(k); return el('button', { type: 'button', 'aria-pressed': String(at2), onclick: e => { const i = extra.indexOf(x); if (i >= 0) extra.splice(i, 1); else if (extra.length >= 6) { announce('最多再加 6 个'); return } else extra.push(x); const box = e.currentTarget.closest('details'); box.open = false; box.querySelector('summary').focus({ preventScroll: true }); again() } }, titled(x).name) }
  }
  const marks = () => { for (const b of bar.querySelectorAll('[data-by]')) b.setAttribute('aria-pressed', String((b.dataset.by === '1') === by)) }
  /** 窄屏上「拿走」在表的下面，这里直达。 */
  const toTake = () => el('button', { type: 'button', class: 'lk to-take', onclick: () => { const h = right.querySelector('#take-h'); h?.scrollIntoView({ block: 'start', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' }); right.querySelector('.btn.primary')?.focus({ preventScroll: true }) } }, '下载、取代码')
  const countSay = () => (picked.length === rows.length ? `${num(rows.length)} ${unitOf}` : `${num(picked.length)} ${unitOf}（一共 ${num(rows.length)}）`)

  const compare = () => {
    const col = cols.find(x => x.k === sort.k), text = sort.k === 'name' ? base.names : sort.k === 'tag' ? base.tags : sort.k === 'code' ? base.codes : null, d = sort.dir
    if (text) return (a, b) => d * (text[a] ?? '').localeCompare(text[b] ?? '', 'zh') || a - b
    const v = (col ?? cols[0]).v
    return (a, b) => (v[a] === null ? (v[b] === null ? a - b : 1) : v[b] === null ? -1 : d * (v[a] - v[b]) || a - b)   // 没有数的一直排在最后
  }
  function list() {
    picked = [...picked].sort(compare())
    const ks = cols.map(x => scaleOf(x, rows)), tag = base.tags && (!group || group === usual) ? base.tag : null
    const th = (k, label, small, right) => el('th', { scope: 'col', class: right ? 'r' : null, 'aria-sort': sort.k === k ? (sort.dir > 0 ? 'ascending' : 'descending') : null }, el('button', { type: 'button', 'data-focus': `th ${k}`, onclick: () => hold(() => { sort = { k, dir: sort.k === k ? -sort.dir : cols.some(x => x.k === k) ? -1 : 1 }; shown = PAGE; list(); remember() }) }, label, small ? el('small', {}, small) : null, sort.k === k ? icon('down', sort.dir > 0 ? 'up' : '') : null))
    const cell = (x, k, i) => { const v = x.v[i]; return el('td', { class: v === null ? 'r no' : 'r' }, v === null ? '没有' : el('span', { class: signed(x.c) ? tone(v) : null }, written(x.c, k, v))) }
    const tr = i => el('tr', {}, el('th', { scope: 'row' }, el('a', { class: 'nm1', href: itemHref(own, base.codes[i]) }, base.names[i] || base.codes[i]), el('small', {}, base.codes[i])), tag ? el('td', { class: 'tg' }, base.tags[i]) : null, cols.map((x, j) => cell(x, ks[j], i)))
    const tbody = el('tbody', {}, picked.slice(0, shown).map(tr)), more = el('p', { class: 'acts' })
    const rest = () => { const n = picked.length - shown; more.replaceChildren(...(n > 0 ? [el('button', { type: 'button', class: 'btn', onclick: () => { const next = picked.slice(shown, shown + 200).map(tr); tbody.append(...next); next.slice(0, 20).forEach(fade); shown += 200; rest(); next[0].querySelector('a')?.focus({ preventScroll: true }) } }, `接着看 ${num(Math.min(200, n))} ${unitOf}`), el('span', { class: 'muted' }, `还有 ${num(n)} ${unitOf}，下载的表格里全都有`)] : [])) }
    rest()
    body.replaceChildren(...(picked.length ? [el('p', { class: 'count', role: 'status', tabindex: '-1', 'data-focus': 'count' }, countSay(), band !== null || word ? el('button', { type: 'button', class: 'lk', onclick: () => hold(() => { band = null; word = ''; bar.replaceChildren(); draw() }) }, '看全部') : null, toTake()),
      el('div', { class: 'tw' }, el('table', { class: 'grid data all' }, el('caption', { class: 'sr' }, `${whole} ${c.name}`),
        el('thead', {}, el('tr', {}, th('name', '名称'), tag ? th('tag', tag) : null, cols.map((x, j) => th(x.k, x.c.name, [ks[j].u, x.day !== on ? brief(x.own, x.day) : ''].filter(Boolean).join('，'), true)))), tbody)), more]
      : [el('p', { class: 'why-1' }, word ? `这里面没有「${word}」。` : '这一段里一个也没有。')]))
    if (!typing) fade(body)
  }

  /** 按行业：31 行，一行一个行业，中间一半的股票在哪一段。点一行进这个行业。 */
  function industries(all) {
    const x = cols[0], k = scaleOf(x, all), sets = new Map()
    for (const i of all) { const t = base.tags[i] || '没有分到行业'; (sets.get(t) ?? sets.set(t, []).get(t)).push(i) }
    const list = [...sets].map(([name, idx]) => ({ name, n: idx.length, g: gist(idx.map(i => x.v[i])) })).filter(r => r.g.n).sort((a, b) => sort.dir * (a.g.mid - b.g.mid))
    const r0 = ruler(list.map(r => ({ lo: r.g.q1, mid: r.g.mid, hi: r.g.q3 }))), f = v => `${fixed(v * k.k, 0, 2)}${k.u === '%' ? '%' : ''}`
    body.replaceChildren(el('p', { class: 'count', tabindex: '-1', 'data-focus': 'count' }, `${list.length} 个申万一级行业`, el('span', { class: 'muted' }, '点一个行业，看里面每一只'), toTake()),
      el('div', { class: 'tw' }, el('table', { class: 'grid data all inds' }, el('caption', { class: 'sr' }, `各行业的${c.name}`),
        el('thead', {}, el('tr', {}, el('th', { scope: 'col' }, '行业'), el('th', { scope: 'col', class: 'r', 'aria-sort': sort.dir > 0 ? 'ascending' : 'descending' }, el('button', { type: 'button', 'data-focus': `th ${key}`, onclick: () => hold(() => { sort = { k: key, dir: -sort.dir }; industries(all) }) }, '正中间那只', el('small', {}, k.u), icon('down', sort.dir > 0 ? 'up' : ''))), el('th', { scope: 'col', class: 'st' }, el('span', {}, '中间一半的股票在哪'), axis({ ...r0, f })), el('th', { scope: 'col', class: 'r' }, '有数的 / 一共'))),
        el('tbody', {}, list.map(r => el('tr', {}, el('th', { scope: 'row' }, el('button', { type: 'button', class: 'nm1', onclick: () => { hold(() => { group = r.name; by = false; shown = PAGE; bar.replaceChildren(); draw() }, ofWhat()); announce(`只看${r.name}，${r.n} 只`) } }, r.name)), el('td', { class: 'r' }, el('span', { class: signed(c) ? tone(r.g.mid) : null }, written(c, k, r.g.mid))),
          el('td', { class: 'st' }, stripe({ lo: r.g.q1, mid: r.g.mid, hi: r.g.q3, ...r0, f })), el('td', { class: 'r' }, r.n === r.g.n ? `${num(r.n)} 只` : `${num(r.g.n)} / ${num(r.n)} 只`)))))))
    fade(body)
  }

  /** 换了哪天、哪一列：重新取，画面上的先留着。连着换几次，只画最后一次的；没读到就退回画面上的那一天，上面写明。 */
  async function again() {
    const to = want, fresh = extra.filter(x => !cols.some(y => y.own === x)).map(x => titled(x).name)
    reading = { day: to, say: `正在读 ${[to !== on ? brief(own, to) : '', ...(to !== on ? [] : fresh)].filter(Boolean).join('、')}`.trim() }
    body.setAttribute('aria-busy', 'true')
    tell(el('p', { class: 'why-1', role: 'status' }, reading.say))
    take?.show()
    const more = [...extra], mine = load(), me = turn, unlock = () => { renew = true; if (bar.contains(document.activeElement) && document.activeElement !== seekIn) document.activeElement.blur() }
    try { if (!await mine) return } catch (err) {
      if (!alive() || me !== turn) return
      body.removeAttribute('aria-busy')
      reading = null
      want = on; extra.splice(0, extra.length, ...cols.slice(1).map(x => x.own))
      hold(() => { unlock(); controls() })
      take?.sync()
      return void tell(failure(`没读到${to && to !== on ? ` ${when(own, to)} 的` : ''}：${err.message}。下面还是 ${when(own, on)} 的`, () => { want = to; extra.splice(0, extra.length, ...more); again() }))
    }
    body.removeAttribute('aria-busy')
    reading = null
    if (!alive()) return
    if (!cols.some(x => x.k === sort.k) && !['name', 'tag', 'code'].includes(sort.k)) sort = { k: key, dir: sort.dir }
    missing()
    hold(() => { unlock(); draw() })
  }
  /** 看到的样子写进地址：发给别人打开也一样。 */
  function remember() {
    const usual = usualDir(own)
    const to = manyHref(own, scope, { d: on !== own.all.day ? on : '', w: extra.map(keyOf).join(','), in: group !== firstOf(own) ? group || all : '', by: by ? 1 : '', s: sort.k === key && sort.dir === usual ? '' : `${sort.dir < 0 ? '-' : ''}${sort.k}`, b: band === null ? '' : String(band) })
    if (to !== location.hash) { history.replaceState(history.state, '', to); window.dispatchEvent(new Event('eaqs-moved')) }
  }

  // ---------------------------------------------------------------- 我的名单：贴进来

  function editor() {
    const box = el('textarea', { rows: 10, spellcheck: 'false', 'aria-label': '一串股票，一行一只或用逗号隔开', placeholder: '600036\n300750.SZ\n比亚迪\n中国平安' }), out = el('p', { class: 'why-1', role: 'status' })
    const go = el('button', { type: 'button', class: 'btn primary', disabled: true, onclick: () => { state.setList(got.codes); const to = manyHref(own, 'list'); location.hash === to ? window.dispatchEvent(new Event('eaqs-again')) : location.hash = to } }, '看这些'), roster = state.market.roster()
    let got = { codes: [], lost: [] }
    const read = async () => {
      got = readList(box.value, await roster)
      go.disabled = !got.codes.length
      go.textContent = got.codes.length ? `看这 ${num(got.codes.length)} 只` : '看这些'
      out.replaceChildren(...(box.value.trim() ? [`认出 ${num(got.codes.length)} 只。`, got.lost.length ? el('b', {}, `没认出来的：${got.lost.slice(0, 20).join('、')}${got.lost.length > 20 ? `……一共 ${got.lost.length} 个` : ''}。代码要六位数，名字要写全。`) : ''] : ['从 Excel、万得里复制一列，直接贴进来。名字、六位代码、带后缀的代码都认。']))
    }
    box.addEventListener('input', read)
    left.append(el('div', { class: 'paste' }, box, out, el('p', { class: 'acts' }, go, state.list.length ? el('a', { class: 'btn ghost', href: manyHref(own, 'list') }, '不改了') : null)))
    roster.then(r => { box.value = state.list.map(x => `${r.names[r.at.get(x)] ?? ''} ${x}`.trim()).join('\n'); if (box.value) read() })
    read()
    box.focus()
  }

  // ---------------------------------------------------------------- 拿去用

  async function taker() {
    const metas = new Map(await Promise.all([...new Set(state.items.filter(x => cols.some(y => y.own.table === x.table)).map(x => x.table))].map(async t => [t, await state.db.table(t)])))
    const lack = () => cols.find(x => !metas.has(x.own.table)), need = async () => { for (let x; (x = lack());) metas.set(x.own.table, await state.db.table(x.own.table)) }
    const kind = metas.get(own.table).shape.date_kind, meta = metas.get(own.table)
    let from = on, to = on, wide = false, text = {}, auto = true
    const size = el('p', { class: 'size' }), pre = el('pre', { tabindex: '0', 'aria-label': '代码' }, el('code', {})), said = el('p', { class: 'ran', role: 'status' }), after = el('p', { class: 'same-as' })
    const save = el('button', { type: 'button', class: 'btn primary', onclick: () => busy(save, '正在备好…', async () => { const t = await table(); if (!t.rows.length) return void (said.textContent = '这一段没有数，没有下载'); const f = t.file; download(f, toCSV(t.head, t.rows)); said.textContent = `已下载 ${f}，${num(t.rows.length)} 行。没有数的格子是空的，不是 0` }) }, icon('download'), el('span', { class: 'lbl' }, '下载表格'))
    const clip = el('button', { type: 'button', class: 'btn', onclick: () => busy(clip, '正在备好…', async () => { const t = await table(); await copy([t.head, ...t.rows].map(r => r.map(x => x ?? '').join('\t')).join('\n'), null); said.textContent = `已复制 ${num(t.rows.length)} 行，到 Excel 里直接粘贴` }) }, icon('copy'), el('span', { class: 'lbl' }, '复制表格'))
    const code = el('button', { type: 'button', class: 'btn', 'data-focus': 'copy', onclick: e => copy(text.python, e.currentTarget) }, icon('copy'), el('span', { class: 'lbl' }, '复制'))
    const a = field('从', () => from, v => { from = v }), b = field('到', () => to, v => { to = v })
    const shape = el('div', { class: 'seg', role: 'group', 'aria-label': '怎么摆' }, [[false, '一行一只一天'], [true, '日期往下，股票往右']].map(([x, t]) => el('button', { type: 'button', 'data-w': x ? '1' : '', onclick: () => { wide = x; show() } }, t)))
    right.replaceChildren(el('section', { class: 'take', 'aria-labelledby': 'take-h' }, el('h2', { id: 'take-h' }, '拿去用'), size,
      el('div', { class: 'acts' }, save, clip), said, el('div', { class: 'range' }, a, b), shape, el('p', { class: 'cap' }, el('span', {}, 'Python 代码')), pre, after,
      el('div', { class: 'acts' }, code)),
    )

    function field(label, get, set) {
      const input = el('input', { type: 'text', inputmode: 'numeric', value: showDate(kind, get()), autocomplete: 'off', spellcheck: 'false' })
      input.addEventListener('change', () => { const raw = input.value.trim(), v = raw ? real(kind, normalizeDate(kind, raw)) : null; auto = false; if (v) set(v); input.value = showDate(kind, get()); said.textContent = !v ? `「${raw}」不是一个日期，还按 ${input.value} 取` : from > to ? '「从」比「到」晚，取不到数' : ''; show() })
      const box = el('label', {}, label, input)
      input.addEventListener('blur', () => { input.value = showDate(kind, get()) })
      box.input = input
      return box
    }
    // same：要的就是左边正在看的那一天，拿走的是左边那张表。右边另填了日子（哪怕只填一天）就按填的日子去取，不能拿左边的数顶上
    const same = () => from === on && to === on, span = () => from !== to, dates = () => base.days.filter(([d]) => d >= from && d <= to), using = () => cols.filter(x => same() || x.day === on)
    const plainly = () => band === null && !word   // 没有点柱子、没有找名字：要的就是整个行业、整张名单
    const older = () => from < base.days[0][0] && (meta.files ?? []).some(f => f.rows && f.first && f.first < base.days[0][0])
    const byTag = () => !stock && group && group !== usual ? group : null, MANY = 300
    const codesNow = () => (scope === 'list' ? state.list : !stock && group === usual && rows.length <= MANY ? rows.map(i => base.codes[i]) : null)
    function show() {
      for (const x of [save, clip, code]) x.disabled = !!reading
      if (reading) {   // 左边正在换：旧日期的表和代码都不给，免得拿错
        if (auto) for (const x of [a.input, b.input]) if (x !== document.activeElement) x.value = showDate(kind, reading.day)
        size.textContent = `${reading.say}，读完再给`
        pre.firstChild.textContent = `# ${reading.say}`
        said.textContent = after.textContent = ''
        text = {}
        return
      }
      if (lack()) return   // 新加的那一列在哪张表还没读来：读来以后 sync 会再写一遍
      const n = !same() ? (scope === 'list' || group || !plainly() ? (plainly() ? rows : picked).length * dates().length : dates().reduce((s, d) => s + d[1], 0)) : picked.length, use = using()
      if (use.length > 1) wide = false
      shape.hidden = !span() || use.length > 1
      for (const x of shape.children) x.setAttribute('aria-pressed', String((x.dataset.w === '1') === wide))
      size.textContent = from > to ? '「从」比「到」晚，取不到数' : span() ? `${wide ? `${num(dates().length)} 天 × ${num((plainly() ? rows : picked).length)} ${unitOf}` : `约 ${num(n)} 行，${showDate(kind, from)} 到 ${showDate(kind, to)}`}` : same() ? `${num(n)} 行，${when(own, on)}，${cols.map(x => x.c.name).join('、')}` : dates().length ? `${num(n)} 行，${when(own, from)}，${use.map(x => x.c.name).join('、')}。左边是 ${when(own, on)} 的` : older() ? `${showDate(kind, from)} 太早，这一页下载不了，用下面的代码取` : `${showDate(kind, from)} 没有数`
      const wideNow = wide && span()
      text = manyCode({ scope: scope === 'list' ? 'list' : stock ? 'stocks' : 'group', codes: codesNow(), industry: stock && group ? group : null, tag: byTag(), shown: group ? rows.length : undefined, start: from, end: to, columns: use.map(x => ({ meta: metas.get(x.own.table), item: x.c, day: same() || span() ? x.day : from })), perDay: base.rows, wide: wideNow })
      pre.firstChild.textContent = text.python
      const here = rows.filter(i => !absent(i)).length, all1 = !stock && group === usual && rows.length > MANY
      after.textContent = [
        older() ? `这一页最多下载最近 ${num(base.days.length)} 天，更早的用代码取。` : '',
        use.length < cols.length ? `${cols.filter(x => !use.includes(x)).map(x => x.c.name).join('、')}不是每天都有，${span() ? '取一段时间' : '换成别的日子'}时没有放进来。` : '',
        all1 ? `代码取回来的是全部 ${num(base.rows)} ${unitOf}，左边只列了${groupName()}。` : !plainly() ? `代码取回来的是${scope === 'list' ? '名单里的' : groupName() || '全部'} ${num(here)} ${unitOf}；下载的是左边筛过的 ${num(picked.length)} ${unitOf}。` : !same() ? '' : here < rows.length ? `代码取回来的是${rowSay(own)[0]} ${num(here)} ${unitOf}，另外 ${num(rows.length - here)} ${unitOf}${rowSay(own)[1]}，不在里面。` : '跑出来的就是左边这张表。',
        stock && scope !== 'list' && (!same() || on !== own.all.day) ? '只有现在还在市的，后来退市的不在里面。' : '',
        '数和库里一样，没有换算成亿、万。', stock ? '和别的表对的时候按代码对，名字里的空格可能不一样。' : ''].filter(Boolean).join('')
    }
    const head = (x, main) => columnName({ meta: metas.get(x.own.table), item: x.c }, stock ? 'stocks' : 'group', x.day !== main ? when(x.own, x.day) : '')
    /** 要拿走的那张表：左边正在看的那一天就是左边筛好、排好的；别的日子一天一天取，停牌的那天没有这只。取的时候人可能又换了日子、行业，所以要什么、叫什么名字，动手取之前就全部定下来。 */
    async function table() {
      await need()
      const file = `${scope === 'list' ? '我的名单' : groupName() || whole}_${c.name}${cols.length > 1 ? `等${cols.length}个数` : ''}_${from}${to !== from ? `_${to}` : ''}.csv`.replace(/[\\/:*?"<>|\s]+/g, '')
      const lead = [isReport(own) ? '报告期' : '日期', '代码', '名称', ...(base.tags ? [stock ? '申万一级行业' : base.tag] : [])]
      const line = (m, d, i) => [day(d), m.codes[i], m.names[i], ...(m.tags ? [m.tags[i]] : [])]
      if (same()) return { file, head: [...lead, ...cols.map(x => head(x, on))], rows: picked.map(i => [...line(base, on, i), ...cols.map(x => x.v[i])]) }
      const use = using(), heads = use.map(x => head(x, on)), days = dates().map(d => d[0]), across = wide && span(), g = group, some = plainly() ? null : new Set(picked.map(i => base.codes[i])), mine = scope === 'list' ? new Set(state.list) : null, sheets = []
      for (const d of days) {
        const m = await state.market.sheet(own, d), at = m.codes.map((_, i) => i).filter(i => !m.gone?.has(i) && (some ? some.has(m.codes[i]) : (!mine || mine.has(m.codes[i])) && belongs(m, i, g)))
        sheets.push({ d, m, at, v: await Promise.all(use.map(x => state.market.column(x.own, d, m.codes))) })
        await nextFrame()
      }
      if (!across) return { file, head: [...lead, ...heads], rows: sheets.flatMap(({ d, m, at, v }) => at.map(i => [...line(m, d, i), ...v.map(c => c[i])])) }
      const names = new Map(sheets.flatMap(({ m, at }) => at.map(i => [m.codes[i], m.names[i]]))), who = [...names.keys()].sort()
      return { file, head: [lead[0], ...who.map(x => `${names.get(x)} ${x}`.trim())], rows: sheets.map(({ d, m, at, v }) => { const by = new Map(at.map(i => [m.codes[i], v[0][i]])); return [day(d), ...who.map(x => by.get(x) ?? null)] }) }
    }
    async function busy(button, wordy, job) {
      if (button.getAttribute('aria-busy') === 'true') return
      const label = button.querySelector('.lbl'), old = label.textContent
      button.setAttribute('aria-busy', 'true'); label.textContent = wordy
      try { await nextFrame(); await job() } catch (err) { said.textContent = `没取到：${err.message}` }
      button.removeAttribute('aria-busy'); label.textContent = old
    }
    return { show, async sync() { if (auto && !reading) { from = to = on; for (const x of [a.input, b.input]) if (x !== document.activeElement) x.value = showDate(kind, on) } await need(); show() } }
  }

  try { await load() } catch (err) { if (alive()) right.replaceChildren(); if (alive()) body.replaceChildren(failure(`没读到：${err.message}`, () => renderMany(main, state, key, scope, at, alive))); return null }
  if (!alive()) return null
  if (group && !(group === usual ? base.usual : base.tags?.includes(group))) group = ''
  missing()
  draw()
  taker().then(t => { if (alive()) { take = t; t.sync() } }, err => { if (alive()) right.replaceChildren(failure(`代码没有备好：${err.message}`, () => renderMany(main, state, key, scope, at, alive))) })
  return null
}
