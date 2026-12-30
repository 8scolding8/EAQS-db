// 搜索结果：最像的那个直接把数放大给出来，不用再点一次；右边是别的可能、整张表、表里的列。
import { el, icon, announce } from '../ui.js'
import { row, big, verdict, standIn, periodOf, ledger, marked, counted, rawTag } from '../pieces.js'
import { createSheet } from '../sheet.js'
import { perStock } from '../finder.js'
import { itemHref, tableHref, themeHref, manyHref, itemOf, keyOf } from '../state.js'
import { glance } from './many.js'
import { asked, askedOnce, askedSay, notAlone, ofDay } from '../asked.js'
import { when, scale, written } from '../figures.js'
import { tableList } from './theme.js'
import { weigh } from '../eaqs-data.js'
import { isEmpty } from '../roles.js'
import { ROWS } from '../market.js'

export const EXAMPLES = ['市盈率', '两融余额', '涨停股票', '银行股的市净率', '10年国债', '龙虎榜']

/** 说的是一种数、没写是谁的，给全部股票；写了名字的才给那一只。tell({ theme })：答案在哪一类，顶上哪一类跟着亮。 */
export function renderFind(main, state, q, tell = () => {}) {
  const { finder } = state, end = state.index.summary.data_end
  let here = null
  const draw = () => {
    const r = finder.find(q, 60)
    tell({ theme: r?.items[0]?.theme ?? (r?.tables[0] ? finder.themesOf(r.tables[0].id)[0] : null) })
    if (!r || !(r.items.length || r.fields.length || r.tables.length)) return nothing(main, q, r ?? {})
    const words = r.words, chosen = r.stock?.code ?? null, codeOf = c => (chosen && perStock(c) ? chosen : c.code)
    if (r.stock && !words.length) return person(main, state, r)
    const top = r.whose ? itemOf(state, keyOf(r.items[0]), r.whose.code) : r.items[0], all = top?.every && !(chosen && perStock(top)), rest = r.items.slice(1, 11), tables = r.tables.filter(t => t.id !== top?.table).slice(0, 6), fields = r.fields.filter(f => f.t.rows).slice(0, 8)
    main.replaceChildren(el('div', { class: 'res' },
      el('section', { class: 'ans', 'aria-label': '最像的一个' }, eachOf(state, r), r.fixed ? el('p', { class: 'mend' }, `没有「${r.fixed.from}」，按「${r.fixed.to}」找的`) : null,
        r.stocks.length > 1 && r.stock.name !== q.trim() ? el('p', { class: 'mend' }, '说的是', el('b', {}, r.stock.name), '吗？也可能是：', r.stocks.slice(1, 5).map((s, i) => [i ? '、' : '', el('a', { href: `#/?q=${encodeURIComponent([s.name, ...words].join(' '))}` }, s.name)])) : null,
        top?.all && (all || r.wide !== undefined && !chosen) ? glance(state, top, r.wide ?? 0, words, r.sector, r.time) : top ? answer(state, top, codeOf(top), words, end, r.stock, r.time) : [r.time ? el('p', { class: 'mend' }, `下面是库里最近的，没有按「${r.time.join('')}」找。`) : null, guess(state, r, words)]),
      el('div', { class: 'others' },
        rest.length ? [el('h2', {}, '也可能是这些'), el('div', { class: 'rows' }, rest.map(c => row(state, c, { code: codeOf(c), own: chosen ? r.stock.name : '', solo: chosen && soloOf(state, c) ? r.stock : null, words, date: `${end.slice(4, 6)}-${end.slice(6)}` })))] : null,
        tables.length ? [el('h2', {}, '整张表'), tableList(tables, x => marked(x, words))] : null,
        fields.length ? [el('h2', {}, '表里的列'), el('ul', { class: 'tabsl' }, fields.map(f => el('li', {}, el('a', { href: tableHref(f.table, f.field) },
          el('b', {}, marked(f.name, words)), el('em', {}, f.unit === '—' ? '' : f.unit), el('span', {}, `在「${f.t.name}」里`)))))] : null)))
  }
  draw()
  tellReader(main)
  // 股票名单是搜索框有了焦点才读的：链接直接打开搜索结果时，名单到了再搜一遍
  here = main.firstChild
  state.people().then(ok => { if (ok && main.firstChild === here) draw() })
  return null
}

let hush = 0
/** 用读屏的人打完字也要知道搜到了什么：停下打字以后念一句最像的那个。 */
function tellReader(main) {
  clearTimeout(hush)
  hush = setTimeout(() => {
    const h = main.querySelector('.res .ttl, .whois .ttl, .void h1'), v = main.querySelector('.ans .big')
    if (h) announce(`${h.classList.contains('none') ? '' : '最像的是 '}${[...h.childNodes].map(n => n.textContent).join(' ')}${v ? `，${v.textContent}` : ''}`)
  }, 900)
}

/** 最像的那个是常用指标：名字、说明、大数字、每天的数，下面两个按钮。 */
function answer(state, c, code, words, end, stock, time) {
  const solo = stock && soloOf(state, c) ? stock : null   // 「茅台股东户数」：这张表里一只股票有好几条记录，只列茅台的
  const who = solo?.name ?? state.who(c, code), href = itemHref(c, code)
  const head = [el('h1', { class: 'ttl', tabindex: '-1' }, who ? el('span', { class: 'whose' }, who) : null, marked(c.name, words), rawTag(c)), c.plain ? el('p', { class: 'say-1' }, c.plain) : null].filter(Boolean)
  const once = c.stand ? askedOnce(time, c, periodOf(c.stand.event), c.stand.day) : null
  if (c.stand) return [head, once ? el('p', { class: 'mend' }, once) : null, el('div', { class: 'hold' }, standIn(c)), el('p', { class: 'acts' }, el('a', { class: 'btn', href: themeHref(c.theme) }, `看${c.theme}里现在有的`))]
  if (!c.has) return [head, el('p', { class: 'none' }, '现在取不到'), el('p', { class: 'why-1' }, `「${c.name}」已经登记在库里，数据还没有下载，所以没有最新的数。`), el('p', { class: 'acts' }, el('a', { class: 'btn', href: themeHref(c.theme) }, `看${c.theme}里现在有的`))]
  // 这只股票在表里一条记录也没有时，「看它的全部记录」就收起来
  const own = solo ? el('a', { class: 'btn primary', href: tableHref(c.table, c.field, { k: solo.code }) }, `看${solo.name}的全部记录`, icon('right')) : null
  if (!c.series && !c.other && !perStock(c)) return [head, el('p', { class: 'means' }, el('span', {}, '一行是什么'), c.t?.row || '—'), !solo && c.day ? late(asked(time, c, [c.day]), c, c.day) : null,
    peek(state, c.table, c.field, solo?.code, () => { if (own) own.hidden = true }),
    el('p', { class: 'acts' }, own,
      el('a', { class: solo ? 'btn' : 'btn primary', href }, c.count ? `${solo ? '看最近一天全部' : '看全部'} ${counted(c)}` : '打开这张表', solo ? null : icon('right')))]
  // 说了时间的：手上有那一期就给那一期，没有就写明
  const hold = el('div', { class: 'hold' }), fill = all => { const a = asked(time, c, all.map(x => x[0])), s = a?.at ? all.slice(0, all.findIndex(x => x[0] === a.at) + 1) : all, z = all.at(-1), k = a?.at && scale(c, z[1])
    go.hidden = !s.length
    if (a?.at && s.length) whole?.setAttribute('href', manyHref(c, 'all', { d: a.at }))   // 说了去年的，全部股票也开在去年那一期
    hold.replaceChildren(...(s.length ? [a?.at ? el('p', { class: 'mend' }, `这是 ${ofDay(when(c, a.at))}。最近一${/^\d{8}$/.test(z[0]) && c.t?.kind !== 'report' && !a.far ? '天' : '期'}是 ${when(c, z[0])}，${written(c, k, z[1])}${k.u ? ` ${k.u}` : ''}。`) : late(a, c, z[0], true), notAlone(time, c) ? el('p', { class: 'mend' }, notAlone(time, c)) : null, el('a', { class: 'hit', href, 'data-k': `${c.table}.${c.field}|${code}`, 'aria-label': `打开 ${who} ${c.name}` }, big(c, s)), verdict(c, s, a?.at ? null : end), ...ledger(c, s, { small: true })]
    : [el('p', { class: 'none' }, '没有这个数'), el('p', { class: 'why-1' }, ROWS[c.table]?.[2] ?? `${who || '它'}在库里没有「${c.name}」。`)]).filter(Boolean)) }
  const go = el('a', { class: 'btn primary', href }, '看走势、取数代码', icon('right')), whole = c.all ? el('a', { class: 'btn', href: manyHref(c) }, `看${perStock(c) ? '全部股票' : c.all.whole}`) : null
  const got = state.series.recent(c, code)
  if (Array.isArray(got)) fill(got)
  else { hold.append(el('p', { class: 'big busy' }, el('b', {}, '····'))); got.then(fill, err => hold.replaceChildren(el('p', { class: 'why-1' }, `没读到：${err.message}`))) }
  return [head, hold, el('p', { class: 'acts' }, go, whole)]
}

/** 说的时间对不上手上这一期：答案上面写一句。 */
const late = (a, c, last, big = false) => (a && !a.at ? el('p', { class: 'mend' }, askedSay(a, c, last, { big, first: c.t?.first, own: !c.code || !c.series })) : null)

/** 这张表里一只股票有好几条记录（股东户数、分红），能只列一只的。 */
const soloOf = (state, c) => c.has && !c.every && !c.series && keyed(state, c.table)

/** 「银行 市净率」给的是行业整体一个数；要的也可能是每一只银行股，放一个去处。 */
function eachOf(state, r) {
  const w = r.wide === undefined && !r.stock && r.items[0] && !perStock(r.items[0]) ? r.words.find(state.finder.tradeOf) : null, more = w && r.words.filter(x => x !== w).join(' ')
  const c = more ? state.finder.find(`所有股票 ${more}`)?.items[0] : null
  return c && perStock(c) ? el('p', { class: 'mend' }, '要看每一只的？', el('a', { href: `#/?q=${encodeURIComponent(`${w}股 ${more}`)}` }, `${w}股各自的${more}`)) : null
}

const TAKE = 4 * 1000 * 1000
/** 榜单、整张表：先看排在前面的五行。停下打字三分之一秒才读；文件太大的不读，只留下面的按钮。 */
function peek(state, id, field, one = null, onEmpty = null) {
  const box = el('div', { class: 'peek-t' }, el('div', { class: 'skel', 'aria-hidden': 'true' }, Array.from({ length: 5 }, () => el('span'))))
  setTimeout(async () => {
    if (!box.isConnected) return
    const meta = await state.db.table(id).catch(() => null)
    if (!box.isConnected) return
    const last = meta?.files.filter(f => f.rows).map(f => f.last ?? '').sort().at(-1), cost = meta ? weigh(meta, meta.files.filter(f => f.rows && (f.last ?? '') === last), meta.fields.filter(f => !isEmpty(f)).slice(0, 12).map(f => f.field)) : 0
    if (!meta || cost > TAKE) return void box.replaceChildren()
    box.replaceChildren(createSheet(state, meta, field, { mini: true, onEmpty, alive: () => box.isConnected, at: { k: one } }).root)
  }, 330)
  return box
}

/** 这张表有没有「哪只股票」那一列：两套列名都认。 */
const keyed = (state, id) => (state.index.fields[id] ?? []).some(f => f[0] === 'ts_code' || f[0] === 'S_INFO_WINDCODE')

/** 没有对得上的常用指标，有对得上的表或列。 */
function guess(state, r, words) {
  const f = r.fields.find(x => x.t.rows), t = r.tables[0], one = id => (r.stock && keyed(state, id) ? r.stock.code : null), who = id => (one(id) ? el('span', { class: 'mine' }, r.stock.name) : null)
  if (f && !(t && words.every(w => t.name.toLowerCase().includes(w)))) return [el('h1', { class: 'ttl', tabindex: '-1' }, who(f.table), marked(f.name, words)), el('p', { class: 'say-1' }, `它是「${f.t.name}」里的一列${f.unit && f.unit !== '—' ? `，单位 ${f.unit}` : ''}。`),
    el('p', { class: 'means' }, el('span', {}, '一行是什么'), f.t.row || '—'), peek(state, f.table, f.field, one(f.table)), el('p', { class: 'acts' }, el('a', { class: 'btn primary', href: tableHref(f.table, f.field, { k: one(f.table) }) }, '打开这张表，看这一列', icon('right')))]
  const x = t ?? r.fields[0].t
  return [el('h1', { class: 'ttl', tabindex: '-1' }, x.rows ? who(x.id) : null, marked(x.name, words)), el('p', { class: 'means' }, el('span', {}, '一行是什么'), x.row || '—'),
    x.rows ? peek(state, x.id, undefined, one(x.id)) : el('p', { class: 'why-1' }, '这张表已经登记，数据还没有下载。'), el('p', { class: 'acts' }, el('a', { class: 'btn primary', href: tableHref(x.id, null, { k: x.rows ? one(x.id) : null }) }, '打开这张表', icon('right')))]
}

/** 只写了一只股票：把能按它看的数全摆出来。 */
function person(main, state, r) {
  const groups = state.finder.themes.map(t => ({ name: t.name, items: t.items.filter(c => perStock(c) && c.has) })).filter(t => t.items.length)
  main.replaceChildren(el('div', { class: 'whois' }, el('h1', { class: 'ttl', tabindex: '-1' }, el('span', { class: 'mine' }, r.stock.name), el('small', {}, `${r.stock.code}　${r.stock.industry ?? ''}`)),
    r.time ? el('p', { class: 'mend' }, `下面都是库里最近的数，不是「${r.time.join('')}」的。写上要哪个数，比如「${r.stock.name}${r.time.join('')}净利润」，有那一期就直接给。`) : null,
    r.stocks.length > 1 ? el('p', { class: 'alt' }, '还是说：', r.stocks.slice(1, 6).map(s => el('a', { href: `#/?q=${encodeURIComponent(s.name)}` }, s.name))) : null),
  el('div', { class: 'wall by-one' }, groups.map(t => el('section', { class: 'grp', 'aria-label': t.name }, el('h2', {}, el('a', { href: themeHref(t.name) }, t.name)), t.items.map(c => row(state, c, { code: r.stock.code, own: r.stock.name }))))))
}

function nothing(main, q, { known = [], near = [], maybe = null }) {
  known = known.filter(x => !/^(股票|个股|a股|公司)$/.test(x))
  const many = /股|公司|哪/.test(q) ? known.slice(0, 1).map(x => `所有股票的${x}`) : []   // 「市盈率低于10的股票」：先去全部股票里排
  const like = [...near.map(s => [s.name, ...known].join(' ')), ...(maybe && !near.length ? [maybe] : [])]
  main.replaceChildren(el('div', { class: 'void' }, el('h1', { class: 'none', tabindex: '-1' }, '没找到'),
    like.length ? el('p', { class: 'why-1' }, '你要找的是不是 ', like.map((x, i) => [i ? '、' : '', el('a', { href: `#/?q=${encodeURIComponent(x)}` }, x)]), '？') : null,
    el('p', { class: 'why-1' }, `库里没有名字带「${q}」的数。换个短一点的叫法试试，或者从上面的分类里找。`),
    known.length && !like.length ? el('p', { class: 'alt' }, '认得的词：', [...known, ...many].map(x => el('a', { href: `#/?q=${encodeURIComponent(x)}` }, x)), '别的词没认出来。要看哪只股票，写全名或代码。') : null,
    el('p', { class: 'alt' }, '可以试试：', EXAMPLES.map(x => el('a', { href: `#/?q=${encodeURIComponent(x)}` }, x)))))
}
