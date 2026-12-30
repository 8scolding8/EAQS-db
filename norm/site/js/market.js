// 「全部股票」「全部指数」：某一天每一个的数，和用户自己那份名单。不碰页面（node 里也能用）。
// 最近一期在 _site/market/<表>.json 里现成；换到别的日子才读数据文件，规矩和 eaqs_db/finder.py 的 market() 一样：
// 个股只留在市的 A 股、按股票名单的先后对齐；财务表同一期有好几版的留最后公告的那一版。
import { perStock, tidy } from './finder.js'
import { split } from './many-code.js'
import { R } from './roles.js'
import { isReport } from './figures.js'

/** 一张个股的表里，有这一行的叫什么、没有这一行说明什么、一只股票从来没有过说明什么。没写在这里的，没有行就是那天停牌（test_market.py 拿日线核对）。 */
export const ROWS = { AShareMarginTrade: ['有两融数据的', '这一天没有两融数据', '库里的这些天，它都没有两融数据。不在两融名单里的股票不会有。', '，多半不在两融名单里'] }
export const rowSay = item => ROWS[item.table] ?? (isReport(item) ? ['公布了的', '来源还没有给这一期'] : ['有行情的', '这一天没有行情'])

const number = v => { const n = v === null || v === undefined || v === '' ? NaN : Number(v); return Number.isFinite(n) ? n : null }

/** 库里存成数字的类别（1、1.0）→ 对照表里的写法（1.0）。 */
const wordKey = v => (typeof v === 'number' && Number.isInteger(v) ? v.toFixed(1) : String(v ?? ''))

export function createMarket(state) {
  const { db } = state, got = new Map()
  const once = (key, make) => {
    if (!got.has(key)) { const p = make(); got.set(key, p); p.catch(() => got.delete(key)) }
    return got.get(key)
  }

  /** 股票名单：{ codes, names, sw, at: 代码 → 第几个 }。 */
  const roster = () => once('roster', async () => {
    const w = await db.json('_site/words.json'), codes = w.stocks.map(s => s[0])
    return { codes, names: w.stocks.map(s => tidy(s[1])), py: w.stocks.map(s => s[2]), tags: w.sw ?? codes.map(() => ''), tag: '行业', at: new Map(codes.map((c, i) => [c, i])) }
  })

  /** 最近一期的整份：{ day, days, rows, codes, names, tags, tag, cols }。个股的表名字和行业从股票名单补。 */
  const latest = item => once(`last ${item.table}`, async () => {
    const m = await db.json(`_site/market/${item.table}.json`)
    if (m.codes) return { ...m, at: new Map(m.codes.map((c, i) => [c, i])), usual: m.usual ? new Set(m.usual.map(i => m.codes[i])) : null }
    const { codes, names, py, tags, tag, at } = await roster()
    return { ...m, gone: new Set(m.gone), codes, names, py, tags, tag, at, stock: true }
  })

  /** 名称和类别从哪张名单来（roles.js 的 R.groups，和代码取回来的一样）：{ names, tags }，都是 代码 → 字。写在自己表里的不在这里。读不到就当没有。 */
  const book = table => once(`book ${table}`, async () => {
    const g = R.groups?.[table] ?? {}, read = async (at, words) => {
      const [t, code, col] = at ? split(at) : []
      if (!t || !col) return null
      const now = R.now?.[t]   // 同一个代码有新旧两行的名单，还在用的那行排在后面（见 eaqs-data.js 的 names）
      const r = await db.query(t, { fields: now ? [code, col, now] : [code, col], limit: Infinity }), i = r.columns.indexOf(code), j = r.columns.indexOf(col), k = now ? r.columns.indexOf(now) : -1
      if (now) r.rows.sort((a, b) => a[k] - b[k])
      return new Map(r.rows.map(x => [x[i], words?.[wordKey(x[j])] ?? x[j] ?? '']))
    }
    const [names, tags] = await Promise.all([read(g.names), read(g.tag, g.words)].map(p => p.catch(() => null)))
    return { names, tags }
  })

  /** 别的日子：从数据文件读这一天的这一列。返回和 latest 一样的形状，cols 里只有这一列。 */
  const other = (item, day) => once(`${item.table}.${item.field} ${day}`, async () => {
    const base = await latest(item), meta = await db.table(item.table), { date, code } = meta.shape, newest = item.newest ?? []
    const r = await db.query(item.table, { start: day, end: day, fields: [item.field, ...newest], limit: Infinity })
    if (r.tooBig) throw new Error('这一天的文件太大，浏览器里读不下，请用代码取')
    const c = r.columns.indexOf(code), f = r.columns.indexOf(item.field), by = newest.map(k => r.columns.indexOf(k)), best = new Map()
    for (const row of r.rows) {
      const rank = by.map(i => String(row[i] ?? '')), old = best.get(row[c])
      if (old) { const i = rank.findIndex((x, k) => x !== old.rank[k]); if (i >= 0 && rank[i] < old.rank[i]) continue }
      best.set(row[c], { rank, v: number(row[f]) })
    }
    if (base.stock) {
      const v = base.codes.map(x => best.get(x)?.v ?? null)
      const gone = new Set(base.codes.map((_, i) => i).filter(i => !best.has(base.codes[i])))
      return { ...base, day, rows: base.codes.length - gone.size, gone, cols: { [item.field]: v } }
    }
    // 那天的指数、基金和今天不完全是同一批：今天没有的去名单里查名字和类别，名单里也没有的只写代码
    const codes = [...best.keys()].sort(), old = codes.map(x => base.at.get(x)), more = old.includes(undefined) ? await book(item.table) : null
    const fill = (own, map) => old.map((i, k) => (i === undefined ? map?.get(codes[k]) ?? '' : own[i]))
    return { ...base, day, rows: codes.length, codes, at: new Map(codes.map((x, i) => [x, i])), names: fill(base.names, more?.names), ...(base.tags ? { tags: fill(base.tags, more?.tags) } : {}), cols: { [item.field]: codes.map(x => best.get(x).v) } }
  })

  return {
    roster, latest,
    /** 某一天的整份。day 不写就是最近一期。 */
    async sheet(item, day) {
      const base = await latest(item)
      return !day || day === base.day ? base : other(item, day)
    },
    /** 这一天这一列的数，按 codes 的先后排好。用来「再加一个数」：两张表的先后不一样也对得上。 */
    async column(item, day, codes) {
      const m = await this.sheet(item, day), v = m.cols[item.field]
      return m.codes === codes ? v : codes.map(c => v[m.at.get(c)] ?? null)
    },
  }
}

/**
 * 哪几期到齐了，能和别的期比（返回第几期）。days 按先后排好，每期是 Map(代码 → 数，有行没有数的是 null)。
 * 看的是有数的个数，不是行数：不到前后几期平常九成的不算。要加起来的（total），再看少掉的那些上一期占多少：
 * 有行没有数的到 1%（财报没公布的连行都没有，也算在这里），连行都没有的到 3%，也不算。连着 5 期都少的，当它们是真的不在了。
 * 连板、龙虎榜这类名单，前后两天多半不是同一批，本来就忽多忽少，全都算；别的表前后两天有八成以上是同一批。eaqs_db/finder.py 的 _steady 是同一条规矩，两边要一起改。
 */
export function steady(days, { total = false, report = false } = {}) {
  const all = days.map((_, i) => i), have = days.map(m => { let nil = false; for (const v of m.values()) if (v === null || v === undefined) { nil = true; break } if (!nil) return m; const o = new Map(); for (const [k, v] of m) if (v !== null && v !== undefined) o.set(k, v); return o })
  // 平常有几个。一个数都没有的那几天不算进来：一列断供以后，接连几个 0 会把平常拉低，断供前残缺的那天就混过去了
  const half = l => { const s = l.filter(n => n > 0).sort((a, b) => a - b); return s.length ? (s[(s.length - 1) >> 1] + s[s.length >> 1]) / 2 : 0 }
  const late = have.filter(m => m.size).slice(-12), same = late.slice(1).map((b, i) => { const a = late[i]; let n = 0; for (const k of b.keys()) if (a.has(k)) n++; return n / Math.min(a.size, b.size) }).sort((a, b) => a - b)
  if (same.length && same[same.length >> 1] <= .6) return all
  let last = null, away = 0
  return all.filter(i => {
    let ok = have[i].size >= half(have.slice(Math.max(0, i - 5), i + 6).map(m => m.size)) * .9
    if (ok && total && last) {
      let whole = 0, blank = 0, none = 0
      for (const [k, v] of last) { const a = Math.abs(v); whole += a; if (!have[i].has(k)) { none += a; if (report || days[i].has(k)) blank += a } }
      ok = blank <= whole * .01 && none <= whole * .03 || away >= 5
      away = ok ? 0 : away + 1
    }
    if (ok) last = have[i]
    return ok
  })
}

/** 一列数里有数的几个、正中间的那个、加起来是多少、几个涨几个跌。 */
export function gist(values) {
  const v = values.filter(x => x !== null && x !== undefined).sort((a, b) => a - b), n = v.length, at = p => { const i = (n - 1) * p, a = Math.floor(i); return v[a] + (v[Math.min(n - 1, a + 1)] - v[a]) * (i - a) }
  return { n, lo: v[0], hi: v[n - 1], q1: n ? at(.25) : null, mid: n ? at(.5) : null, q3: n ? at(.75) : null, sum: v.reduce((a, b) => a + b, 0), up: v.filter(x => x > 0).length, down: v.filter(x => x < 0).length, flat: v.filter(x => x === 0).length }
}

/** 没有定过分档的数：从中间八成的范围里取整数界线，五六档。 */
export function edgesFor(values) {
  const { n, lo, hi } = gist(values)
  if (n < 20 || lo === hi) return []
  const v = values.filter(x => x !== null).sort((a, b) => a - b), a = v[Math.floor(n * .1)], b = v[Math.floor(n * .9)], raw = (b - a) / 5
  if (!(raw > 0)) return []
  const p = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 2.5, 5, 10].map(k => k * p).find(s => s >= raw), out = []
  for (let x = Math.ceil(a / step) * step; x <= b + step * 1e-9; x += step) out.push(+x.toPrecision(12))
  return out
}
/**
 * 按界线分档。界线上的数归离 0 远的那一档：10～20 含 10 不含 20，跌 1～3% 也含 1% 不含 3%。
 * 说涨跌的数（both）里正好是 0 的单独一档，不算涨也不算跌；一个 0 都没有就不留这一档。
 * 返回 { bands: [{ lo, hi, side }], of(v) → 第几档 }，side：-1 跌、0 没变、1 涨；不分涨跌的没有 side。
 */
export function splitter(edges, values, both) {
  if (!both || !edges.includes(0)) {
    const cut = edges.indexOf(0) + 1
    return { bands: [null, ...edges].map((lo, i) => ({ lo, hi: edges[i] ?? null, cut: cut > 0 && i === cut })), of: v => { let i = 0; while (i < edges.length && v >= edges[i]) i++; return i } }
  }
  const neg = edges.filter(e => e < 0), pos = edges.filter(e => e > 0), zero = values.some(v => v === 0) ? 1 : 0, up = neg.length + 1 + zero
  return {
    bands: [...[null, ...neg].map((lo, i) => ({ lo, hi: neg[i] ?? 0, side: -1 })), ...(zero ? [{ lo: 0, hi: 0, side: 0 }] : []), ...[0, ...pos].map((lo, i) => ({ lo, hi: pos[i] ?? null, side: 1 }))],
    of: v => (v < 0 ? neg.filter(e => v > e).length : v > 0 ? up + pos.filter(e => v >= e).length : neg.length + 1),
  }
}

/**
 * 用户贴进来的一串：名字、600519、600519.SH、sh600519 都认，换行、逗号、空格、制表符隔开都行。
 * 返回 { codes: 认出来的（不重复，照贴的先后）, lost: 没认出来的 }。认不出的一个都不替人猜。
 */
export function readList(text, roster) {
  const name = new Map(roster.names.map((n, i) => [n.toLowerCase(), i])), six = new Map(roster.codes.map((c, i) => [c.slice(0, 6), i])), codes = [], lost = []
  const find = raw => {
    const w = tidy(raw).trim().toLowerCase(), m = /^(?:(sh|sz|bj)\.?)?(\d{6})(?:\.(sh|sz|bj|ss))?$/.exec(w)
    if (m) { const i = six.get(m[2]), at = m[1] ?? m[3]?.replace('ss', 'sh'); return i !== undefined && (!at || roster.codes[i].toLowerCase().endsWith(at)) ? i : undefined }
    return name.get(w)
  }
  for (const line of String(text ?? '').split(/[\r\n]+/)) {
    const whole = line.trim()
    if (!whole) continue
    // 先当成一整个名字认（「万 科A」），认不出再按空格、逗号拆
    const at = find(whole), parts = at !== undefined ? [whole] : whole.split(/[\s,，、;；|]+/).filter(Boolean)
    for (const p of parts) { const i = find(p); if (i === undefined) lost.push(p); else if (!codes.includes(roster.codes[i])) codes.push(roster.codes[i]) }
  }
  return { codes, lost: [...new Set(lost)] }
}
export { perStock }
