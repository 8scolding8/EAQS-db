// 首页最上面两块：左边是全市场现在怎样，右边是数据库现在怎样（最近更新、最近检查、哪几张表用之前要看一眼）。
// 每一样都能点进去：柱子进这一档的股票，日子进那一天，行业进这个行业的全部股票，数进它自己的那一页。
import { el, icon, num, day } from '../ui.js'
import { verdict } from '../model.js'
import { scale, written, versus, short, signed, tone, when, brief, weekday, asWhole, sumUp, fixed } from '../figures.js'
import { splitter } from '../market.js'
import { spark, hint, counted } from '../pieces.js'
import { picked, lately, timeText } from '../track.js'
import { itemHref, manyHref, tableHref, keyOf } from '../state.js'

const RISE = 'daily.pct_chg', SECTOR = 'sw_daily.pct_change'
/** 指数下面那一排：[哪几个数, 叫什么]。清单里没有的（换了库、裁剪过的库）不占地方。 */
const KEYS = [['daily.amount', '股票成交额'], ['margin_mkt_d.total_balance', '两融余额'], ['moneyflow_mkt_dc.net_amount', '大盘主力净流入'], ['daily_basic.pe_ttm', '市盈率中位数'], ['daily_basic.pb', '市净率中位数']]
const LIMITS = [['涨停股票', '涨停', 'up'], ['跌停股票', '跌停', 'down']]

export function overview(state) {
  const left = market(state)
  return el('div', { class: `ov${left ? '' : ' alone'}` }, left, database(state))
}

// ---------------------------------------------------------------- 全市场

function market(state) {
  const find = key => state.items.find(c => keyOf(c) === key && c.has), rise = find(RISE), a = rise?.all?.bars ? rise.all : null
  const list = state.items.filter(c => c.table === 'index_daily' && c.field === 'close' && c.series?.length > 1), keys = KEYS.map(([k, name]) => [find(k), name]).filter(([c]) => c?.series?.length)
  if (!a && !list.length && !keys.length) return null
  const at = a?.day ?? list[0]?.series.at(-1)[0] ?? keys[0][0].series.at(-1)[0]
  return el('section', { class: 'ov-m', 'aria-labelledby': 'ov-m' },
    el('h2', { id: 'ov-m' }, '全市场', el('time', {}, `${day(at)} ${weekday(at)}`), a ? el('a', { class: 'go', href: manyHref(rise) }, `全部 ${num(a.rows)} 只股票`, icon('right')) : null),
    a ? el('div', { class: 'ov-a' }, counts(a, rise), bars(a, rise), a.days?.length > 1 ? daily(a, rise) : null) : null,
    list.length ? el('ul', { class: 'ov-i', 'aria-label': '主要指数' }, list.map(c => el('li', {}, index1(c)))) : null,
    keys.length ? el('ul', { class: 'ov-k', 'aria-label': '全市场的几个数' }, keys.map(([c, name]) => el('li', {}, key1(c, name, at))), limits(state)) : null,
    sectors(find(SECTOR), rise))
}

/** 几只涨、几只跌、几只没变。 */
const counts = (a, c) => {
  const [, up, down, flat] = a.days?.at(-1) ?? [], one = (word, n, t, s) => el('div', { class: t }, el('dt', {}, word), el('dd', {}, el('a', { href: manyHref(c, 'all', { s }) }, el('b', {}, num(n)), ' 只')))
  return el('dl', { class: 'ov-n' }, one('涨', up, 'up', ''), one('跌', down, 'down', keyOf(c)), flat ? el('div', { class: 'flat' }, el('dt', {}, '没变'), el('dd', {}, `${num(flat)} 只`)) : null)
}

/** 涨跌幅各段有几只。档怎么分照 config/site/market.csv，和点进去那一页是同一把尺。 */
function bars(a, c) {
  const { bands } = splitter(a.edges, a.bars.length > a.edges.length ? [0] : [], true), top = Math.max(...a.bars), end = bands.length - 1
  const say = ({ lo, hi, side }) => { if (!side) return ['没变', '没变']; const [x, y] = side > 0 ? [lo, hi] : [-hi, lo === null ? null : -lo], w = side > 0 ? '涨' : '跌'; return [y === null ? `${x} 以上` : x ? `${x}～${y}` : `${y} 以内`, y === null ? `${w} ${x}% 以上` : `${w} ${x}～${y}%`] }
  return el('figure', { class: 'ov-b' }, el('figcaption', {}, '涨跌幅各段有多少只，单位 %'),
    el('ol', { style: `--n:${bands.length}` }, bands.map((b, i) => { const [label, full] = say(b), n = a.bars[i], t = ['down', 'flat', 'up'][b.side + 1]
      return el('li', {}, el(n ? 'a' : 'span', { class: t, ...(n ? { href: manyHref(c, 'all', { b: i }), 'aria-label': `${full}，${num(n)} 只` } : {}) }, el('span', { class: 'tk' }, el('b', {}, num(n)), el('i', { style: `--f:${(n / top).toFixed(4)}` })), el('small', {}, label))) })))
}

/** 最近几天，每天几只涨、几只跌：零线往上是涨，往下是跌，同一把尺。 */
function daily(a, c) {
  const top = Math.max(...a.days.flatMap(d => [d[1], d[2]])), last = a.days.slice(-10)
  return el('figure', { class: 'ov-d' }, el('figcaption', {}, `最近 ${last.length} 天，每天几只涨跌`),
    el('ol', { style: `--n:${last.length}` }, last.map(([d, up, down, flat], i) => el('li', {}, hint(el('a', { href: manyHref(c, 'all', { d: d === a.day ? '' : d }), 'aria-label': `${day(d)}，涨 ${num(up)} 只，跌 ${num(down)} 只` },
      el('span', { class: 'tk', 'aria-hidden': 'true' }, el('i', { class: 'up', style: `--f:${(up / top).toFixed(4)}` }), el('i', { class: 'down', style: `--f:${(down / top).toFixed(4)}` })), el('time', { class: i && i < last.length - 1 ? 'mid' : null }, day(d).slice(5))),
    () => [`${day(d)} ${weekday(d)}`, `涨 ${num(up)} 只，跌 ${num(down)} 只，没变 ${num(flat)} 只`])))))
}

/** 一个指数：名字、点位、涨跌、走势。 */
function index1(c) {
  const l = c.series, [t, v] = l.at(-1), k = scale(c, v, l.map(x => x[1])), w = versus(c, l)
  return hint(el('a', { href: itemHref(c) }, el('span', { class: 'n' }, c.name), el('b', {}, k.f(v)), el('span', { class: 'd' }, el('em', { class: tone(w?.dir ?? 0) }, w ? short(w) : ''), spark(l, w?.dir))), () => [c.name, c.plain, `${when(c, t)}，${k.f(v)} ${k.u}`])
}

/** 一个数：叫什么、多少、比前一天。日期和大家不一样的写出来。 */
function key1(c, name, at) {
  const x = c.every ? asWhole(c) : c, l = c.series, [t, v] = l.at(-1), k = scale(c, v, [v]), w = versus(x, l), both = signed(c)
  return hint(el('a', { href: itemHref(c) }, el('span', { class: 'n' }, name, t !== at ? el('time', {}, brief(c, t)) : null), el('span', { class: 'v' }, el('b', { class: both ? tone(v) : null }, written(c, k, v)), el('small', {}, k.u)),
    w ? el('span', { class: 'd' }, both ? `${w.than} ${written(c, k, w.was)}` : [`比${w.than} `, el('em', { class: tone(w.dir) }, short(w))]) : null),
  () => [`${c.every ? '全部股票的' : ''}${c.name}${sumUp(c) ? `，${sumUp(c)}` : ''}`, c.plain, `${when(c, t)}，${written(c, k, v)} ${k.u}`])
}
/** 涨停、跌停各几只：来源只给名单，没有历史，不和前一天比。 */
function limits(state) {
  const l = LIMITS.map(([name, word, t]) => [state.items.find(c => c.name === name && c.count), word, t]).filter(([c]) => c)
  return l.length ? el('li', {}, el('div', {}, el('span', { class: 'n' }, l.map(x => x[1]).join('、')), el('span', { class: 'v' }, l.map(([c, word, t]) => el('a', { href: itemHref(c), 'aria-label': `${word} ${counted(c)}` }, el('b', { class: t }, num(c.count)))), el('small', {}, '只')), el('span', { class: 'd' }, '不含 ST'))) : null
}

/** 申万一级行业，从涨得最多到跌得最多。颜色深浅按涨跌多少，点开是这个行业的全部股票。 */
function sectors(c, rise) {
  const l = c?.all?.list?.filter(x => x[2] !== null)
  if (!l?.length || !rise?.all) return null
  const most = Math.max(1, ...l.map(x => Math.abs(x[2])))
  return el('div', { class: 'ov-s' }, el('p', { class: 'cap' }, el('span', {}, `${l.length} 个申万一级行业的涨跌`), el('a', { class: 'go', href: itemHref(c) }, '放在一张表里', icon('right'))),
    el('ul', {}, l.map(([, name, v]) => el('li', {}, el('a', { href: manyHref(rise, 'all', { in: name }), class: tone(v), style: `--p:${(12 + 40 * Math.abs(v) / most).toFixed(0)}%`, title: `${name} ${v > 0 ? '+' : ''}${fixed(v, 2)}%，点开看里面每一只` }, el('span', {}, name), el('b', {}, `${v > 0 ? '+' : ''}${fixed(v, 2)}%`))))))
}

// ---------------------------------------------------------------- 数据库

function database(state) {
  const { summary: s, tables } = state.index, u = s.last_update, k = s.last_check, idle = u?.utc ? Math.floor((Date.now() - Date.parse(u.utc)) / 864e5) : 0
  const care = tables.filter(t => t.rows && picked(t, 'part')), late = tables.filter(t => t.rows && picked(t, 'late')), wait = tables.filter(t => picked(t, 'unchecked', k?.utc)).length, none = tables.length - s.with_data
  const line = (name, ...x) => el('div', {}, el('dt', {}, name), el('dd', {}, x)), names = l => [l.slice(0, 3).map((t, i) => [i ? '、' : '', el('a', { href: tableHref(t.id) }, t.name.replace(/（.*?）/g, ''))]), l.length > 3 ? ' 等' : '']
  return el('section', { class: 'ov-q', 'aria-labelledby': 'ov-q' },
    el('h2', { id: 'ov-q' }, '数据库', el('a', { class: 'go', href: '#/quality' }, '每张表什么时候更新、检查的', icon('right'))),
    el('dl', { class: 'ov-l' },
      line('数据到', el('b', {}, day(s.data_end)), ` ${weekday(s.data_end)}`),
      u ? line('最近更新', el('b', {}, timeText(u.utc)), ' UTC', el('span', { class: u.ok === false ? 'st bad' : 'st good' }, u.ok === false ? '没有成功' : '成功'), el('small', {}, [idle >= 3 ? `之后 ${num(idle)} 天没有更新` : '', u.fails?.length ? `有 ${u.fails.length} 张表没更新成` : '', u.revised_cells ? `来源改过的旧数跟着改了 ${num(u.revised_cells)} 处` : ''].filter(Boolean).join('，'))) : line('最近更新', '还没有更新过'),
      k ? line('最近检查', el('b', {}, timeText(k.utc)), ' UTC', el('small', {}, wait ? `${num(s.with_data - wait)} 张表查过，${num(wait)} 张取完还没检查` : `${num(s.with_data)} 张有数据的表都查过`)) : line('最近检查', '还没有检查过')),
    arrivals(state.index),
    el('dl', { class: 'ov-l' },
      line('能取数', el('b', {}, num(s.with_data)), ' 张表', el('small', {}, `一共 ${num(s.rows)} 行${none ? `，另有 ${num(none)} 张还没下载` : ''}`)),
      care.length ? line('有几处不能用', el('a', { href: '#/quality?s=part' }, el('b', {}, num(care.length)), ' 张'), el('small', {}, names(care))) : null,
      late.length ? line('该到没到', el('a', { href: '#/quality?s=late' }, el('b', {}, num(late.length)), ' 张'), el('small', {}, names(late))) : null,
      (s.failover ?? []).map(n => line('换了来源', el('small', {}, n)))))
}

/** 每天更新的表，最近每个交易日到了几张、还有几张没到。 */
function arrivals(index) {
  const by = new Map()
  for (const t of index.tables) for (const x of lately(t, index)) { const d = by.get(x.d) ?? by.set(x.d, { has: 0, rest: 0, no: [] }).get(x.d); if (x.is === 'has') d.has++; else if (x.is === 'rest') d.rest++; else if (['miss', 'wait'].includes(x.is)) d.no.push(t.name) }
  const l = [...by].filter(([, d]) => d.has > d.rest).slice(-9), all = index.tables.filter(t => lately(t, index).length).length
  const from = l.findIndex(([, d]) => d.has > all / 2), days = from < 0 ? [] : l.slice(from)
  if (days.length < 2) return null
  return el('div', { class: 'ov-t' }, el('p', { class: 'cap' }, `每天更新的 ${num(all)} 张表，哪天到了几张`),
    el('table', {}, el('caption', { class: 'sr' }, '最近每个交易日到了几张表、几张没到'),
      el('thead', {}, el('tr', {}, el('td', {}), days.map(([d]) => el('th', { scope: 'col' }, day(d).slice(5))))),
      el('tbody', {}, el('tr', {}, el('th', { scope: 'row' }, '到了'), days.map(([, d]) => el('td', {}, num(d.has)))),
        el('tr', { class: 'no' }, el('th', { scope: 'row' }, '没到'), days.map(([, d]) => (d.no.length ? hint(el('td', { class: 'has' }, num(d.no.length)), () => [`没到的 ${d.no.length} 张`, d.no.join('、')]) : el('td', {}, '0')))))))
}
