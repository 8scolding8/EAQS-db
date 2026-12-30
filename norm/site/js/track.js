// 数据质量页的总表：每张表数据到哪天、最近去取、最近检查；怎么排、怎么筛、怎么搜、下载成什么样。
// 不碰页面（node 里也能用）。每张表的 asked / via / moved / due / late / skip 由 eaqs_db/track.py 写进 index.json。
import { span, verdict, FREQ } from './model.js'
import { R } from './roles.js'

const n = x => Number(x ?? 0).toLocaleString('en-US')
const at = s => (s ? Date.parse(s) : null)

/** 日期写全：2026-12-17、2026-12、2026 年三季度。 */
export function dateText(v) {
  const s = String(v ?? '')
  const q = /^(\d{4})Q([1-4])$/.exec(s)
  if (q) return `${q[1]} 年${'一二三四'[q[2] - 1]}季度`
  if (/^\d{8}$/.test(s)) return `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6)}`
  return /^\d{6}$/.test(s) ? `${s.slice(0, 4)}-${s.slice(4)}` : s
}
/** 该到哪天：财报的表库里写 2026-09-30、该到写三季度，说的是同一天，写成一样的好对着看。 */
export function dueText(t) {
  const q = /^\d{8}$/.test(t.last ?? '') && /^(\d{4})Q([1-4])$/.exec(t.due ?? '')
  return q ? `${q[1]}-${['03-31', '06-30', '09-30', '12-31'][q[2] - 1]}` : dateText(t.due)
}
/** 时刻写法：库里记的是 UTC，页面上一律换成北京时间（早 8 小时，日子会跟着变），旁边写明「北京时间」。人工放进来的文件只记了哪天，没有钟点，不换。 */
export function timeText(s) {
  if (!s) return ''
  if (!/^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}/.test(s)) return s.slice(0, 10)
  const t = Date.parse(/(Z|[+-]\d{2}:?\d{2})$/.test(s) ? s.replace(' ', 'T') : `${s.replace(' ', 'T')}Z`)
  return Number.isNaN(t) ? s.slice(0, 16) : new Date(t + 8 * 36e5).toISOString().slice(0, 16).replace('T', ' ')
}
/** 最近一次更新；一次都没更新过的库（刚建好、只放了文件的）是 null。 */
export const lastUpdate = index => (index.summary.last_update?.utc ? index.summary.last_update : null)
/** 最近一次检查查到了几张：按每张表取数和检查的先后数，检查以后又取过的不算。 */
export function checkedSay(index) {
  const s = index.summary, wait = index.tables.filter(t => picked(t, 'unchecked', s.last_check?.utc)).length
  return wait ? `${n(s.with_data - wait)} 张表查过，${n(wait)} 张取完还没检查` : `${n(s.with_data)} 张有数据的表都查过`
}
/** 最近一轮为什么没去取，短的一句（全句在点开以后）。 */
export const skipText = t => (t.skip ?? '').split(/[：，]/)[0]

/** 最近一次去取带来什么：['加 5,577 行', '改 3 处']；取了没变是「没有变化」，没有明细的照实说。 */
export function movedText(t) {
  const m = t.moved
  if (!t.rows) return ['来源给的是空的']
  if (!m) return ['没记下变了多少']
  const out = [m.add ? `加 ${n(m.add)} 行` : '', m.edit ? `改 ${n(m.edit)} 处` : '', m.drop ? `撤掉 ${n(m.drop)} 行` : ''].filter(Boolean)
  return out.length ? out : [[m.add, m.edit, m.drop].includes(null) ? '没记下变了多少' : '没有变化']
}

/** 最近检查的结果，一句话。 */
export function checkText(t) {
  if (!t.rows) return '没有数据，不用查'
  const k = (t.issues ?? []).length, u = (t.unsure ?? []).length
  if (t.check === 'FAIL') return '没通过'
  if (t.check === 'WARN') return `${k || 1} 处要留意`
  return `没发现问题${u ? `，${u} 项没法判` : ''}`
}

/** 要小心到什么程度，0 最要小心。 */
const CARE = ['fail', 'ask', 'part']
export function careOf(t) {
  if (!t.rows) return 9
  const can = verdict(t).can, i = CARE.indexOf(can)
  return i >= 0 ? i : t.late ? 3 : can === 'late' ? 4 : t.check !== 'OK' ? 5 : 6
}

/** 正式表里最近的那一天：按天更新、还没转正的表，数据早于这一天的就是停在试跑那次。 */
export const frontOf = index => Math.max(0, ...index.tables.filter(t => t.stage === '正式' && t.rows && /^\d{8}$/.test(t.last ?? '')).map(t => span(t.last)?.[1] ?? 0))
/** 只看哪几张。checked 是最近一次检查的时刻，front 是 frontOf。 */
export const PICKS = { part: '有几处不能用', late: '该到没到', stop: '停在试跑那次', unchecked: '取完还没检查' }
export function picked(t, pick, checked, front) {
  if (pick === 'part') return CARE.includes(verdict(t).can)
  if (pick === 'late') return !!t.late
  if (pick === 'stop') return t.freq === '日' && !!t.rows && t.stage !== '正式' && !!t.last && !!front && span(t.last)?.[1] < front
  if (pick === 'unchecked') return !!t.rows && !!t.asked && (!checked || Math.max(at(t.asked), at(t.changed) ?? 0) > at(checked))   // 人工放进来的文件，采的日子早、入库的日子晚
  return true
}

/** 来源抓取的时刻：规范表是它用到的来源里最晚抓的那一批，贴源表就是最近一次去取。 */
export const fetchedOf = t => t.fetched ?? (t.layer === '贴源层' ? t.asked : null)
/** 只看哪一层。默认是平时用的规范层。 */
export const LAYER = { '': '规范层', app: '应用层', src: '贴源层', all: '三层都看' }
export const inLayer = (t, l) => l === 'all' || t.layer === LAYER[l]

// ---------------------------------------------------------------- 排序

const ends = v => span(v)?.[1] ?? null
const OFTEN = Object.keys(FREQ)
const byName = new Intl.Collator('zh-CN')
/** 每一列按什么排。第一次点：名字从 A 到 Z，日期旧的在前，能不能用、检查结果要小心的在前，更新勤的在前。 */
const KEYS = { name: null, can: careOf, last: t => ends(t.last), due: t => ends(t.due), asked: t => at(t.asked), check: t => (t.rows ? (t.check === 'FAIL' ? 0 : t.check === 'WARN' ? 1 : t.unsure?.length ? 2 : 3) : null), freq: t => OFTEN.indexOf(t.freq), fetched: t => at(fetchedOf(t)), loaded: t => at(t.loaded), gone: t => t.gone ?? null }
export function sorted(list, by, desc) {
  const key = KEYS[by] ?? careOf, sign = desc ? -1 : 1
  if (by === 'name') return [...list].sort((a, b) => sign * byName.compare(a.name, b.name))
  // 没有日期的不管正着反着都在最后；一样的保持原来的先后
  return list.map((t, i) => [key(t), i, t]).sort((a, b) => (a[0] === null) - (b[0] === null) || sign * ((a[0] ?? 0) - (b[0] ?? 0)) || a[1] - b[1]).map(x => x[2])
}

// ---------------------------------------------------------------- 搜索、条件

/**
 * 搜表名，也搜一个数的名字。返回 null（没在搜）或 { order: Map 表 → 先后, via: Map 表 → 命中的数的名字, words, fixed }。
 * 表名对上的在前，其次是常用的数、别的列。
 */
export function lookup(finder, q) {
  const r = q.trim() ? finder.find(q, 1000) : null
  if (!q.trim()) return null
  const order = new Map(), via = new Map(), put = id => { if (!order.has(id)) order.set(id, order.size) }
  if (!r) return { order, via, words: [] }
  const named = r.tables.filter(t => r.words.every(w => t.name.toLowerCase().includes(w) || t.id.toLowerCase().includes(w)))
  for (const t of named) put(t.id)
  for (const x of [...r.items, ...r.fields]) {
    put(x.table)
    const list = via.get(x.table) ?? via.set(x.table, []).get(x.table)
    if (!list.includes(x.name)) list.push(x.name)
  }
  for (const t of r.tables) put(t.id)
  // 搜的就是一类的名字（融资融券、利率）：这一类的表全列出来，免得漏掉名字里没有这几个字的
  if (r.words.length === 1 && r.words[0].length > 1) for (const c of finder.themes) if (c.name.toLowerCase().includes(r.words[0])) for (const t of c.tables) put(t.id)
  return { order, via, words: r.words, fixed: r.fixed ?? null }
}

/** 条件写在地址里：q 搜什么、l 哪一层、c 哪一类、s 只看哪几张、by 按哪一列排、desc 反过来、none 列出还没有数据的、o 点开了哪几张。 */
export function read(query) {
  const p = new URLSearchParams(query ?? '')
  return { q: p.get('q') ?? '', l: Object.hasOwn(LAYER, p.get('l') ?? '') ? p.get('l') ?? '' : '', c: p.get('c') ?? '', s: Object.hasOwn(PICKS, p.get('s') ?? '') ? p.get('s') : '', by: Object.hasOwn(KEYS, p.get('by') ?? '') ? p.get('by') : '', desc: p.get('desc') === '1', none: p.get('none') === '1', o: (p.get('o') ?? '').split(',').filter(Boolean) }
}
export function write(f) {
  const p = new URLSearchParams()
  for (const k of ['q', 'l', 'c', 's', 'by']) if (f[k]) p.set(k, f[k])
  for (const k of ['desc', 'none']) if (f[k]) p.set(k, '1')
  if (f.o?.length) p.set('o', f.o.join(','))
  const s = p.toString()
  return s ? `#/quality?${s}` : '#/quality'
}

/** 照条件挑出来、排好的表：{ rows 有数据的, none 还没有数据的, found }。skip：算按钮上的数字时不算它自己那一项。 */
export function choose(index, finder, f, skip = '', found = lookup(finder, f.q)) {
  const checked = index.summary.last_check?.utc, front = frontOf(index)
  const list = index.tables.filter(t => (!found || found.order.has(t.id)) && (skip === 'l' || inLayer(t, f.l)) && (skip === 'c' || !f.c || finder.themesOf(t.id).includes(f.c)) && (skip === 's' || picked(t, f.s, checked, front)))
  const line = !f.by && found ? [...list].sort((a, b) => found.order.get(a.id) - found.order.get(b.id)) : sorted(list, f.by, f.desc)
  return { rows: line.filter(t => t.rows), none: line.filter(t => !t.rows), found }
}

// ---------------------------------------------------------------- 最近 14 天

const REST = v => [0, 6].includes(new Date(span(v)[0]).getUTCDay())
/**
 * 按日更新的表，最近 14 天每天有多少行：[{ d, n, is, say }]。is：has 有；rest 周末、休市；before 库里还没下载到这么早；miss 该有却没有；wait 还没到；none 没有。
 * 只有登记成缺的、该到没到的才说 miss：公告、周线这类表，有的日子本来就没有。
 */
export function lately(t, index) {
  const win = t.window ?? index.summary.window ?? [], daily = index.tables.find(x => x.id === R.days)
  if (t.freq !== '日' || !t.recent || !t.rows) return []
  const lost = new Set((t.issues ?? []).filter(i => i.kind === '缺交易日').flatMap(i => (i.days ?? []).map(x => String(x[0]))))
  return win.map((d, i) => {
    const many = t.recent[i] ?? 0, shut = daily?.recent && d >= daily.first && d <= daily.last && !daily.recent[i]
    const [is, say] = many ? ['has', `${n(many)} 行`] : lost.has(d) ? ['miss', '缺这一天'] : REST(d) ? ['rest', '周末'] : shut ? ['rest', '休市'] : d < t.first ? ['before', '没下载']
      : t.late && d > t.last && (!t.due || d <= t.due) ? ['miss', '该到没到'] : d > t.last ? ['wait', '还没到'] : ['none', '没有']
    return { d, n: many, is, say }
  })
}

// ---------------------------------------------------------------- 下载

/** 下载的总表：一行表头，一张表一行。 */
export function sheet(list, index, finder, can) {
  const checked = timeText(index.summary.last_check?.utc)
  const cols = ['名字', '表名', '哪一层', '做到哪一步', '分类', '能不能用', '数据到', `该到（按 ${dateText(index.summary.last_check?.end ?? index.summary.data_end)} 算）`, '该到没到', '来源抓取时间（北京时间）', '转进规范层时间（北京时间）', '来源撤掉几行', '怎么取的', '加了几行', '改了几处', '撤掉几行', '最近一轮没去取的原因', '最近检查（北京时间）', '检查结果', '多久更新一次']
  return [cols, list.map(t => [t.name, t.id, t.layer, t.stage, finder.themesOf(t.id).join('、'), can(t), dateText(t.last), dueText(t), !t.rows ? '' : t.late ? '是' : '否', timeText(fetchedOf(t)), timeText(t.loaded), t.gone ?? '', t.asked ? t.via ?? '' : '',
    t.moved?.add ?? '', t.moved?.edit ?? '', t.moved?.drop ?? '', t.skip ?? '', t.rows ? checked : '', checkText(t), FREQ[t.freq] ?? t.freq ?? ''])]
}
