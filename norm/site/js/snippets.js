/**
 * 「取一段，拿去用」的两种写法：Python（eaqs_norm.get）、SQL（eaqs_norm.sql）。
 * 两种写法和页面上的试运行用同一组参数，取到的数逐值相同（tests/norm 里实跑核对）。浏览器和 Node（测试）共用这份代码，不碰页面。
 */
import { DEMO } from './model.js'

export const head = () => (DEMO.on ? '# 先从 GitHub 下载 EAQS-db 仓库，在 norm 文件夹里运行（eaqs_norm.py 在那里），取到的是演示用的样例。\n# Python 要装 duckdb 和 pandas' : '# 在看板文件夹里运行（eaqs_norm.py 在那里），Python 要装 duckdb 和 pandas')

/** 库里的写法 → 页面上的写法：20261207 → 2026-12-07，202612 → 2026-12，2026Q3 不变。 */
export function showDate(kind, value) {
  if (value === null || value === undefined || value === '') return ''
  const s = String(value)
  if (kind === 'month' && /^\d{6}$/.test(s)) return `${s.slice(0, 4)}-${s.slice(4)}`
  if (/^\d{8}$/.test(s)) return `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6)}`
  return s
}

/** 填的日期是不是真有这一天：2026-13-40、2026-02-31 返回空。 */
export function real(kind, v) {
  if (!v || kind === 'quarter') return v
  const d = new Date(Date.UTC(+v.slice(0, 4), +v.slice(4, 6) - 1, kind === 'month' ? 1 : +v.slice(6)))
  return d.toISOString().slice(0, kind === 'month' ? 7 : 10).replace(/-/g, '') === v ? v : null
}

const named = f => f?.name || f?.meaning
const py = value => JSON.stringify(value)   // JSON 的字符串写法在 Python 里同样合法
const pyList = values => '[' + values.map(py).join(', ') + ']'

const RESERVED = new Set(`all analyse analyze and any array as asc asymmetric between both by case cast check collate
column constraint create cross current_date current_time default deferrable desc describe distinct do else end except
false fetch filter for foreign from full grant group having ilike in initially inner intersect into is isnull join
lateral leading left like limit month natural not notnull null offset on only or order outer over partition pivot
placing primary qualify quarter range references returning right rows select show similar summarize symmetric table
then to trailing true union unique unpivot using variadic when where window with within year`.split(/\s+/))
const ident = name => (/^[a-z_][a-z0-9_]*$/i.test(name) && !RESERVED.has(name.toLowerCase()) ? name : `"${name.replace(/"/g, '""')}"`)
const sqlText = value => `'${String(value).replace(/'/g, "''")}'`
/** SQL 里的表名就是这张表的英文名：AShareEODPrices、daily。 */
export const sqlTable = id => ident(id)

/**
 * 一次取数的参数（页面试运行和两种写法共用）。
 * @param {object} meta 站点数据里这张表的详情（_site/tables/<编号>.json）
 * @param {{start?: string, end?: string, codes?: string[], columns: string[]}} q 库里的写法；columns 是结果的列
 *   q.only 只要一部分行（涨停的）：跟结果要哪些列无关，那一列没勾也照样筛
 */
export function request(meta, q) {
  const { date, code, date_kind: kind } = meta.shape
  return {
    id: meta.id, name: meta.entry?.name ?? meta.id, layer: meta.entry?.layer ?? '', date, code, kind, key: meta.shape.key ?? [],
    dateMeaning: named((meta.fields ?? []).find(f => f.field === date)) || date,
    start: date ? (q.start || null) : null, end: date ? (q.end || null) : null,
    codes: code ? (q.codes ?? []).filter(Boolean) : [], columns: q.columns, only: q.only ?? null,
    extra: Object.keys(q.only ?? {}).filter(c => !q.columns.includes(c)),   // 只用来筛、结果里不要的列
    gone: (meta.fields ?? []).some(f => f.field === 'CHANGE_FLAG'),
  }
}

/** 只要一张表里的一部分（涨停、跌停、炸板在同一张表里，只要涨停的）：{ 列: 值 } 或 { 列: { not: [值…] } }。 */
const parts = only => Object.entries(only ?? {}).map(([c, v]) => [c, v?.not ?? [v], !!v?.not])

export function python(r) {
  const args = [py(r.id)]
  if (r.codes.length) args.push(`codes=${pyList(r.codes)}`)
  if (r.start) args.push(`start=${py(r.start)}`)
  if (r.end) args.push(`end=${py(r.end)}`)
  args.push(`fields=${pyList([...r.columns, ...r.extra])}`)
  const keep = parts(r.only).map(([c, v, not]) => `df = df[${not ? `~df[${py(c)}].isin(${pyList(v)})` : `df[${py(c)}] == ${py(v[0])}`}]  # 这张表里还有别的，只留要的这一部分\n`).join('')
    + (r.extra.length ? `df = df.drop(columns=${pyList(r.extra)})  # 只用来筛\n` : '')
  return `${head()}\nimport eaqs_norm as db\n\ndf = db.get(\n    ${args.join(',\n    ')},\n)\n${keep}print(df)\n`
}

/** SQL：只读，用 eaqs_norm.sql 运行。来源撤掉的行已经在 eaqs_norm 里去掉了，不用自己写条件。 */
export function sql(r) {
  const where = []
  if (r.codes.length) where.push(`${ident(r.code)} IN (${r.codes.map(sqlText).join(', ')})`)
  if (r.start) where.push(`${ident(r.date)} >= ${sqlText(r.start)}`)
  if (r.end) where.push(`${ident(r.date)} <= ${sqlText(r.end)}`)
  for (const [c, v, not] of parts(r.only)) where.push(not ? `(${ident(c)} IS NULL OR ${ident(c)} NOT IN (${v.map(sqlText).join(', ')}))` : `${ident(c)} IN (${v.map(sqlText).join(', ')})`)
  const lines = ['-- 在 Python 里运行：eaqs_norm.sql("""这一段""")', `SELECT ${r.columns.map(ident).join(', ')}`, `FROM ${sqlTable(r.id)}`]
  if (where.length) lines.push(`WHERE ${where.join('\n  AND ')}`)
  if (r.key.length) lines.push(`ORDER BY ${r.key.map(ident).join(', ')}`)
  return lines.join('\n') + '\n'
}
