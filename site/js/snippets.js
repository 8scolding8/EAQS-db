/**
 * 「取数与试运行」的三种写法：提示词（给接了 MCP 的 AI）、Python（eaqs_api.get_data）、SQL（eaqs_api.query）。
 * 三种写法和页面上的试运行用同一组参数；Python 写法取到的数与页面结果逐值相同（tests/site/test_snippets.py 实跑核对）。
 * 浏览器和 Node（测试）共用这份代码，不碰页面。
 */

export const LIMIT = 20000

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

/** get_data 只收 8 位日期：月份写成当月 1 日，季度写成季度第一天（取数函数会按月、按季比较）。 */
export function toDay(kind, value) {
  if (!value) return null
  const s = String(value)
  if (kind === 'month' && /^\d{6}$/.test(s)) return s + '01'
  if (kind === 'quarter') {
    const m = /^(\d{4})Q([1-4])$/.exec(s)
    return m ? `${m[1]}${['01', '04', '07', '10'][Number(m[2]) - 1]}01` : null
  }
  return s
}

const named = f => f?.name || f?.meaning

function py(value) {
  // JSON 的字符串写法在 Python 里同样合法（双引号、\" 和 \uXXXX 转义）
  return JSON.stringify(value)
}

function pyList(values) {
  return '[' + values.map(py).join(', ') + ']'
}

const RESERVED = new Set(`all analyse analyze and any array as asc asymmetric between both by case cast check collate
column constraint create cross current_date current_time default deferrable desc describe distinct do else end except
false fetch filter for foreign from full grant group having ilike in initially inner intersect into is isnull join
lateral leading left like limit month natural not notnull null offset on only or order outer over partition pivot
placing primary qualify quarter range references returning right rows select show similar summarize symmetric table
then to trailing true union unique unpivot using variadic when where window with within year`.split(/\s+/))

function ident(name) {
  return /^[a-z_][a-z0-9_]*$/.test(name) && !RESERVED.has(name) ? name : `"${name.replace(/"/g, '""')}"`
}

function sqlText(value) {
  return `'${String(value).replace(/'/g, "''")}'`
}

/** SQL 里的表名：tushare 的写 tushare.接口名，其他来源写 来源.名称（与 eaqs_api.query 的规则一致）。 */
export function sqlTable(id) {
  return id.includes('.') ? id.split('.').map(ident).join('.') : `tushare.${ident(id)}`
}

/**
 * 一次取数的参数（页面试运行和三种写法共用）。
 * @param {object} meta 站点数据里这张表的详情（_site/tables/<编号>.json）
 * @param {{start?: string, end?: string, codes?: string[], columns: string[]}} q 库里的写法；columns 是结果的列
 *   q.only 只要一部分行（涨停的）：跟结果要哪些列无关，那一列没勾也照样筛
 * @param {{total?: number, raw?: number, truncated?: boolean, tooBig?: boolean}} [result] 试运行的结果（决定用 get_data 还是 export；
 *   raw 是筛之前的行数，取数函数的上限按它算）
 */
export function request(meta, q, result = {}) {
  const { date, code, date_kind: kind } = meta.shape
  const codes = code ? (q.codes ?? []).filter(Boolean) : []
  // 换源期间：取数函数、SQL 按接缝日读（之前 tushare，之后备用源），写法里带上来源标记 _src，每行看得出来源
  const f = meta.failover
  const sw = date && f?.from ? { notice: f.notice ?? '', seam: f.from, standby: f.standby ?? '' } : null
  const columns = sw && !q.columns.includes('_src') ? [...q.columns, '_src'] : q.columns
  return {
    id: meta.id,
    name: meta.entry?.name ?? meta.id,
    source: meta.entry?.source_id === 'tushare' ? 'tushare' : (meta.entry?.source ?? ''),
    role: meta.entry?.role ?? '',
    date, code, kind,
    key: meta.shape.key ?? [],
    dateMeaning: named((meta.fields ?? []).find(f => f.field === date)) || date,
    start: date ? (q.start || null) : null,
    end: date ? (q.end || null) : null,
    codes,
    columns,
    switch: sw,
    whole: Boolean(result.truncated || result.tooBig || (result.raw ?? 0) > LIMIT),
    only: q.only ?? null,
    extra: Object.keys(q.only ?? {}).filter(c => !columns.includes(c)),   // 只用来筛、结果里不要的列
    total: result.raw ?? result.total,
  }
}

/** 只要一张表里的一部分（涨停、跌停、炸板在同一张表里，只要涨停的）：{ 列: 值 } 或 { 列: { not: [值…] } }。 */
const parts = only => Object.entries(only ?? {}).map(([c, v]) => [c, v?.not ?? [v], !!v?.not])

/** Python：结果不超过 20,000 行时用 get_data（与页面结果逐值相同）；超过时用 export 导出完整结果。 */
export function python(r) {
  const args = [py(r.id)]
  if (r.codes.length) args.push(`codes=${pyList(r.codes)}`)
  if (r.start) args.push(`start=${py(toDay(r.kind, r.start))}`)
  if (r.end) args.push(`end=${py(toDay(r.kind, r.end))}`)
  args.push(`fields=${pyList([...r.columns, ...r.extra])}`)
  if (r.codes.length && r.code !== 'ts_code') args.push(`code_field=${py(r.code)}`)
  const head = '# 在 EAQS-db 文件夹里运行，用 eaqs setup 准备好的 Python\n'
    + (r.switch ? `# ${r.switch.notice}；每行的 _src 是来源标记\n` : '') + 'import eaqs_api\n\n'
  if (r.whole) {
    args.push('fmt="csv"')
    return head + '# 结果超过单次 20,000 行的上限：用 export 把完整结果导出成文件\n'
      + `info = eaqs_api.export(\n    ${args.join(',\n    ')},\n)\n`
      + 'print(info)  # 文件在 runtime/exports/ 下，文件名见 filename\n'
      + parts(r.only).map(([c, v, not]) => `# 打开以后只留 ${c} ${not ? '不' : ''}是 ${v.join('、')} 的行\n`).join('')
  }
  args.push(`limit=${LIMIT}`, 'as_dataframe=True')
  const keep = parts(r.only).map(([c, v, not]) => `df = df[${not ? `~df[${py(c)}].isin(${pyList(v)})` : `df[${py(c)}] == ${py(v[0])}`}]  # 这张表里还有别的，只留要的这一部分\n`).join('')
    + (r.extra.length ? `df = df.drop(columns=${pyList(r.extra)})  # 只用来筛\n` : '')
  return head + `df = eaqs_api.get_data(\n    ${args.join(',\n    ')},\n)\n${keep}print(df)\n`
}

/** SQL：只读查询，用 eaqs_api.query(sql) 或 MCP 的 query 工具运行。分区辅助列（_p_ 开头）不在 SQL 里，写不出时返回 null。 */
export function sql(r) {
  // 换源期间 SQL 里有 _src 一列（取数函数同样按接缝日取两段）；其他 _ 开头的技术列、分区辅助列 SQL 里没有
  if (r.columns.some(c => c.startsWith('_') && !(c === '_src' && r.switch)) || (r.date && r.date.startsWith('_') && (r.start || r.end))) return null
  const where = []
  if (r.codes.length) where.push(`${ident(r.code)} IN (${r.codes.map(sqlText).join(', ')})`)
  if (r.start) where.push(`${ident(r.date)} >= ${sqlText(r.start)}`)
  if (r.end) where.push(`${ident(r.date)} <= ${sqlText(r.end)}`)
  for (const [c, v, not] of parts(r.only)) where.push(not ? `(${ident(c)} IS NULL OR ${ident(c)} NOT IN (${v.map(sqlText).join(', ')}))` : `${ident(c)} IN (${v.map(sqlText).join(', ')})`)
  const order = r.key.filter(k => !k.startsWith('_'))  // 与取数函数一样按主键排序
  const lines = [`-- 用 eaqs_api.query(sql, limit=${LIMIT}) 或 MCP 的 query 工具运行（只读）`,
    ...(r.switch ? [`-- ${r.switch.notice}；_src 是来源标记`] : []),
    `SELECT ${r.columns.map(ident).join(', ')}`, `FROM ${sqlTable(r.id)}`]
  if (where.length) lines.push(`WHERE ${where.join('\n  AND ')}`)
  if (order.length) lines.push(`ORDER BY ${order.map(ident).join(', ')}`)
  return lines.join('\n') + '\n'
}

/** 提示词：给接了 eaqs-db（MCP）的 AI。 */
export function prompt(r) {
  const cond = []
  if (r.codes.length) cond.push(`代码 ${r.codes.join('、')}`)
  if (r.start || r.end) {
    const a = r.start ? showDate(r.kind, r.start) : '最早'
    const b = r.end ? showDate(r.kind, r.end) : '最新'
    cond.push(`${r.dateMeaning} ${a} 至 ${b}`)
  }
  for (const [c, v, not] of parts(r.only)) cond.push(`只要 ${c} ${not ? '不' : ''}是 ${v.join('、')} 的行${r.extra.includes(c) ? `（取数时带上 ${c} 这一列才筛得了）` : ''}`)
  const fields = r.columns.filter(c => c !== r.date && c !== r.code && c !== '_src')
  const lines = [
    '请用 eaqs-db 数据库（MCP）取数。',
    `表：${r.id}（${r.name}，来源 ${r.source}）`,
    ...(r.switch ? [`注意：${r.switch.notice}。取到的每行有来源标记 _src，回答时写明哪些天来自备用源。`] : []),
    `条件：${cond.length ? cond.join('；') : '不限'}`,
    `字段：${(fields.length ? fields : r.columns).join(', ')}`,
  ]
  if (r.whole) {
    lines.push(`要求：结果约 ${(r.total ?? 0).toLocaleString('en-US')} 行，超过单次 20,000 行的上限，`
      + '请先用 describe_table 确认字段和单位，再用 export 导出完整结果，告诉我文件名；写明数据来源和数据截止日。')
  } else {
    lines.push('要求：先用 describe_table 确认字段和单位，再用 get_data 取数；列成表格；写明数据来源和数据截止日。')
  }
  return lines.join('\n') + '\n'
}
