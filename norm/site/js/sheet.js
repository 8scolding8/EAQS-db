// 「最新一天长这样」：一张表最近一期的全部行，按要看的那一列从大到小排。右边一开始说的是全部：每一列从多少到多少、正中间是多少；
// 点了一行才换成那一行。不替人先挑一只（用户 2026-12-23 定）。
// 一天一行的表（收益率曲线、宏观）改列最近二十期。搜索结果里用小的：只列五行，不带右边那栏。
import { el, icon, num, day, copy, download, announce, failure, pace } from './ui.js'
import { toCSV, isBusiness, normalizeDate, text, asNumbers, fits, weigh, forCodes } from './eaqs-data.js'
import { loose } from './model.js'
import { scale, when, signed, tone, written, zeroed } from './figures.js'
import { itemHref, manyHref, tableHref, isStock } from './state.js'
import { perStock, tidy } from './finder.js'
import { NAMED, MATE, isFund, isTech, isEmpty, isDate, isTerm, isSoft, isAlias, booksFor } from './roles.js'

const LINES = new Set(['series', 'wide', 'period'])   // 一期一行：列最近几期，不列「这一天的全部行」
/** 真的一期只有一行才算：券商每月荐股、每月发布日程一个月有很多行，照样列最近一期的全部。 */
const oneEach = s => LINES.has(s.kind) && (s.key ?? []).every(k => k === s.date)
const WHOLE = 8 * 1000 * 1000   // 要打开的文件不超过这么多，所有列一起读；再大只读列出来的几列，点了哪行再读那一行
const FIRST = 1000 * 1000   // 所有列加起来超过这么多：先读表里列出来的几列画出来，别的列接着读，读到了补上
const nameOf = f => f?.name || f?.meaning || f?.field || ''
/** 说代码叫什么的是哪一列。主键里的「姓名」不是代码的名字（管理层一家公司好几个人），得单列一列，这一行说的是哪家公司另查。 */
export const labelOf = ({ code, key }, columns) => NAMED.find(c => columns.includes(c) && !(code && code !== c && (key ?? []).includes(c))) ?? null
/** 混在一家一家里的合计行：[哪一列, 哪几个值, 怎么说]。平时不列、不数，点一下才列。 */
const TOTALS = {
  fut_holding: ['broker', ['期货公司会员/境外特殊经纪参与者', '非期货公司会员/境外特殊非经纪参与者'], '按会员类别合计的'],
  opt_rank_org: ['member_name', ['合计'], '全部会员合计的'],
}
/**
 * 来源填的和这一列说的不是一回事的格子，写之前先理一下：[哪一列, 看哪一列, 是不是这种行, 换成什么]。
 * 热榜里 ETF、可转债的「名次」填的是热度，空着；南华指数的涨跌幅给的是小数（0.0249），别的指数是百分数（2.49），乘 100。
 */
const FIX = {
  ths_hot: ['rank', 'data_type', v => v === 'ETF' || v === '可转债', () => null],
  index_daily: ['pct_chg', 'ts_code', v => /\.NH$/.test(v), v => (numeric(v) ? Number((Number(v) * 100).toFixed(6)) : v)],
}
/** 单位要看这一行是哪种证券的列（依据是 names.csv 里这一列的说明）。 */
const PER_ROW = { 'block_trade.vol': code => (/^1[12]\d{4}\.(SH|SZ)$/.test(code) ? '万张' : isFund(code) ? '万份' : isStock(code) ? '万股' : null) }
const numeric = v => typeof v === 'number' || typeof v === 'bigint'

/** 读回来的行理一遍：文字存的数换成数，FIX 里的格子换好。返回 { rows, was }，was(行) 是库里的原样。 */
export function tidyRows(meta, columns, list) {
  const n = asNumbers(columns, list, meta.fields), [c, by, hit, to] = FIX[meta.id] ?? [], i = columns.indexOf(c), j = columns.indexOf(by)
  if (i < 0 || j < 0) return n
  const old = new Map()
  return { rows: n.rows.map(x => { if (!hit(x[j])) return x; const y = [...x]; y[i] = to(y[i]); old.set(y, n.was(x)); return y }), was: x => old.get(x) ?? n.was(x) }
}

/** 从小到大。整块的数排得快得多；-0 和不是数的，两种排法放的位置不一样，照老办法排。 */
const ascend = v => (v.some(x => x !== x || Object.is(x, -0)) ? v.sort((a, b) => a - b) : [...Float64Array.from(v).sort()])

/** 存成代码的列（涨停 U、买榜 0）：这个代码说的是什么；不是代码的返回 undefined。 */
const word = (f, v) => (v === null || v === undefined ? undefined : f?.values?.[String(v)])

/** 一格怎么写：钱和股数换成万、亿，日期写成 2026-12-17，代码写成它说的意思，其余照原样。 */
export function cell(f, v, kind = '', theme = '', own = f.unit) {
  if (v === null || v === undefined || v === '') return '—'
  if (word(f, v)) return word(f, v)
  if (!numeric(v) && /_time$/i.test(f.field) && /^\d{5,6}$/.test(v)) return v.padStart(6, '0').replace(/(..)(..)(..)/, '$1:$2:$3')   // 94439 是 09:44:39
  if (!numeric(v) && /^\["/.test(v)) { try { return JSON.parse(v).join('、') } catch { /* 不是一串标签：照原样写 */ } }
  if (!numeric(v)) return /^\d{8}$/.test(v) && isDate(f.field) ? (isTerm(f.field) && kind === 'report' ? when({ t: { kind } }, v) : day(v)) : text(v)
  if (isSoft(f.field) && (!own || own === '—')) return String(v)   // 报表类型 408001000 是编号，不加逗号
  const n = Number(v), item = { unit: own, field: f.field, name: nameOf(f), theme }, k = scale(item, n)
  return `${written(item, k, n)}${k.u ? `${k.u === '%' ? '' : ' '}${k.u}` : ''}`
}

/**
 * 列哪几列：要看的那一列在前，能把两行区分开的（理由、营业部）跟着，再是这张表里常用的几列（liked），最后按目录顺序补。
 * 整列一样、整列空的不列；公告日、标识、类型编号这些（isSoft）别的列不够时才上。
 */
const told = c => !/name|event|reason|title|content/i.test(c)   // 说得清是什么事的（事件、理由、标题）为假，排在前面
/** 光看那个数会看错的，这一列紧跟着放：业绩预告的增幅要和「预告类型」（扭亏、预增、续亏）一起看。 */
const BESIDE = { forecast_vip: ['type'], AShareProfitNotice: ['S_PROFITNOTICE_STYLE'], CCommodityFuturesPositions: ['FS_INFO_TYPE'], CIndexFuturesPositions: ['FS_INFO_TYPE'] }
export function choose(meta, rows, columns, focus, most, liked = [], skip = null) {
  const beside = (BESIDE[meta.id] ?? []).filter(c => columns.includes(c))
  const { date, code, key } = meta.shape, at = c => columns.indexOf(c), named = labelOf(meta.shape, columns), few = rows.slice(0, 40)
  const flat = c => { const v = few.map(r => r[at(c)]); return v.every(x => x === null || x === undefined || x === '') || (few.length > 1 && v.every(x => x === v[0])) }
  const rest = columns.filter(c => c !== focus && c !== date && c !== code && c !== skip && c !== named && (!isAlias(c) || (key ?? []).includes(c)) && isBusiness(c) && !flat(c))
  const hard = rest.filter(c => !isSoft(c)), keys = hard.filter(c => (key ?? []).includes(c)).sort((a, b) => told(a) - told(b))
  return [...new Set([focus && at(focus) >= 0 && focus !== date && focus !== code ? focus : null, ...beside, ...keys, ...liked.filter(c => hard.includes(c)), ...hard, ...rest].filter(Boolean))].slice(0, most)
}

/**
 * 建这一块。field：要看的那一列；mini：小的；onPick(代码, 列)：点「看它的走势」而清单里没有现成的页时叫谁；onReady(列)：读好了，正在看哪一列；onEmpty()：一行也没有。
 * at：k 只看这个代码（它在这张表里有哪几天）、d 看哪一天、q 先找什么、n 先点开第几行。都写在地址里，发给别人打开也一样。
 * 返回 { root, card }：左边的表，右边的一栏（mini 没有）。
 */
export function createSheet(state, meta, field, { mini = false, onPick = null, onReady = null, onEmpty = null, alive = () => true, at: open = {} } = {}) {
  const e = meta.entry, s = meta.shape, F = new Map(meta.fields.map(f => [f.field, f])), solo = s.code && open.k ? open.k : null, lines = (!!solo || oneEach(s)) && !!s.date
  const known = state.items.filter(c => c.table === meta.id), first = known.find(c => !field || c.field === field) ?? known[0]
  let focus = F.has(field) ? field : F.has(first?.field) ? first.field : F.has(s.chart?.field) ? s.chart.field : null
  const root = el('div', { class: `sheet${mini ? ' mini' : ''}` }), card = mini ? null : el('aside', { class: 'slip', 'aria-live': 'polite', 'aria-label': '每一列是什么样' })
  const files = forCodes(meta, solo ? [solo] : []).files.filter(f => f.rows), newestDay = files.map(f => f.last).filter(Boolean).sort().at(-1) ?? null
  const want = !lines && s.date && open.d ? normalizeDate(s.date_kind, open.d) ?? open.d : null   // 地址里写的那一天
  let last = want && files.some(f => f.first <= want && want <= f.last) ? want : newestDay, gone = want && last !== want ? want : null   // gone：那一天没有数，列的是最近一天，上面写明
  // 日、周、月、季的指标放在一张表里（宏观指标数值）：同一天只有零星几个，列每个指标自己最近的一期，日期单写一栏；单位每行不同，写在另一张表里（「见EA_MacroIndicator.UNIT」）
  const [, book, unitCol] = /^见(\w+)\.(\w+)$/.exec(meta.fields.find(f => /^见\w+\.\w+$/.test(f.unit ?? ''))?.unit ?? '') ?? [], loosely = book ? meta.fields.find(f => /^见/.test(f.unit ?? '')).field : null
  const each1 = !!book && !lines && !!s.code && !!s.date && !want
  root.classList.toggle('mix', !!book)
  let units = null   // 代码 → 单位
  const newest = s.code && (solo || !lines) ? known.find(c => c.newest)?.newest ?? null : null   // 财务表一家公司同一期有好几版：只列最后公告的
  // 一期一行的表历史可以很长（10 年国债从 2002 年起一年一个文件）：从最近的文件往回，够列几屏就停。
  // 只看一个代码的：先算只读列出来的那几列要下载多少，读得起就一直读到最早；读不起的那些记在 left，表上写明、给一个按钮接着读
  const newest1st = [...files].sort((a, b) => (a.last < b.last ? 1 : -1)), some = brief()
  let since, whole, left, reach = 2 * WHOLE, rest = false, first1 = false, told = null, drawn = ''   // rest：表已经画出来，别的列还在读；told：右边现在写的是哪几行的样子，left 是还没写上的列；drawn：表里现在列的是哪几列
  plan()
  const only = (solo || !lines) && first?.field === field ? first?.only ?? null : null   // 涨停封单只看涨停的：同一张表里还有跌停、炸板
  // 「48 只涨停股」这个说法只在真的只列涨停的时候用；没指定看哪一列、整张表都列出来时写「条」
  const theme = state.finder.themesOf(meta.id)[0] ?? '', each = first?.field === focus && (only || !first.only) ? first.each : ''
  const aside = TOTALS[meta.id] && !(TOTALS[meta.id][0] in (only ?? {})) ? TOTALS[meta.id] : null
  const none = lines || solo ? 0 : -1   // 一开始点开第几行：只看一个代码的、一期一行的是最近那一行；别的一行也不点开，右边写全部
  let worded = []   // 写着字的列（简称、国家、理由、行业）：找的时候也翻
  let r = null, rows = [], names = null, sums = false, apart = 0, down = true, cap = mini ? 5 : 20, picked = -1, narrow = !!only, find = mini ? '' : (open.q ?? '').trim().toLowerCase(), total = 0
  const head1 = el('span', {}), seek = mini || lines ? null : el('input', { type: 'search', class: 'seek', placeholder: '在这里面找', 'aria-label': '在这张表里按名称或代码找', autocomplete: 'off', spellcheck: 'false' })
  if (seek) seek.value = open.q ?? ''
  let pickDay = whichDay()
  const top = el('p', { class: 'cap' }, head1, mini ? null : pickDay, mini ? null : el('span', { class: 'tip-1' }, '点一行，看这一行的每一列'), seek), box = el('div', { class: 'tw' }), acts = el('p', { class: 'acts' })
  const seeking = () => { const q = seek.value.trim().toLowerCase(); if (q === find) return; find = q; cap = 20; arrange(); draw() }
  seek?.addEventListener('input', ev => { if (!ev.isComposing) seeking() })
  seek?.addEventListener('compositionend', seeking)
  seek?.addEventListener('focus', () => state.people(), { once: true })
  seek?.addEventListener('keydown', ev => { if (ev.key === 'Escape' && seek.value) { ev.preventDefault(); seek.value = ''; seeking() } })

  root.append(el('p', { class: 'cap' }, el('span', {}, '正在读这张表')), el('div', { class: 'skel', 'aria-hidden': 'true' }, Array.from({ length: mini ? 5 : 8 }, () => el('span'))))
  load()
  return { root, card, focus }   // focus：开头就定下来的、要看的那一列

  /** 只读一部分列时读哪几列：键、日期、名称、要看的那一列，再加目录里靠前的几列。 */
  function brief() {
    const own = first?.field === field ? Object.keys(first?.only ?? {}) : [], by = known.find(c => c.newest)?.newest ?? []
    return [...new Set([...(s.key ?? []), labelOf(s, [...F.keys()]), focus, ...own, ...by, ...known.map(c => c.field), ...meta.fields.filter(f => isBusiness(f.field) && !isEmpty(f)).map(f => f.field).slice(0, 14)])].filter(c => F.has(c))
  }
  /** 定下读哪几个文件（since 起）、是不是所有列一起读（whole）、还剩哪几个更早的没读（left）。 */
  function plan() {
    since = null; left = []
    const size = (list, columns = null) => weigh(meta, list, columns)
    if (!lines) { whole = size(files.filter(f => !last || (f.first <= last && last <= f.last))) <= WHOLE; return }
    const read = f => f.read ?? f.bytes, share = solo && size(files) > WHOLE ? Math.min(1, size(files, some) / size(files)) : 1
    let seen = 0
    for (const f of newest1st) {
      if (seen && (solo ? seen + read(f) * share > reach : seen >= 60)) { left.push(f); continue }
      seen += solo ? read(f) * share : f.rows
      since = f.first && (!since || f.first < since) ? f.first : since
    }
    whole = size(files.filter(f => f.last >= since)) <= WHOLE
    if (!solo) left = []   // 本来就只列最近几期，表上写着「最近 20 期」
  }
  /** 一个代码叫什么：先查这张表用的名单，再查股票名单，都没有就是代码自己。 */
  function called(code) { return names?.get(code) ?? (each1 ? code : state.nameOf(code)) }
  /** 一行里的一格怎么写。 */
  function show(c, x, columns = r.columns) {
    const f = F.get(c), v = x[columns.indexOf(c)]
    if (MATE.has(c) && typeof v === 'string' && called(v) !== v) return `${tidy(called(v))} ${v}`
    return cell(f, v, s.kind, theme, unitOf(c, x, columns) ?? f.unit)
  }
  function unitOf(c, x, columns = r.columns) { if (c === loosely) return units?.get(String(x[columns.indexOf(s.code)] ?? '')) ?? ''; return PER_ROW[`${meta.id}.${c}`]?.(String(x[columns.indexOf(s.code)] ?? '')) ?? null }
  /** 读回来的行理一遍：was(行) 是库里的原样，下载时用。 */
  function clean(columns, list) { return tidyRows(meta, columns, list) }
  /** 表已经画出来了，再去把代码的名字读来；读不到就还写代码。 */
  async function fetchNames() {
    if (!s.code) return
    const mates = r.columns.filter(c => MATE.has(c) && c !== s.code), of = c => r.rows.map(x => String(x[r.columns.indexOf(c)] ?? ''))
    const books = [...new Set([...(label() ? [] : booksFor(meta.id, of(s.code))), ...mates.flatMap(c => booksFor('', of(c)))])]
    if (!books.length) return
    const got = await Promise.all(books.map(b => state.db.names(b).catch(() => null)))
    if (!alive() || !got.some(Boolean)) return
    names = new Map(got.filter(Boolean).flatMap(m => [...m]))
    if (find) arrange()
    const on = [...box.querySelectorAll('button')].indexOf(document.activeElement)
    draw()
    if (on >= 0) box.querySelectorAll('button')[on]?.focus({ preventScroll: true })
  }

  /** 换一天看：最近两周里这张表有数的那几天。只有一天，或者一行一期的表，不放。 */
  function whichDay() {
    const has = lines || !last || s.date_kind !== 'day' ? [] : (e.window ?? state.index.summary.window ?? []).filter((d, i) => e.recent?.[i])
    const days = [...new Set([...has, last])].filter(Boolean).sort().reverse()
    if (book && !lines) days.unshift('')
    return days.length < 2 ? null : el('label', { class: 'pick' }, '看哪一天', el('select', { onchange: ev => { location.hash = tableHref(meta.id, focus, { d: ev.target.value === newestDay && !book ? null : ev.target.value }) } }, days.map(d => el('option', { value: d, selected: d === (each1 ? '' : last) ? '' : null }, d ? day(d) : '每个指标最近一期'))))
  }
  /** 只看一个代码时，说的是谁。 */
  function whose() { const said = word(F.get(s.code), solo), n = called(solo), c = r?.rows.length ? label() : null; if (said) return said; return tidy(n !== solo || !c ? n : r.rows[0]?.[r.columns.indexOf(c)] ?? n) }
  /** 名称列：这张表里说代码叫什么的那一列。 */
  function label() { return s.code && r ? labelOf(s, r.columns) : NAMED.find(c => r?.columns.includes(c)) ?? null }

  /** 地址里写的那一天没有数：和「全部股票」那一页一个说法。 */
  function missing() { return gone ? [el('p', { class: 'why-1 gone', role: 'status' }, `没有 ${when({ t: e }, gone)} 的数：${s.kind === 'report' ? '库里还没有这一期' : '那天没开市，或者库里还没有'}。下面是最近的 ${when({ t: e }, last)}。`)] : [] }
  function asking() { return { ...(lines ? { start: since ?? undefined } : last && !each1 ? { start: last, end: last } : {}), ...(solo ? { codes: [solo] } : {}), limit: Infinity } }
  /** 每个代码只留最近有数的那一行（一直没数的留最近一行）；常用的几个排在前面，别的按代码排，同一类的挨在一起。 */
  function lastOnes(columns, list) {
    const c = columns.indexOf(s.code), d = columns.indexOf(s.date), v = columns.indexOf(loosely), has = x => x[v] !== null && x[v] !== undefined, best = new Map(), top = known.map(x => x.code).filter(Boolean), at = x => { const i = top.indexOf(x[c]); return i < 0 ? top.length : i }
    for (const x of list) { const old = best.get(x[c]); if (!old || (has(x) === has(old) ? x[d] > old[d] : has(x))) best.set(x[c], x) }
    return [...best.values()].sort((a, b) => at(a) - at(b) || (a[c] < b[c] ? -1 : 1))
  }
  /** 单位写在另一张表里的，去那张表查，指标叫什么也在那里，一起读来；没读到就不写单位、名字先写代码。 */
  async function unitBook() { const m = await state.db.table(book), title = m.fields.find(f => /_NAME$/.test(f.field))?.field, q = await state.db.query(book, { fields: [m.shape.code, unitCol, title].filter(Boolean), limit: Infinity }), c = q.columns.indexOf(m.shape.code), u = q.columns.indexOf(unitCol), t = q.columns.indexOf(title)
    if (t >= 0) names ??= new Map(q.rows.filter(x => x[t]).map(x => [String(x[c]), x[t]]))
    return new Map(q.rows.map(x => [String(x[c]), x[u] === '指数值' ? '' : x[u]])) }
  /** 整份读要好几兆、表里只用得上其中一小半：值得先画表。先读的这几列照目录的先后，挑列的结果才和整份读来的一样。 */
  function early() {
    if (mini || !whole || !focus) return null
    const read = files.filter(f => lines ? !since || f.last >= since : !last || (f.first <= last && last <= f.last)), all = weigh(meta, read)
    return all > FIRST && weigh(meta, read, some) < all * .6 ? meta.fields.map(f => f.field).filter(c => some.includes(c)) : null
  }
  async function load() {
    const soon = early()
    if (soon) { whole = false; rest = true } else rest = false
    try {
      const [got] = await Promise.all([state.db.query(meta.id, { ...asking(), fields: whole ? undefined : soon ?? some }), s.code && (solo || !labelOf(s, [...F.keys()])) ? state.people() : null, book && !units ? unitBook().then(u => { units = u }, () => {}) : null])
      if (!alive()) return
      if (!got.tooBig && !got.rows.length && want && last === want && last !== newestDay) {   // 文件里有前后几天、就是没有这一天（周末、节假日）：换成最近一天
        gone = want; last = newestDay
        const next = whichDay()
        if (pickDay) next ? pickDay.replaceWith(next) : pickDay.remove()
        pickDay = next
        plan()
        return load()
      }
      if (!got.tooBig && !got.rows.length) onEmpty?.()
      if (card) card.hidden = got.tooBig || !got.rows.length   // 没有行可说，右边那一栏一起收掉
      if (got.tooBig || !got.rows.length) return void root.replaceChildren(el('p', { class: 'why-1' }, got.tooBig ? '这张表太大，浏览器里读不下，请用下面的代码取。' : solo ? `${since ? `${day(since)} 到 ${day(newestDay)}，` : ''}这张表里没有${whose()}。` : '最近一期没有行。'),
        solo && !mini ? el('p', { class: 'acts' }, el('a', { class: 'btn', href: tableHref(meta.id, focus) }, '看全部的')) : '')
      const tidied = clean(got.columns, got.rows)
      r = each1 ? { ...got, ...tidied, rows: lastOnes(got.columns, tidied.rows) } : Object.assign(got, tidied)
      if (!focus) focus = r.columns.find(c => F.has(c) && isBusiness(c) && c !== s.date && c !== s.code && r.rows.some(x => numeric(x[r.columns.indexOf(c)]))) ?? null
      arrange()
      picked = mini ? 0 : open.n ? Math.max(0, Math.min(rows.length - 1, Number(open.n) || 0)) : none
      first1 = true
      draw()
      first1 = false
      patch()
      if (soon) fill()
      onReady?.(focus, gone)
      fetchNames()
    } catch (err) {
      if (soon) { whole = true; rest = false }   // 重试还是先画表、再读齐
      if (alive() && card) card.hidden = true
      if (alive()) root.replaceChildren(failure(`没读到：${err.message}`, () => load()))
    }
  }

  function busy() { rest || picked < 0 && told?.left.size ? card.setAttribute('aria-busy', 'true') : card.removeAttribute('aria-busy') }
  /** 别的列读到了：换成整份。表里列的还是那几列就不重画，只补右边；点开的那一行、焦点、右边滚到哪都不动。没读到就维持现在这样，点一行时再单独去读。 */
  async function fill() {
    const mine = r, got = await state.db.query(meta.id, asking()).catch(() => null)
    await new Promise(resolve => setTimeout(resolve, 0))   // 取数台等的是同一批数，也在这时画结果：分成两口
    if (!alive() || r !== mine) return
    const id = (x, columns) => (s.key ?? []).map(k => x[columns.indexOf(k)]).join('|'), on = picked >= 0 && rows[picked] ? id(rows[picked], r.columns) : null, was = rows
    rest = false
    if (got && !got.tooBig && got.rows.length === r.rows.length) {
      whole = true
      worded = []
      r = Object.assign(got, clean(got.columns, got.rows))
      arrange()
      if (on !== null) picked = rows.findIndex(x => id(x, r.columns) === on)
      if (told?.rows === was) told.rows = rows
    } else told = null
    const again = !whole || rows.length && drawn !== String(listed())
    if (again || picked >= 0) {
      const y = card.scrollTop, host = [box, card].find(b => b.contains(document.activeElement)), n = host ? [...host.querySelectorAll('button')].indexOf(document.activeElement) : -1
      if (again) { told = null; draw() } else slip(picked)
      card.scrollTop = y
      if (n >= 0 && !host.contains(document.activeElement)) host.querySelectorAll('button')[n]?.focus({ preventScroll: true })
    }
    patch()
  }
  /** 右边还没写上的列，读到了的补上：分小口算（每十来毫秒让一次），算完一次换上，整页只重新排版一回。中途换了行、点开了哪一行就停，那边自己会写。 */
  async function patch() {
    const mine = told, breath = pace(), done = []
    for (const [c, node] of mine?.left ?? []) {
      if (!r.columns.includes(c)) continue
      await breath()
      if (told !== mine || !alive()) return
      done.push([c, node, line(c, mine.stocks)])
    }
    for (const [c, node, now] of done) if (mine.left.delete(c)) node.replaceWith(now)
    if (card && told === mine) busy()
  }

  /** 排先后：一期一行的按日期从近到远；别的按要看的那一列，空的排最后。 */
  function arrange() {
    const i = r.columns.indexOf(focus), d = r.columns.indexOf(s.date), sortable = i >= 0 && !(focus === loosely && !lines) && r.rows.some(x => numeric(x[i]))
    rows = [...r.rows]
    if (find && !worded.length) worded = r.columns.filter(c => F.has(c) && c !== s.date && c !== s.code && r.rows.slice(0, 200).some(x => typeof x[r.columns.indexOf(c)] === 'string'))
    if (narrow) rows = rows.filter(x => fits(only, c => x[r.columns.indexOf(c)]))
    apart = 0
    if (aside) {
      const k = r.columns.indexOf(aside[0]), own = rows.filter(x => !aside[1].includes(x[k]))
      apart = rows.length - own.length
      if (!sums) rows = own
    }
    if (newest) {
      const at = r.columns.indexOf(solo ? s.date : s.code), by = newest.map(c => r.columns.indexOf(c)), best = new Map()
      const later = (a, b) => { for (const j of by) { const x = String(a[j] ?? ''), y = String(b[j] ?? ''); if (x !== y) return x > y } return true }
      for (const x of rows) { const old = best.get(x[at]); if (!old || later(x, old)) best.set(x[at], x) }
      rows = [...best.values()]
    }
    total = rows.length
    if (find) rows = rows.filter(x => { const w = who(x); return [w.name, s.code ? x[r.columns.indexOf(s.code)] : '', ...worded.map(c => show(c, x))].join(' ').toLowerCase().includes(find) })
    if (lines) rows.sort((a, b) => (a[d] < b[d] ? 1 : -1))
    else if (sortable) rows.sort((a, b) => (a[i] === null) - (b[i] === null) || (down ? Number(b[i]) - Number(a[i]) : Number(a[i]) - Number(b[i])))
    r.sorted = !lines && sortable
    picked = none
  }

  /** 没有名称也没有代码的表（财经日历）：拿键里说得清是什么事的那一列当名字，这一列就不再单列。 */
  function tag() {
    if (lines || s.code || label()) return null
    return (s.key ?? []).filter(c => c !== s.date && r.columns.includes(c)).sort((a, b) => told(a) - told(b))[0] ?? null
  }

  /** 这一行说的是谁：名称列、股票名、代码，都没有就用第一列能区分的键。 */
  function who(x) {
    const at = c => x[r.columns.indexOf(c)]
    if (lines) return { name: when({ t: e }, at(s.date)), code: '' }
    const code = s.code ? String(at(s.code) ?? '') : '', named = label() ? at(label()) : null, own = code ? called(code) : '', k = tag()
    const name = tidy(named ?? '') || word(F.get(s.code), code) || (own !== code ? own : '') || code || (k && at(k) ? cell(F.get(k), at(k)) : '—')
    return { name, code: code && code !== name && (each1 || /\d/.test(code)) ? code : '' }
  }

  /** 表里列哪几列。 */
  function listed() { const list = choose(meta, rows, r.columns, focus, mini ? 3 : 5, known.map(c => c.field), tag()); return each1 ? [...new Set([list[0], s.date, ...list])].slice(0, mini ? 3 : 5) : list }

  function draw() {
    // 只看一个代码时，行是一期一期的，不是一家一家的；同一期有好几行的（十大股东）两样都写
    const periods = solo && s.kind === 'report' ? new Set(rows.map(x => x[r.columns.indexOf(s.date)])).size : 0
    const what = solo ? (periods === rows.length && periods ? '期' : periods ? `条（${num(periods)} 期）` : '条') : `${newest ? '家公司' : (narrow || !only) && each ? each : '条'}`, say = solo ? `${whose()}，` : lines ? '' : last ? `${when({ t: e }, last)}，` : '现有名单，'
    if (!rows.length) {   // 找的名字不在这一期里
      const st = find ? state.finder.find(find)?.stock : null
      head1.replaceChildren(`${say}${num(total)} ${what}`)
      box.replaceChildren(el('p', { class: 'why-1' }, `这 ${num(total)} ${what}里没有「${seek?.value.trim() ?? ''}」。`))
      acts.replaceChildren(st && s.code && s.date && !solo ? el('a', { class: 'btn', href: tableHref(meta.id, focus, { k: st.code }) }, `看${st.name}别的日子有没有`) : '')
      if (card) card.hidden = true
      if (!top.isConnected) root.replaceChildren(top, box, acts)
      return
    }
    const cols = listed(), at = Object.fromEntries(r.columns.map((c, i) => [c, i])), some = rows.slice(0, cap)
    drawn = String(cols)
    const right = cols.map(c => some.some(x => numeric(x[at[c]])) && !F.get(c).values), count = cols.map((c, i) => right[i] && !PER_ROW[`${meta.id}.${c}`] && (c !== loosely || !!solo))   // right 靠右写、能排；count 整列用一个单位
    // 一列用一个单位（写在表头）：上下两行才好比。正在看的那一列按最大的数定，和首页、搜索结果写的一样；小的数会被写成 0.00 时，和别的列一样按中间大小的那个定
    const unit = cols.map((c, i) => {
      if (!count[i]) return null
      const v = some.map(x => x[at[c]]).filter(numeric).map(Number), big = v.map(Math.abs).filter(Boolean).sort((a, b) => a - b), by = n => scale({ unit: c === loosely ? units?.get(solo) ?? '' : F.get(c).unit, field: c, theme }, n ?? 0, v)
      const top = c === focus ? by(big.at(-1)) : null
      return top && !big.some(n => /^0\.0+$/.test(top.f(n))) ? top : by(big[big.length >> 1])
    })
    const title = (c, i) => [nameOf(F.get(c)), unit[i]?.u ? el('small', {}, unit[i].u) : null]
    const head = el('tr', {}, el('th', { scope: 'col' }, lines ? nameOf(F.get(s.date)) || '日期' : tag() ? nameOf(F.get(tag())) : '名称'), cols.map((c, i) => el('th', { scope: 'col', class: `${right[i] ? 'num' : 'txt'}${c === focus ? ' hit' : ''}`, 'aria-sort': c === focus && r.sorted ? (down ? 'descending' : 'ascending') : null },
      !mini && right[i] && !lines && c !== loosely ? el('button', { type: 'button', 'data-c': c, title: `按${nameOf(F.get(c))}排`, onclick: () => { down = c === focus ? !down : true; focus = c; arrange(); draw(); root.querySelector(`[data-c="${CSS.escape(c)}"]`)?.focus() } }, title(c, i)) : title(c, i))))
    const body = el('tbody', {}, some.map((x, i) => { const w = who(x)
      return el('tr', { 'aria-selected': mini ? null : String(i === picked), onclick: ev => { if (mini) { if (!ev.target.closest('a')) location.hash = tableHref(meta.id, focus, { k: solo, n: i }) } else if (!String(getSelection())) slip(i, true) } },
        el('th', { scope: 'row' }, mini ? el('span', {}, w.name) : el('button', { type: 'button' }, w.name), w.code ? el('small', {}, w.code) : null),
        cols.map((c, j) => { const v = x[at[c]], f = F.get(c)
          return el('td', { class: `${right[j] ? 'num' : 'txt'}${c === focus ? ' hit' : ''}${numeric(v) && signed({ name: nameOf(f) }) ? ` ${tone(Number(v))}` : ''}`, title: word(f, v) ? `库里写的是 ${text(v)}` : !numeric(v) && v ? show(c, x) : null }, numeric(v) && unit[j] && !word(f, v) ? written({ name: nameOf(f) }, unit[j], Number(v)) : show(c, x)) })) }))
    const label = lines && !solo ? `最近 ${num(some.length)} 期` : each1 ? `${num(total)} 个指标，每个列最近一期${find ? `，找到 ${num(rows.length)}` : ''}` : `${say}${num(total)} ${what}${find ? `，找到 ${num(rows.length)}` : ''}`
    head1.replaceChildren(...[label, r.sorted ? el('i', {}, `按${nameOf(F.get(focus))}从${down ? '大到小' : '小到大'}`) : null, newest && r.rows.length > rows.length ? el('i', {}, `同一${solo ? '期' : '家'}有几版的，列最后公告的`) : null,
      left.length ? el('i', {}, `只列了 ${day(since)} 以来的，更早的点下面「把更早的也读来」`) : null,
      apart && !mini ? el('i', {}, sums ? `里面 ${num(apart)} 条是${aside[2]}` : `另有 ${num(apart)} 条是${aside[2]}，没列`) : null,
      apart && !mini ? el('button', { type: 'button', class: 'lk', onclick: () => { sums = !sums; arrange(); draw(); root.querySelector('.lk')?.focus() } }, sums ? '不列合计' : '也列上') : null,
      only && !mini ? el('button', { type: 'button', class: 'lk', onclick: () => { narrow = !narrow; arrange(); draw(); root.querySelector('.lk')?.focus() } }, narrow ? `${solo ? '' : '这一天'}全部 ${num(r.rows.length)} 条` : `只看${first.each.replace(/^[只条]/, '')}`) : null].filter(Boolean))
    box.replaceChildren(el('table', {}, el('caption', { class: 'sr' }, `${e.name}：${label}`), el('thead', {}, head), body))
    if (seek) seek.hidden = total <= 12 && !find
    if (!mini) acts.replaceChildren(...[solo ? el('a', { class: 'btn', href: tableHref(meta.id, focus) }, s.date ? `看最近一${s.kind === 'report' ? '期' : '天'}全部的` : '看全部的') : null, rows.length > cap ? el('button', { type: 'button', class: 'btn', onclick: () => { cap += 60; draw() } }, `再看 ${num(Math.min(60, rows.length - cap))} 行`) : null,
        left.length ? el('button', { type: 'button', class: 'btn', onclick: ev => { ev.currentTarget.disabled = true; ev.currentTarget.textContent = '正在读…'; reach *= 3; plan(); load() } }, `把更早的也读来（从 ${day(left.map(f => f.first).sort()[0])} 起）`) : null,
        el('button', { type: 'button', class: 'btn', onclick: ev => save(ev.currentTarget) }, icon('download'), el('span', { class: 'lbl' }, lines && !solo ? `下载全部 ${num(e.rows)} 期` : `下载这 ${num(rows.length)} 行`))].filter(Boolean))
    // 找的框一直是同一个：只换表里的内容，正打着字不会断
    if (!top.isConnected) root.replaceChildren(...missing(), top, box, ...(mini ? [] : [acts]))
    if (!mini) picked < 0 ? overall(what) : slip(Math.min(picked, some.length - 1))
  }

  /** 右边那一栏，没点哪一行时：全部的行，每一列从多少到多少、正中间是多少，写着字的有几种。 */
  function overall(what) {
    picked = -1
    card.hidden = false
    root.querySelectorAll('tbody tr').forEach(n => n.setAttribute('aria-selected', 'false'))
    if (told?.rows === rows && told.focus === focus) return   // 还是这几行：名字查到了、往下多列几行，右边写的不变
    card.classList.add('whole')
    const ci = r.columns.indexOf(s.code), stocks = ci >= 0 && rows.filter(x => isStock(String(x[ci]))).length > rows.length / 2   // 一行一只股票的才取正中间；指数、合约一行一个单位，放在一起取中间没有意思
    const cols = (rest ? meta.fields.filter(f => isBusiness(f.field) && !isEmpty(f)).map(f => f.field) : r.columns).filter(c => F.has(c) && !isTech(c)), known1 = known.find(c => c.field === focus && c.every && c.all)
    told = { rows, focus, stocks, left: new Map() }
    card.replaceChildren(el('h2', {}, el('b', {}, `全部 ${num(rows.length)} ${what}`), '每一列的样子'),
      known1 ? el('p', { class: 'acts' }, el('a', { class: 'btn', href: manyHref(known1) }, icon('chart'), `${known1.all.whole ?? '全部股票'}的${known1.name}`)) : '',
      el('dl', { class: 'all' }, cols.map(c => { if (!first1 && r.columns.includes(c)) return line(c, stocks); const n = line(c); told.left.set(c, n); return n })),
      whole || rest ? '' : el('p', { class: 'why-1' }, `一共 ${num(meta.fields.filter(f => isBusiness(f.field) && !isEmpty(f)).length)} 列，这里先写表里读来的几列；点左边一行，那一行的每一列都写全。`))
    if (!first1) card.scrollTop = 0   // 第一次写本来就在最上面；设它会让浏览器当场排版一遍
    busy()
  }
  /** 右边写一列：名字、这一列的样子。stocks 没给：还没读到，先占着位置。 */
  function line(c, stocks) { const [say, more] = stocks === undefined ? [el('span', { class: 'muted' }, '正在读'), ''] : summary(c, stocks); return el('div', { class: c === focus ? 'hit' : null }, el('dt', { title: F.get(c).note || null }, nameOf(F.get(c)), el('code', {}, c)), el('dd', {}, say, more ? el('small', { class: 'of' }, more) : null)) }
  /** 一列的样子：[主要的一句, 小字]。 */
  function summary(c, stocks) {
    const f = F.get(c), at = r.columns.indexOf(c), v = rows.map(x => x[at]).filter(x => x !== null && x !== undefined && x !== ''), lack = rows.length - v.length, gap = lack ? `${num(lack)} 条没有` : '', w = x => cell(f, x, s.kind, theme)
    if (!v.length) return ['都是空的', '']
    const one = String(v[0])
    if (v.every(x => x === v[0] || String(x) === one)) return [`${v.length > 1 && !lack ? '都是 ' : ''}${w(v[0])}`, gap]
    if (numeric(v[0]) && !word(f, v[0])) {
      if (PER_ROW[`${meta.id}.${c}`] || loose(f.unit)) return [`${num(v.length)} 条有数`, ['单位各行不同，不放在一起算', gap].filter(Boolean).join('，')]
      const nil = stocks && zeroed(f) ? v.filter(x => Number(x) === 0).length : 0, n = ascend(v.map(Number).filter(x => !nil || x !== 0))
      if (!n.length) return ['都是 0', gap]
      const mid = n.length % 2 ? n[n.length >> 1] : (n[n.length / 2 - 1] + n[n.length / 2]) / 2, range = `${w(n[0])} ～ ${w(n.at(-1))}`
      return stocks ? [el('span', {}, el('i', {}, '中位数 '), w(mid)), [range, nil ? `${num(nil)} 条写的是 0，当成没有` : '', gap].filter(Boolean).join('，')] : [range, gap]
    }
    const kinds = new Map()   // 数不用数有几种，几十列、几千行挨个数很慢；写着字的才数
    for (const x of v) kinds.set(String(x), (kinds.get(String(x)) ?? 0) + 1)
    if (v.every(x => /^\d{8}$/.test(x)) && isDate(c)) { const n = [...kinds.keys()].sort(); return [`${w(n[0])} ～ ${w(n.at(-1))}`, gap] }
    const [top, n] = [...kinds].sort((a, b) => b[1] - a[1])[0]
    return n === 1 ? [`${num(kinds.size)} 个，各不相同`, gap] : [`${num(kinds.size)} 种`, [`最多的是 ${w(top).slice(0, 18)}，${num(n)} 条`, gap].filter(Boolean).join('，')]
  }

  /** 右边那一栏：这一行的每一列，名字、字段名、数。 */
  async function slip(i, asked = false) {
    picked = i
    told = null
    card.hidden = false
    busy()
    card.classList.remove('whole')
    const x = rows[i], w = who(x), code = s.code ? x[r.columns.indexOf(s.code)] : null
    root.querySelectorAll('tbody tr').forEach((n, j) => n.setAttribute('aria-selected', String(j === i)))
    const list = (columns, row) => el('dl', {}, columns.filter(c => F.has(c) && !isTech(c)).map(c => { const f = F.get(c), v = row[columns.indexOf(c)]
      return el('div', { class: c === focus ? 'hit' : null }, el('dt', { title: f.note || null }, nameOf(f), el('code', {}, c)), el('dd', {}, show(c, row, columns), word(f, v) ? el('code', { title: '库里写的' }, text(v)) : null, loose(f.unit) && c !== loosely && numeric(v) && !unitOf(c, row, columns) ? el('small', {}, '单位各行不同') : null)) }))
    // 把这一行连成一句话：没学过数据库的人，念一遍就知道一行说的是什么
    const cols = choose(meta, rows, r.columns, focus, 5, known.map(c => c.field), tag()), at = c => x[r.columns.indexOf(c)]
    const read = `${solo && lines ? `${whose()} ` : ''}${lines ? '' : last ? `${when({ t: e }, s.date && at(s.date) ? at(s.date) : last)}，` : ''}${w.name}：${cols.filter(c => at(c) !== null && at(c) !== '').map(c => { const v = show(c, x); return numeric(at(c)) || word(F.get(c), at(c)) ? `${nameOf(F.get(c))} ${v}` : /[，。、；：]/.test(v) || v.length > 12 ? `${nameOf(F.get(c))}「${v}」` : `${nameOf(F.get(c))} ${v}` }).join('，')}。`
    const go = known.find(c => perStock(c) && c.all && c.field === focus) ?? known.find(c => perStock(c) && c.all)
    const link = !code || lines || s.kind === 'snapshot' ? null : s.kind === 'event' ? el('a', { class: 'btn', href: tableHref(meta.id, focus, { k: String(code) }) }, `看${w.name}别的记录`) : go && /^\d{6}\.(SH|SZ|BJ)$/.test(code) ? el('a', { class: 'btn', href: itemHref(go, code) }, icon('chart'), `看${w.name}的${go.name}走势`)
      : onPick ? el('button', { type: 'button', class: 'btn', onclick: () => onPick(code, focus) }, icon('chart'), book ? '看它的走势' : '看它这几天的走势') : null
    const more = whole || !rest && !code ? '' : el('p', { class: 'why-1' }, '别的列正在读')
    card.replaceChildren(none < 0 ? el('button', { type: 'button', class: 'lk back', onclick: () => { picked = none; draw(); card.querySelector('h2')?.scrollIntoView({ block: 'nearest' }) } }, '回到全部') : '', el('h2', {}, el('b', {}, w.name), '这一行说的是'), cols.length ? el('p', { class: 'read-1' }, read, ' ', el('button', { type: 'button', class: 'lk', onclick: ev => copy(read, ev.currentTarget) }, el('span', { class: 'lbl' }, '复制这句话'))) : '', link ? el('p', { class: 'acts' }, link) : '', list(r.columns, x), more)
    card.scrollTop = 0
    if (asked && innerWidth <= 980) card.scrollIntoView({ block: 'start', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' })
    if (whole || rest || !code) return
    // 大表先只读了几列：把这一行剩下的列补上
    card.setAttribute('aria-busy', 'true')
    const full = await state.db.query(meta.id, { ...(s.date ? { start: String(x[r.columns.indexOf(s.date)] ?? last), end: String(x[r.columns.indexOf(s.date)] ?? last) } : {}), codes: [String(code)] }).then(q => Object.assign(q, clean(q.columns, q.rows)), () => null)
    const same = full?.rows.find(y => (s.key ?? []).every(k => r.columns.indexOf(k) < 0 || String(y[full.columns.indexOf(k)]) === String(x[r.columns.indexOf(k)])))
    if (!alive() || picked !== i || rows[i] !== x || !more.isConnected) return
    card.removeAttribute('aria-busy')
    if (same) { card.querySelector('dl').replaceWith(list(full.columns, same)); more.remove() } else more.textContent = '别的列没读到，再点一下这一行试试'
  }

  async function save(button) {
    const lbl = button.querySelector('.lbl'), old = lbl.textContent
    if (button.getAttribute('aria-busy') === 'true') return
    button.setAttribute('aria-busy', 'true')
    lbl.textContent = '正在下载…'
    try {
      const mine = each1 || whole && (!lines || !!solo || r.total === e.rows), all = mine ? r : await state.db.query(meta.id, { ...(solo ? { codes: [solo], start: since ?? undefined } : {}), ...(last && !lines ? { start: last, end: last } : {}), limit: Infinity })
      const same = [s.code, ...(s.key ?? [])].filter(c => r.columns.includes(c) && all.columns.includes(c)), keyOf = (x, columns) => same.map(c => x[columns.indexOf(c)]).join('|')
      const want = !mine && (!lines || solo) && rows.length < r.rows.length ? new Set(rows.map(x => keyOf(r.was(x), r.columns))) : null   // 表里筛过的，下载的也是筛过的这些行
      const cols = all.columns.filter(c => F.has(c) && !isTech(c)), pickOf = cols.map(c => all.columns.indexOf(c)), file = `${solo ? `${whose()}_` : ''}${e.name}${each1 ? '_每个指标最近一期' : last ? `_${last}` : ''}.csv`.replace(/[\\/:*?"<>|\s]+/g, '')
      // 单位每行不同的：名称、单位各加一列，不然光看数不知道是什么
      const code = x => String(x[all.columns.indexOf(s.code)] ?? ''), extra = book ? [['名称', x => called(code(x))], ['单位', x => units?.get(code(x)) ?? '']] : []
      download(file, toCSV([...cols.map(c => { const f = F.get(c); return `${nameOf(f)}${f.unit && f.unit !== '—' && c !== loosely ? `（${f.unit}）` : ''}` }), ...extra.map(x => x[0])], (mine ? rows.map(r.was) : want ? all.rows.filter(x => want.has(keyOf(x, all.columns))) : all.rows).map(x => [...pickOf.map(i => x[i]), ...extra.map(e => e[1](x))])))
      announce(`已下载 ${file}`)
      lbl.textContent = '已下载'
    } catch (err) { lbl.textContent = `没下载成：${err.message}` }
    button.removeAttribute('aria-busy')
    setTimeout(() => { if (button.isConnected) lbl.textContent = old }, 2500)
  }
}
