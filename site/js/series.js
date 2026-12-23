// 一个指标的走势从哪来。全市场每天的中位数或合计、指数、利率，最近几期已经在 finder.json 里；
// 单独看一只股票读 _site/stocks/ 里的一小份（约 90 KB）；小份读不到，或者要看全部历史，才去读数据文件。
// 不碰页面（node 里也能用）。

import { LOST } from './figures.js'

const YOY_IN = 'fina_indicator_vip'   // 来源公布的同比都在这张表里，和 eaqs_db/finder.py 一致
const RATE = `${YOY_IN}.netprofit_yoy`, PROFIT = 'income_vip.n_income_attr_p'   // 归母净利润的增速，和归母净利润本身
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
  async function whole(item, code) {
    const meta = await db.table(item.table)
    const r = await db.query(item.table, { codes: code ? [code] : [], fields: [item.field, ...(item.newest ?? [])], limit: Infinity })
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
        if (`${item.table}.${item.field}` === RATE) {   // 去年同期是亏的，增速没有意义（-280 亿到 -239 亿写成 +14.53%）：标出来，页面不涂红绿
          const p = s.keys.indexOf(PROFIT), was = p >= 0 && row[p] ? new Map(s.dates.income_vip.map((d, i) => [d, row[p][i]])) : new Map(), lost = d => { const x = was.get(`${d.slice(0, 4) - 1}${d.slice(4)}`); return typeof x === 'number' && x < 0 }
          return s.dates[item.table].map((d, i) => (lost(d) ? [d, row[n][i], LOST] : [d, row[n][i]])).filter(x => x[1] !== null)
        }
        const at = item.yoy ? s.keys.indexOf(`${YOY_IN}.${item.yoy}`) : -1, rate = at >= 0 && row[at] ? new Map(s.dates[YOY_IN].map((d, i) => [d, row[at][i]])) : null   // 来源公布的同比，跟在后面
        return s.dates[item.table].map((d, i) => (rate && (rate.get(d) ?? null) !== null ? [d, row[n][i], rate.get(d)] : [d, row[n][i]])).filter(x => x[1] !== null)
      })
    },
    /** 全部历史。 */
    all: (item, code) => once(`all ${item.table}.${item.field}|${code ?? ''}`, () => whole(item, code)),
    /** 读全部历史要打开多少字节的文件（只算有数的）；页面按它决定自动读还是等人点。 */
    async cost(item) { return (await db.table(item.table)).files.filter(f => f.rows).reduce((s, f) => s + f.bytes, 0) },
  }
}
