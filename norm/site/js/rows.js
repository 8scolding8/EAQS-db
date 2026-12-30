// 取数里费力的那一段，按列做：从一个文件里挑出要的行、筛、排好、装成一包。不碰页面，也不发请求（文件由 eaqs-data.js 打开）。
// 看板里这一段在另一个线程跑（reader.js），页面不会卡；node 里直接跑，是同一份代码。
// 装成一包是为了过线程：一列数是一整块内存，直接交过去，不用一格一格地抄；页面收到再拆成一行一行（unpack），值和库里的一样。

/** 读一个文件里合条件的行。job：need 要哪几列，date/from/to 日期区间，code/codes 哪几个代码。返回 { n, cols }，cols 和 need 一个顺序，文件里没有的列是 null。 */
export async function readPart(file, { parquetMetadataAsync, parquetRead }, { need, date, from, to, code, codes }, options) {
  const metadata = await parquetMetadataAsync(file), present = new Set(metadata.schema.slice(1).map(e => e.name)), conditions = [], chunks = {}
  if (date && from) conditions.push({ [date]: { $gte: from } })
  if (date && to) conditions.push({ [date]: { $lte: to } })
  if (code && codes.length) conditions.push({ [code]: { $in: codes } })
  // 条件交给读数库只用来跳过整段不沾边的；剩下的行在下面按列挑，不先拼成一行一个对象（几十列的表，拼对象比解码还慢）
  await parquetRead({
    ...options, file, metadata, columns: need.filter(c => present.has(c)), filter: conditions.length ? { $and: conditions } : undefined, rowFormat: 'object',
    onChunk: ({ columnName, columnData, rowStart }) => (chunks[columnName] ??= []).push([rowStart, columnData]),
  })
  for (const list of Object.values(chunks)) list.sort((a, b) => a[0] - b[0])
  let at = null
  if (date && (from || to)) at = where(chunks[date], at, v => v !== null && v !== undefined && (!from || v >= from) && (!to || v <= to))
  if (code && codes.length) { const want = new Set(codes); at = where(chunks[code], at, v => want.has(v)) }
  return { n: at ? at.length : Number(metadata.num_rows), cols: need.map(c => (chunks[c] ? take(chunks[c], at) : null)) }
}

/** 哪几行合条件（文件里的第几行，从小到大）。only：只在这几行里挑；没有就是全部。 */
function where(chunks = [], only, ok) {
  const out = []
  if (!only) { for (const [start, data] of chunks) for (let i = 0; i < data.length; i++) if (ok(data[i])) out.push(start + i) }
  else { let k = 0; for (const i of only) { while (i >= chunks[k][0] + chunks[k][1].length) k++; if (ok(chunks[k][1][i - chunks[k][0]])) out.push(i) } }
  return out
}

/** 一列里的这几行；at 没有就是整列。 */
function take(chunks, at) {
  if (!at) return chunks.length === 1 ? chunks[0][1] : chunks.flatMap(([, d]) => Array.from(d))
  const out = new Array(at.length)
  for (let j = 0, k = 0; j < at.length; j++) { while (at[j] >= chunks[k][0] + chunks[k][1].length) k++; out[j] = chunks[k][1][at[j] - chunks[k][0]] }
  return out
}

/** 几个文件的行接起来，筛（来源撤掉的 gone、只要一部分的 only）、按主键排、截到 limit 行，装成一包。raw 是筛 only 之前的行数，total 是截之前的。 */
export function arrange(parts, { need, columns, key, gone, only, limit }) {
  const n = parts.reduce((s, p) => s + p.n, 0), cols = need.map((_, i) => (parts.length === 1 ? parts[0].cols[i] : parts.flatMap(p => (p.cols[i] ? Array.from(p.cols[i]) : new Array(p.n).fill(null)))))
  const of = c => cols[need.indexOf(c)]
  let at = Array.from({ length: n }, (_, i) => i)
  if (gone) at = kept(at, gone, of)
  const raw = at.length
  if (only) at = kept(at, only, of)
  at = sorted(at, key.map(of))
  const total = at.length
  if (total > limit) at = at.slice(0, limit)
  return { raw, total, n: at.length, cols: Object.fromEntries(columns.map(c => [c, packed(of(c), at)])) }
}

/** 每一列都要对上，和 eaqs-data.js 的 fits 同一条规矩：{列: 值} 是等于，{列: {not: […]}} 是除了这几个。 */
function kept(at, only, of) {
  for (const [c, v] of Object.entries(only)) { const col = of(c), ok = v?.not ? x => !v.not.includes(x) : x => x === v; at = at.filter(i => ok(String(col?.[i] ?? null))) }
  return at
}

/** 主键比大小：空的排最后。 */
function compare(a, b) {
  if (a === b) return 0
  if (a === null || a === undefined) return 1
  if (b === null || b === undefined) return -1
  return a < b ? -1 : 1
}

/** 按主键排，一样的照原来的先后。先把每一列换成名次再比：几十万行里日期、代码翻来覆去就那几千个，比名次比逐个比字快得多。 */
function sorted(at, keys) {
  if (!keys.length || at.length < 2) return at
  const ranks = []
  let span = at.length
  for (const col of keys) {
    const seen = new Map()
    let kind = null
    for (const i of at) {
      const v = col?.[i] ?? null, t = v === null ? null : typeof v
      if (t) { kind ??= t; if (t !== kind || v !== v) return slowly(at, keys) }   // 一列里混着几种，或者有不是数的数：照老办法逐个比
      seen.set(v, 0)
    }
    ;[...seen.keys()].sort(compare).forEach((v, k) => seen.set(v, k))
    ranks.push([col, seen])
    span *= seen.size
  }
  if (span > Number.MAX_SAFE_INTEGER) return slowly(at, keys)
  const n = at.length, order = new Float64Array(n)
  for (let j = 0; j < n; j++) { let k = 0; for (const [col, seen] of ranks) k = k * seen.size + seen.get(col?.[at[j]] ?? null); order[j] = k * n + j }
  order.sort()
  return Array.from(order, k => at[k % n])
}
const slowly = (at, keys) => at.map((i, j) => [i, j]).sort((a, b) => {
  for (const col of keys) { const c = compare(col?.[a[0]], col?.[b[0]]); if (c) return c }
  return a[1] - b[1]
}).map(x => x[0])

const BIG = 1n << 63n
/** 一列装成一块：数是 Float64Array，64 位整数是 BigInt64Array，字是「第几个字」加一张字表；nil 记哪几格是空的。混着几种的照原样。 */
function packed(col, at) {
  const n = at.length
  let kind = null, nil = null
  for (let j = 0; j < n; j++) {
    const v = col?.[at[j]] ?? null
    if (v === null) { (nil ??= new Uint8Array(n))[j] = 1; continue }
    const t = typeof v
    kind ??= t
    if (t !== kind || t === 'bigint' && (v >= BIG || v < -BIG) || !['number', 'bigint', 'string'].includes(t)) return { v: Array.from(at, i => col[i] ?? null) }
  }
  if (!kind) return { n }   // 整列是空的
  if (kind === 'string') {
    const words = new Map(), v = new Int32Array(n)
    for (let j = 0; j < n; j++) { const s = col[at[j]] ?? null; if (s === null) continue; let k = words.get(s); if (k === undefined) words.set(s, k = words.size); v[j] = k }
    return { v, nil, words: [...words.keys()] }
  }
  const v = kind === 'number' ? new Float64Array(n) : new BigInt64Array(n)
  for (let j = 0; j < n; j++) if (!nil?.[j]) v[j] = col[at[j]]
  return { v, nil }
}

/** 一包里可以整块交过去的内存。 */
export const blocks = pack => Object.values(pack.cols).flatMap(c => [ArrayBuffer.isView(c.v) ? c.v.buffer : null, c.nil?.buffer].filter(Boolean))

/** 一列的取法：给第几行，还那一格的值（空的是 null）。 */
export const reader = ({ v, nil, words }) => (!v ? () => null : words ? (nil ? i => (nil[i] ? null : words[v[i]]) : i => words[v[i]]) : nil ? i => (nil[i] ? null : v[i]) : i => v[i])

/** 拆成一行一行，列照 columns 的先后。limit：只要前几行。 */
export function unpack(pack, columns, limit = Infinity) {
  const n = Math.min(pack.n, limit), get = columns.map(c => reader(pack.cols[c])), rows = new Array(n)
  for (let i = 0; i < n; i++) { const row = new Array(get.length); for (let j = 0; j < row.length; j++) row[j] = get[j](i); rows[i] = row }
  return rows
}
