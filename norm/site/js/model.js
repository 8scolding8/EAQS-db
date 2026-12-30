// 把 index.json 换算成页面要画、要说的东西：时间尺、库里现有哪几段、能不能用、提醒是什么意思、搜索和筛选。
// 不碰页面（node 里也能用）。页面上的数字都从这里现算，不写死。

export const DAY = 864e5

/** 日期写法 → [开始, 结束) 毫秒：20261207、202612（整月）、2026Q3（整季）。 */
export function span(v) {
  const s = String(v ?? '')
  let m
  if ((m = /^(\d{4})(\d{2})(\d{2})$/.exec(s))) { const t = Date.UTC(+m[1], m[2] - 1, +m[3]); return [t, t + DAY] }
  if ((m = /^(\d{4})(\d{2})$/.exec(s))) return [Date.UTC(+m[1], m[2] - 1, 1), Date.UTC(+m[1], +m[2], 1)]
  if ((m = /^(\d{4})Q([1-4])$/.exec(s))) return [Date.UTC(+m[1], (m[2] - 1) * 3, 1), Date.UTC(+m[1], m[2] * 3, 1)]
  return null
}

const n = x => Number(x ?? 0).toLocaleString('en-US')
const md = s => (/^\d{8}$/.test(s ?? '') ? `${s.slice(4, 6)}-${s.slice(6)}` : s)

const median = list => { const a = [...list].sort((x, y) => x - y); return a.length ? a[a.length >> 1] : null }

/**
 * 早年只有零散行的表（因除权回补的周 / 月线复权）：最后一年的行数是上一年的 5 倍以上，说明只有最近这段是真下载的，之前是顺带回补的。
 * 只看代码 × 日期的面板表，只看最后两年：事件类的表某一年忽然多起来是真事（2006 年股改加 G，曾用名多了 5 倍），不能当成零散。
 */
export const isThin = t => t.kind === 'panel' && (t.years?.length ?? 0) >= 3 && t.years.at(-1)[1] > t.years.at(-2)[1] * 5

/** 多久更新：库里的写法 → 页面上的写法。 */
export const FREQ = { 日: '每个交易日', 周: '每周', 月: '每月', 季: '每季', 不定期: '有新公告就更新', 停更: '来源已经停更' }
/** 能不能用，一共五种。没有数据分两种：请求过，返回是空的；还没去下载。 */
export const STATES = { ok: '通过', warn: '提醒', fail: '失败', void: '没取到', todo: '还没下载' }
export const STATE_HINTS = { void: '请求过，返回是空的。试跑只问了一小段日子，全量下载时会再问', todo: '留到全量下载' }
export function stateOf(t) {
  if (t.check === 'FAIL') return 'fail'
  if (t.check === 'WARN') return 'warn'
  if (!t.rows) return t.availability === '未下载' ? 'todo' : 'void'
  return 'ok'
}

/** 库里现有哪几段：有每年行数的按年拼，没有行的年份断开；零散的那段另标 thin。 */
function blocksOf(t, have, main) {
  if (!have) return []
  if (isThin(t) && have[0] < main) return [{ a: have[0], b: main, thin: true }, { a: main, b: have[1], thin: false }]
  if (!t.years) return [{ a: have[0], b: have[1], thin: false }]
  const out = []
  for (const [y] of t.years) {
    const a = Math.max(Date.UTC(y, 0, 1), have[0]), b = Math.min(Date.UTC(y + 1, 0, 1), have[1])
    if (b <= a) continue
    if (out.length && out.at(-1).b === a) out.at(-1).b = b
    else out.push({ a, b, thin: false })
  }
  return out
}

const long = d => (d < 60 ? `${d} 天` : d < 730 ? `${Math.round(d / 30.4)} 个月` : `${Math.floor(d / 365.25)} 年`)
const cache = new WeakMap()
export function model(index) {
  let m = cache.get(index)
  if (m) return m
  const s = index.summary
  const end = span(s.data_end)?.[1] ?? Math.max(...index.tables.map(t => span(t.last)?.[1] ?? 0), Date.UTC(2000, 0, 1))
  const window = s.window?.length ? s.window : []
  const starts = index.tables.filter(t => t.start).map(t => span(t.start)[0])
  const from = starts.length ? Math.min(...starts) : end - 365 * DAY   // 看得到的表都没有登记起点（只有名单时）：时间尺画一年，标题不说「能追溯」
  const haveOf = t => { const f = span(t.first), l = span(t.last); return f && l ? [f[0], Math.max(f[0] + DAY, Math.min(l[1], end))] : null }
  // 「库里现有多长」取中间那张表：补历史补到一半时慢慢变长，不会突然跳
  const held = Math.round((median(index.tables.map(haveOf).filter(Boolean).map(([a, b]) => b - a)) ?? 0) / DAY)
  const main = end - held * DAY
  const byId = new Map()
  index.tables.forEach((t, i) => {
    const have = haveOf(t)
    byId.set(t.id, { t, i, src: t.start ? span(t.start)[0] : null, have, thin: isThin(t), blocks: blocksOf(t, have, main), state: stateOf(t),
      long: !!have && have[0] < main - 730 * DAY, short: t.name.replace(/[（(].*?[）)]/g, '').replace(/·.*$/, '') })
  })
  m = { index, end, from, main, window, winStart: window.length ? span(window[0])[0] : main, byId,
    years: starts.length ? Math.floor((end - from) / (365.25 * DAY)) : 0,
    half: starts.length ? new Date(median(starts)).getUTCFullYear() : null,
    held, heldText: long(held),
    // 交易日有几天：按日线那种每天都有的表数，取最多的那张
    sessions: Math.max(0, ...index.tables.filter(t => t.freq === '日' && t.recent && t.kind === 'panel').map(t => t.recent.filter((x, k) => x && new Date((window.length ? span(window[0])[0] : 0) + k * DAY).getUTCDay() % 6).length)),
    pilot: held < 60 ? (held <= 14 ? '一周试跑' : '试跑') : '' }   // 只有最近一小段：标签跟着它显示，攒过两周改叫「试跑」，历史补全后自己消失
  cache.set(index, m)
  return m
}

/** 提醒、失败的原因，一条一句大白话；note 是补充的一句（不算提醒，但不说会让人误会）。原话在 t.why，页面上放在提示和详情里。 */
export function reasons(t) {
  return (t.issues ?? []).map(i => {
    const f = i.fields.slice(0, 2).join('、') + (i.fields.length > 2 ? ` 等 ${i.fields.length} 个字段` : '')
    const one = { kind: i.kind }
    if (i.kind === '零价') Object.assign(one, { text: `零价待核 ${n(i.n)} 行${i.k > 1 ? `（${i.k} 天）` : ''}，不能当成交价`, note: t.zeros ? `另有 ${n(t.zeros)} 行是没成交或占位的零，也不能当成交价` : null })
    else if (i.kind === '没披露') one.text = `${n(i.n)} 行没披露开高低和量，来源填的 0${i.k > 1 ? `（${i.k} 天）` : ''}`
    else if (i.kind === '没到最后一天') {
      const left = i.n - (i.expired ?? 0)
      one.text = !i.n ? `只到 ${md(t.last)}` : i.expired ? `${n(i.n)} 个代码停在更早的日子，${left ? `其中 ${n(i.expired)} 个` : '都'}是到期的合约` : `${n(i.n)} 个代码没到最后一天`
    } else if (i.kind === '缺交易日') one.text = i.k === 1 ? `缺 ${md(i.days[0]?.[0])}` : `缺 ${n(i.k)} 个交易日`
    else if (i.kind === '缺期数') one.text = `缺 ${n(i.k)} 期`
    else if (i.kind === '占比越界') one.text = `${f} 超出 0–100，${n(i.n)} 行`
    else if (i.kind === '成分对不上') one.text = `${n(i.n)} 个板块的成分和目录对不上`
    else if (i.kind === '重复行') one.text = `${n(i.n)} 行主键重复，都留着`
    else one.text = i.n ? `${i.kind} ${n(i.n)} 处` : i.kind
    return one
  })
}
/**
 * 这张表现在能不能用，写给不看校验规则的人：{ can, title, list: [{ say, fix }] }。
 * can：ok 能用；late 能用，最近几天可能缺；part 有几处不能用；ask 有提醒、还没核对过；fail 没通过；none 没有数据。
 * 核对过的提醒用登记好的说法（config/site/usable.csv 经 site.py 写进 issues），没核对过的照 reasons() 说，不猜能不能用。
 */
export const CANS = { ok: '能用', late: '能用，最近几天可能缺', part: '能用，有几处不能用', ask: '有提醒，先看原因再用', fail: '检查没通过，先不要用', none: '还没有数据' }
export function verdict(t) {
  if (!t.rows) return { can: 'none', title: CANS.none, list: [{ say: `${STATES[stateOf(t)]}。${STATE_HINTS[stateOf(t)] ?? ''}。`, fix: '' }] }
  const over = t.freq === '停更', plain = reasons(t), list = (t.issues ?? []).map((i, k) => over && i.kind === '没到最后一天' ? null : (i.say ? { can: i.can, say: i.say, fix: i.fix } : { can: i.level === 'FAIL' ? 'fail' : 'ask', say: `${plain[k].text}。`, fix: '' })).filter(Boolean)
  if (over) list.unshift({ can: 'ok', say: `来源只给到 ${span(t.last) ? new Date(span(t.last)[0]).toISOString().slice(0, 10) : t.last}，往后没有了，不能当现在的数用。`, fix: '' })
  const can = ['fail', 'ask', 'part', 'late'].find(c => list.some(x => x.can === c)) ?? (t.check === 'FAIL' ? 'fail' : 'ok')
  const zero = zeroNote(t)
  return { can, title: `${CANS[can]}${over ? '，来源已经停更' : ''}`, list: zero ? [...list, { can: 'ok', say: `${zero}。`, fix: '' }] : list }
}

/** 判通过、但有零占位的表也要说一句。 */
export const zeroNote = t => (t.zeros && !t.issues?.some(i => i.kind === '零价') ? `有 ${n(t.zeros)} 行是占位的零，不是真数` : null)

// ---------------------------------------------------------------- 筛选条件（写在地址里，链接发出去照样打开）

export function params(query) {
  const p = new URLSearchParams(query)
  return { q: p.get('q') ?? '', c: p.get('c') ?? '', by: p.get('by') ?? '', g: p.get('g') ?? '', role: p.get('role') ?? '', freq: p.get('freq') ?? '',
    level: p.get('level') ?? '', kind: p.get('kind') ?? '', data: p.get('data') === '1' }
}

export function toQuery(f) {
  const p = new URLSearchParams()
  for (const [k, v] of Object.entries(f)) if (v) p.set(k, k === 'data' ? '1' : v)
  const s = p.toString()
  return s ? `#/tables?${s}` : '#/tables'
}

export const words = q => q.trim().toLowerCase().split(/\s+/).filter(Boolean)
const hits = (f, w) => f[0].toLowerCase().includes(w) || (f[1] ?? '').toLowerCase().includes(w)

/** 搜索：空格分开的每个词都要在中文名、编号、分类、字段名或字段含义里出现（不分大小写）。命中字段的把字段带出来。 */
export function matcher(index, q) {
  const ws = words(q)
  if (!ws.length) return () => ({ ok: true, via: [] })
  return t => {
    const own = [t.name, t.id, ...(t.group ?? []), ...(t.from ?? [])].join(' ').toLowerCase()   // 写惯了接口名的（daily）也能找到用它做出来的规范表
    const via = []
    for (const w of ws) {
      if (own.includes(w)) continue
      const hit = (index.fields[t.id] ?? []).find(f => hits(f, w))
      if (!hit) return { ok: false, via: [] }
      if (!via.includes(hit)) via.push(hit)
    }
    return { ok: true, via }
  }
}

/** 这张表的数是从哪来的：规范层、应用层的数都是从 tushare 的表转过来、算出来的，写明是哪几张；贴源层的写来源自己。 */
export const sourceOf = t => (!t ? '见数据库' : t.layer === '贴源层' ? t.source : `tushare，${t.layer}`)
/** 数据库的三层，从用的人看：先规范层，再应用层，最后贴源层。 */
export const LAYERS = { 规范层: '按万得的表结构整理好的，平时就用这一层', 应用层: '拿规范层的数再算一步得到的', 贴源层: '从来源抓来的原样，一个字不改；要核对、要找规范层里没有的数时才看' }
/** 公开的演示版（_site/index.json 里有 summary.demo）：每张表只放最近一小段，不更新。说「全部历史」「每天更新」的地方都要看它。 */
export const DEMO = { on: false }
/** 一张表做到哪一步了：正式的每天能更新；试算的只有一小段，是用来验证转换方法的。 */
const STAGES = { 正式: '已经做成正式程序，全部历史都在', 试算: '转换方法写好了、算过一遍，现在只有最近一小段，等下载全部历史后重算', 试跑: '只抓了一周左右，全部历史还没有下载' }
/** 做到哪一步那句话，页面上都从这里拿。t.long：本机已有的历史补进来了，只是还没有每天更新；没有这个字段的照原来的说。 */
export const stageText = t => DEMO.on ? (t.stage === '正式' ? '已经做成正式程序；演示版只放最近一小段' : t.stage === '试算' ? '转换方法写好了、算过一遍；演示版只放最近一小段' : '演示版只放最近一小段') : t.long === true && t.stage !== '正式' ? `${t.layer === '贴源层' ? '' : '转换方法写好了、算过一遍，'}本机已有的历史都补进来了，${t.freq === '停更' ? '来源不再更新' : '还没有每天更新'}` : STAGES[t.stage] ?? ''
/** 一列的数是怎么来的。规范层每一列都登记了（eaqs_db/norm.py 的 structure.json）。 */
export const HOWS = { 直接取: '从来源原样拿来，只改了列名', 换算: '来源有这个数，改了单位或写法', 计算: '来源里没有现成的，用来源的数算出来', 固定值: '每一行都是同一个值', 自编: '来源里没有，我们自己编的编号', 暂无: 'tushare 里没有这个数，位置先留着', 公共: '记这一行从哪来、什么时候抓的，不是业务数据' }
export const howOf = f => (!f?.how ? '来源原样' : [f.how, f.note].filter(Boolean).join('。'))
const roleOf = t => (t.source_id === 'tushare' ? 'tushare' : t.role)
const inGroup = (t, g) => { const path = (t.group ?? []).join('/'); return path === g || path.startsWith(g + '/') }

/** 按条件挑表。skip：算某一组按钮上的数字时，不算它自己那一项条件。 */
export function filtered(index, f, skip = '') {
  const match = matcher(index, f.q)
  const out = []
  for (const t of index.tables) {
    if (f.g && skip !== 'g' && !inGroup(t, f.g)) continue
    if (f.role && skip !== 'role' && roleOf(t) !== f.role) continue
    if (f.freq && skip !== 'freq' && t.freq !== f.freq) continue
    if (f.level && skip !== 'level' && t.check !== f.level) continue
    if (f.kind && skip !== 'kind' && t.kind !== f.kind) continue
    if (f.data && !t.rows) continue
    const r = match(t)
    if (r.ok) out.push({ t, via: r.via })
  }
  return out
}

// ---------------------------------------------------------------- 单位

/** 不是单位、是在说单位怎么了的几种写法：一列里各行单位不同（仓单按品种、期权按报价单位、宏观指标写着「见」哪张表），得看同一行别的列才知道。 */
const LOOSE = /^[随见]/
export const loose = u => LOOSE.test(u ?? '')

/** 跟在数字后面的单位：正常的直接写；没注明、各行不同的放括号里说清是单位的事，免得看成数字的事。没有单位、无量纲的不写。 */
export const unitText = u => (!u || u === '—' || u === '无量纲' ? '' : u === '未注明' ? '（单位未注明）' : LOOSE.test(u) ? '（单位各行不同）' : ` ${u}`)

const TIMES = { 万亿: 1e12, 千亿: 1e11, 百亿: 1e10, 十亿: 1e9, 亿: 1e8, 千万: 1e7, 百万: 1e6, 十万: 1e5, 万: 1e4, 千: 1e3 }
const times = s => TIMES[/^\s*(万亿|千亿|百亿|十亿|亿|千万|百万|十万|万|千)/.exec(s ?? '')?.[1]] ?? 1

/**
 * AI 答的话里有没有这个数。整句贴进来也行：先去掉日期和代码，再逐个数比；「10512.94 亿元」「3.58 万手」按万、亿换算。
 * 差万分之五以内，或者就是四舍五入到它写出来的那一位（至少三位有效数字），都算对。没有数字返回 null。
 */
export function sameNumber(said, value, unit) {
  const text = said.normalize('NFKC').replace(/[−–]/g, '-').replace(/,(?=\d{3})/g, '')
    .replace(/\d{4}\s*[-/.年]\s*\d{1,2}\s*[-/.月]\s*\d{1,2}\s*日?/g, ' ').replace(/(?<![\d.])(19|20)\d{2}(0[1-9]|1[0-2])([0-2]\d|3[01])(?![\d.])/g, ' ')
    .replace(/[A-Za-z]*\d+\.[A-Za-z]{2,5}/g, ' ').replace(/(?<![\d.])[A-Za-z_]+\d+/g, ' ')
  const found = [...text.matchAll(/([-+]?\d+(?:\.(\d+))?(?:e([-+]?\d+))?)([^\d]{0,4})/gi)]
  if (!found.length) return null
  const near = (a, b, step) => Math.abs(a - b) <= Math.max(1e-9, Math.abs(b) * 5e-4, step)
  return found.some(([, raw, frac, exp, after]) => {
    const v = Number(raw), k = times(after), digits = raw.replace(/e.*$/i, '').replace(/\D/g, '').replace(/^0+/, '').length
    const step = digits >= 3 && !exp ? .5001 * 10 ** -(frac?.length ?? 0) : 0
    return near(v, value, step) || near(v * k, value * times(unit), step * k)
  })
}

/** 按分类树排成段：小类够多（每个至少 4 张）的大类分到小类，其余整个大类一段；段内按来源起点从早到晚。 */
export function bands(index, list) {
  const m = model(index)
  const got = new Map(list.map(h => [h.t.id, h]))
  const early = (a, b) => (m.byId.get(a.t.id).src ?? Infinity) - (m.byId.get(b.t.id).src ?? Infinity) || m.byId.get(a.t.id).i - m.byId.get(b.t.id).i
  const ids = node => [...node.tables, ...node.children.flatMap(ids)]
  const out = []
  for (const node of index.tree) {
    const kids = node.children.length > 1 && !node.tables.length && node.children.every(c => c.count >= 4) ? node.children : null
    const parts = (kids ?? [node]).map(c => ({ group: node.name, name: c.name, path: kids ? `${node.name}/${c.name}` : node.name, sub: !!kids,
      rows: ids(c).map(id => got.get(id)).filter(Boolean).sort(early) })).filter(b => b.rows.length)
    const all = parts.flatMap(b => b.rows)
    parts.forEach((b, i) => { b.head = i === 0; b.total = all.length; b.all = all; out.push(b) })
  }
  return out
}
