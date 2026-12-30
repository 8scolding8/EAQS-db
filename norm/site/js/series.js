// 一个指标的走势从哪来。全市场每天的中位数或合计、指数、利率，最近几期已经在 finder.json 里；
// 单独看一只股票读 _site/stocks/ 里的一小份（约 90 KB）；小份读不到，或者要看全部历史，才去读数据文件。
// 不碰页面（node 里也能用）。

import { LOST } from './figures.js'
import { R } from './roles.js'
import { weigh, forCodes } from './eaqs-data.js'

const cut = key => { const i = key.lastIndexOf('.'); return [key.slice(0, i), key.slice(i + 1)] }
const number = v => { const n = v === null || v === undefined || v === '' ? NaN : Number(v); return Number.isFinite(n) ? n : null }

/**
 * 取回来的行 → [[日期, 数]…]，按日期从早到晚。
 * newest 是财务表用来挑行的列：同一报告期有好几行（重述过、更新过）时留最后公告的那一行，和 eaqs_db/finder.py 同一条规矩。
 */
export function pick(r, date, field, newest = []) {
  const d = r.columns.indexOf(date), f = r.columns.indexOf(field), at = newest.map(c => r.columns.indexOf(c))
  const best = new Map()
  for (const row of r.rows) {
    const rank = at.map(i => String(row[i] ?? '')), old = best.get(String(row[d]))
    if (old) { const i = rank.findIndex((x, k) => x !== old.rank[k]); if (i >= 0 && rank[i] < old.rank[i]) continue }
    best.set(String(row[d]), { rank, v: number(row[f]) })
  }
  return [...best].filter(x => x[1].v !== null).map(([t, x]) => [t, x.v]).sort((a, b) => (a[0] < b[0] ? -1 : 1))
}

export function createSeries(db) {
  const got = new Map()
  const once = (key, make) => {
    if (!got.has(key)) { const p = make(); got.set(key, p); p.then(v => got.set(key, v), () => got.delete(key)) }
    return got.get(key)
  }
  const file = code => `_site/stocks/${code.slice(4, 6)}.json`

  /** 读数据文件：这个指标、这个对象的全部历史。 */
  async function whole(item, code, start) {
    if (code && item.stock) item = { ...item, only: null }
    const meta = await db.table(item.table)
    const r = await db.query(item.table, { codes: code ? [code] : [], fields: [item.field, ...(item.newest ?? [])], only: item.only ?? undefined, limit: Infinity, start })
    if (r.tooBig) throw new Error('这张表的历史太长，浏览器里读不下，请用代码取')
    return pick(r, meta.shape.date, item.field, item.newest)
  }

  return {
    /** 最近几期。已经在手边的直接返回数组（没有这个数是空数组），要现读的返回 Promise。 */
    recent(item, code) {
      if (item.other) return once(`${item.table}.${item.field}|${code}`, () => whole(item, code))   // 从「全部指数」点进来的别的指数：清单里没有它的走势，现读
      if (!item.stock || !code) return item.series ?? []   // 没说哪一只：全市场每天的中位数或者合计
      if (!/^\d{6}\.[A-Z]{2}$/.test(code ?? '')) return []   // 地址里写的不是股票代码：没有这只，不去要文件
      return once(`${item.table}.${item.field}|${code}`, async () => {
        let s
        try { s = await db.json(file(code)) } catch { return whole(item, code) }   // 没有小份（按人限制可见表的服务、旧的站点数据）就读数据文件
        const n = s.keys.indexOf(`${item.table}.${item.field}`), row = s.stocks[code]
        if (n < 0) return whole(item, code)
        if (!row || !row[n]) return []
        const YOY_IN = R.yoy_in, PROFIT = R.profit   // 来源公布的同比都在 YOY_IN 里，PROFIT 是归母净利润，和 eaqs_db/finder.py 同一份 roles.json
        if (PROFIT && item.table === YOY_IN && item.field === R.yoy[PROFIT]) {   // 去年同期是亏的，增速没有意义（-280 亿到 -239 亿写成 +14.53%）：标出来，页面不涂红绿
          const p = s.keys.indexOf(PROFIT), was = p >= 0 && row[p] ? new Map(s.dates[cut(PROFIT)[0]].map((d, i) => [d, row[p][i]])) : new Map(), lost = d => { const x = was.get(`${d.slice(0, 4) - 1}${d.slice(4)}`); return typeof x === 'number' && x < 0 }
          return s.dates[item.table].map((d, i) => (lost(d) ? [d, row[n][i], LOST] : [d, row[n][i]])).filter(x => x[1] !== null)
        }
        const at = item.yoy ? s.keys.indexOf(`${YOY_IN}.${item.yoy}`) : -1, rate = at >= 0 && row[at] ? new Map(s.dates[YOY_IN].map((d, i) => [d, row[at][i]])) : null   // 来源公布的同比，跟在后面
        return s.dates[item.table].map((d, i) => (rate && (rate.get(d) ?? null) !== null ? [d, row[n][i], rate.get(d)] : [d, row[n][i]])).filter(x => x[1] !== null)
      })
    },
    /** 全部历史。 */
    all: (item, code) => once(`all ${item.table}.${item.field}|${code ?? ''}`, () => whole(item, code)),
    /** 这个代码自己在表里的第一天和最后一天：只读日期和代码两列。 */
    bounds: (item, code) => once(`bounds ${item.table}|${code}`, async () => { const { date } = (await db.table(item.table)).shape, r = await db.query(item.table, { codes: [code], fields: [date], limit: Infinity }), d = r.columns.indexOf(date), all = r.rows.map(x => String(x[d])).sort(); return r.tooBig || !all.length ? null : [all[0], all.at(-1)] }),
    /** 读上面那两天要读多少字节。 */
    async boundsCost(item, code) { const m = forCodes(await db.table(item.table), [code]); return weigh(m, m.files.filter(f => f.rows), [m.shape.date, m.shape.code].filter(Boolean)) },
    /** 最近一年。 */
    year: (item, code, start) => once(`${start} ${item.table}.${item.field}|${code ?? ''}`, () => whole(item, code, start)),
    /** 读历史大约要读多少字节（只算要的那几列，只算有数的文件；给了 start 只算那天以后的）；页面按它决定自动读还是等人点。 */
    async cost(item, code, start = '') { const m = forCodes(await db.table(item.table), code ? [code] : []); return weigh(m, m.files.filter(f => f.rows && !(start && f.last && f.last < start)), [m.shape.date, m.shape.code, item.field, ...(item.newest ?? []), ...Object.keys(item.only ?? {}), ...(m.fields.some(f => f.field === 'CHANGE_FLAG') ? ['CHANGE_FLAG'] : [])].filter(Boolean)) },
  }
}
