// 首页最上面两块：左边是全市场现在怎样，右边是数据库现在怎样（最近更新、最近检查、哪几张表用之前要看一眼）。
// 每一样都能点进去：柱子进这一档的股票，日子进那一天，行业进这个行业的全部股票，数进它自己的那一页。
import { el, icon, num, day } from '../ui.js'
import { LAYERS } from '../model.js'
import { scale, written, versus, short, signed, tone, when, brief, weekday, asWhole, sumUp, fixed } from '../figures.js'
import { splitter } from '../market.js'
import { spark, hint, counted } from '../pieces.js'
import { picked, frontOf, lately, timeText, lastUpdate, checkedSay } from '../track.js'
import { itemHref, manyHref, tableHref, keyOf } from '../state.js'
import { R } from '../roles.js'

// 每一块用哪张表哪一列写在 config/site/roles.json（roles.js 的 R）：换了表名列名只改那里。清单里没有的（换了库、裁剪过的库）不占地方。
const LIMITS = [['涨停股票', '涨停', 'up'], ['跌停股票', '跌停', 'down']]

export function overview(state) {
  const left = market(state)
  return el('div', { class: `ov${left ? '' : ' alone'}` }, left, database(state))
}

// ---------------------------------------------------------------- 全市场

function market(state) {
  const find = key => state.items.find(c => keyOf(c) === key && c.has), rise = find(R.rise), a = rise?.all?.bars ? rise.all : null
  const list = state.items.filter(c => keyOf(c) === R.index && c.series?.length > 1), keys = R.keys.map(([k, name]) => [find(k), name]).filter(([c]) => c?.series?.length)
  if (!a && !list.length && !keys.length) return null
  const at = a?.day ?? list[0]?.series.at(-1)[0] ?? keys[0][0].series.at(-1)[0]
  return el('section', { class: 'ov-m', 'aria-labelledby': 'ov-m' },
    el('h2', { id: 'ov-m' }, '全市场', el('time', {}, `${day(at)} ${weekday(at)}`), a ? el('a', { class: 'go', href: manyHref(rise) }, `全部 ${num(a.rows)} 只股票`, icon('right')) : null),
    a ? el('div', { class: 'ov-a' }, counts(a, rise), bars(a, rise), a.days?.length > 1 ? daily(a, rise) : null) : null,
    list.length ? el('p', { class: 'cap ov-c' }, el('span', {}, '主要指数'), apart(list[0].series.at(-1)[0], at)) : null,
    list.length ? el('ul', { class: 'ov-i', 'aria-label': '主要指数' }, list.map(c => el('li', {}, index1(c)))) : null,
    keys.length ? el('ul', { class: 'ov-k', 'aria-label': '全市场的几个数' }, keys.map(([c, name]) => el('li', {}, key1(c, name, at))), limits(state, at)) : null,
    sectors(find(R.sectors), rise, at))
}

/** 这一块的日子和最上面那个不一样：写出来，免得以为是同一天。 */
const apart = (d, at) => (d === at ? null : el('time', { class: 'ov-day' }, `${day(d)}，和上面不是同一天`))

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
function limits(state, at) {
  const l = LIMITS.map(([name, word, t]) => [state.items.find(c => c.name === name && c.count), word, t]).filter(([c]) => c)
  return l.length ? el('li', {}, el('div', {}, el('span', { class: 'n' }, l.map(x => x[1]).join('、'), l[0][0].day && l[0][0].day !== at ? el('time', {}, brief(l[0][0], l[0][0].day)) : null), el('span', { class: 'v' }, l.map(([c, word, t]) => el('a', { href: itemHref(c), 'aria-label': `${word} ${counted(c)}` }, el('b', { class: t }, num(c.count)))), el('small', {}, '只')), el('span', { class: 'd' }, '不含 ST'))) : null
}

/** 申万一级行业，从涨得最多到跌得最多。颜色深浅按涨跌多少，点开是这个行业的全部股票。 */
function sectors(c, rise, at) {
  const l = c?.all?.list?.filter(x => x[2] !== null)
  if (!l?.length || !rise?.all) return null
  const most = Math.max(1, ...l.map(x => Math.abs(x[2])))
  return el('div', { class: 'ov-s' }, el('p', { class: 'cap' }, el('span', {}, `${l.length} 个申万一级行业的涨跌`, apart(c.all.day, at)), el('a', { class: 'go', href: itemHref(c) }, '放在一张表里', icon('right'))),
    el('ul', {}, l.map(([, name, v]) => el('li', {}, el('a', { href: manyHref(rise, 'all', { in: name }), class: tone(v), style: `--p:${(12 + 40 * Math.abs(v) / most).toFixed(0)}%`, title: `${name} ${v > 0 ? '+' : ''}${fixed(v, 2)}%，点开看里面每一只` }, el('span', {}, name), el('b', {}, `${v > 0 ? '+' : ''}${fixed(v, 2)}%`))))))
}

// ---------------------------------------------------------------- 数据库

/** 全部数据表那一页，三层各从哪个入口进。 */
const WAY = { 规范层: '', 应用层: '?by=app', 贴源层: '?by=src' }

function database(state) {
  const { summary: s, tables } = state.index, u = lastUpdate(state.index), k = s.last_check?.utc ? s.last_check : null, idle = u ? Math.floor((Date.now() - Date.parse(u.utc)) / 864e5) : 0
  const care = tables.filter(t => t.rows && picked(t, 'part')), src = care.filter(t => t.layer === '贴源层').length, late = tables.filter(t => t.rows && picked(t, 'late')), front1 = frontOf(state.index), stop = tables.filter(t => picked(t, 'stop', null, front1)), none = tables.length - s.with_data
  const front = tables.filter(t => t.layer !== '贴源层' && t.rows && t.stage === '正式'), rest = tables.filter(t => t.layer !== '贴源层' && t.rows && t.stage !== '正式')
  const line = (name, ...x) => el('div', {}, el('dt', {}, name), el('dd', {}, x)), names = l => [l.slice(0, 3).map((t, i) => [i ? '、' : '', el('a', { href: tableHref(t.id) }, t.name.replace(/（.*?）/g, ''))]), l.length > 3 ? ' 等' : '']
  return el('section', { class: 'ov-q', 'aria-labelledby': 'ov-q' },
    el('h2', { id: 'ov-q' }, '数据库', el('a', { class: 'go', href: '#/quality' }, '每张表什么时候更新、检查的', icon('right'))),
    el('dl', { class: 'ov-l' },
      line('数据到', el('b', {}, day(s.data_end)), ` ${weekday(s.data_end)}`, s.demo ? el('small', {}, `演示版不再更新；${num(rest.length)} 张试算的多数停在 ${day(s.trial_end)}`) : rest.length ? el('small', {}, `每天更新的 ${num(front.length)} 张到这一天；另外 ${num(rest.length)} 张是试算的，多数停在 ${day(s.trial_end)}`) : null),
      u ? line('最近更新', el('b', {}, timeText(u.utc)), ' 北京时间', el('span', { class: u.ok === false ? 'st bad' : 'st good' }, u.ok === false ? '没有成功' : '成功'), el('small', {}, [idle >= 3 ? `之后 ${num(idle)} 天没有更新` : '', u.fails?.length ? `有 ${u.fails.length} 张表没更新成` : '', u.revised_cells ? `来源改过的旧数跟着改了 ${num(u.revised_cells)} 处` : ''].filter(Boolean).join('，'))) : line('最近更新', '还没有更新过'),
      k ? line('最近检查', el('b', {}, timeText(k.utc)), ' 北京时间', el('small', {}, checkedSay(state.index))) : line('最近检查', '还没有检查过')),
    s.demo ? null : arrivals(state.index),
    el('dl', { class: 'ov-l' },
      ...Object.keys(LAYERS).map(k => [k, s.layers?.[k]]).filter(x => x[1]).map(([k, x]) => line(k, el('a', { href: `#/tables${WAY[k]}` }, el('b', {}, num(x.tables)), ' 张表'), el('small', {}, k === '贴源层' && none ? `有数据的 ${num(x.tables - none)} 张，${num(x.rows)} 行` : `${num(x.rows)} 行`))),
      care.length ? line('有几处不能用', el('a', { href: '#/quality?l=all&s=part' }, el('b', {}, num(care.length)), ' 张'), el('small', {}, names(care), src ? `。其中 ${num(src)} 张是贴源层的来源表` : '')) : null,
      late.length && !s.demo ? line('该到没到', el('a', { href: '#/quality?l=all&s=late' }, el('b', {}, num(late.length)), ' 张'), el('small', {}, '最后一次去取时就没取到该有的日子：', names(late))) : null,
      stop.length && !s.demo ? line('停在试跑那次', el('a', { href: '#/quality?l=all&s=stop' }, el('b', {}, num(stop.length)), ' 张'), el('small', {}, `按天的表，还没接着每天更新，多数停在 ${day(s.trial_end)}`)) : null,
      (s.failover ?? []).map(n => line('换了来源', el('small', {}, n)))))
}

/** 每天更新的表，最近每个交易日到了几张、该到没到几张。还没到时候的（周线、第二天才公布的）不算没到，试跑过一次就没再取的，下面另有一行。 */
function arrivals(index) {
  const by = new Map()
  const live = index.tables.filter(t => !t.skip && t.stage === '正式')   // 试算的、试跑的、已经停用的，本来就不每天取，不算进来
  for (const t of live) for (const x of lately(t, index)) { const d = by.get(x.d) ?? by.set(x.d, { has: 0, rest: 0, no: [] }).get(x.d); if (x.is === 'has') d.has++; else if (x.is === 'rest') d.rest++; else if (x.is === 'miss') d.no.push(t.name) }
  const l = [...by].filter(([, d]) => d.has > d.rest).sort(([a], [b]) => (a < b ? -1 : 1)).slice(-9), all = live.filter(t => lately(t, index).length).length
  const from = l.findIndex(([, d]) => d.has > all / 2), days = from < 0 ? [] : l.slice(from)
  if (days.length < 2) return null
  return el('div', { class: 'ov-t' }, el('p', { class: 'cap' }, `正式在更新的 ${num(all)} 张按天的表，每天到了几张、没到几张`),
    el('table', {}, el('caption', { class: 'sr' }, '最近每个交易日到了几张表、几张该到没到'),
      el('thead', {}, el('tr', {}, el('td', {}), days.map(([d]) => el('th', { scope: 'col' }, day(d).slice(5))))),
      el('tbody', {}, el('tr', {}, el('th', { scope: 'row' }, '到了'), days.map(([, d]) => el('td', {}, num(d.has)))),
        el('tr', { class: 'no' }, el('th', { scope: 'row' }, '没到'), days.map(([, d]) => (d.no.length ? hint(el('td', { class: 'has' }, num(d.no.length)), () => [`该到没到的 ${d.no.length} 张`, d.no.join('、')]) : el('td', {}, '0')))))))
}
