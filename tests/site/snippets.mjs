// 「页面给的 Python 抽 20 个实跑」的 Node 一侧（tests/site/test_snippets.py 调用）。
// 用看板网页自己的代码：详情页的 Trial（打开页面时的默认取法、改条件、勾选字段、取数、三种写法、导出 CSV），
// 经 HTTP 读数据根，把每个取法的页面结果、页面给的 Python 和 SQL、导出的 CSV 写到输出目录。
// 用法：node snippets.mjs <数据根地址> <输入 JSON> <输出目录>
//   输入是 [{label, id, start?, end?, codes?, fields?}]：给了的项相当于在页面上改了（起止照页面上的写法，
//   如 2026-12-07，空字符串是清空；fields 是勾选的业务字段，[] 相当于「清空」）；没给的项保持打开页面时的默认。
// 输出目录里：cases.json，加每个取法导出的 CSV（与「导出 CSV」按钮同一个函数生成）。
// cases.json 里值的写法：64 位整数 {"i": "十进制"}，小数 {"d": "JS 的最短往返写法"}（-0 写 "-0"），
// 文字照写，空值 null，时间 {"t": "ISO 写法"}。
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import { Database, normalizeDate, kindOf } from '../../site/js/eaqs-data.js'
import * as snip from '../../site/js/snippets.js'
import { Trial } from '../../site/js/views/detail.js'
import { parquetMetadataAsync } from '../../site/vendor/hyparquet/index.js'

function tag(v) {
  if (v === null || v === undefined) return null
  if (typeof v === 'bigint') return { i: v.toString() }
  if (typeof v === 'number') return { d: Object.is(v, -0) ? '-0' : String(v) }
  if (v instanceof Date) return { t: v.toISOString() }
  if (typeof v === 'string' || typeof v === 'boolean') return v
  throw new Error(`没见过的取值类型：${typeof v}`)
}

/** 结果每列的物理类型（照这张表的 Parquet 元数据，与页面的取值各自独立）。 */
async function kinds(db, meta, columns) {
  const out = {}
  for (const f of meta.files.filter(x => x.rows > 0)) {
    const md = await parquetMetadataAsync(await db.open(f.path, f.bytes))
    for (const e of md.schema.slice(1)) if (columns.includes(e.name) && !(e.name in out)) out[e.name] = kindOf(e)
    if (columns.every(c => c in out)) break
  }
  return out
}

function day(kind, value, label) {
  if (!value) return ''
  const v = normalizeDate(kind, value)
  if (v === null) throw new Error(`${label}：日期写法不对（${value}）`)
  return v
}

const [base, input, outDir] = process.argv.slice(2)
const db = new Database(base)
const cases = JSON.parse(await readFile(input, 'utf8'))
await mkdir(outDir, { recursive: true })
const began = performance.now()
const out = []
for (const [n, c] of cases.entries()) {
  const meta = await db.table(c.id)
  const trial = new Trial(db, meta, await db.sample(c.id), null)
  const kind = meta.shape.date_kind
  // 页面上的操作（同 readForm：日期按页面上的写法读成库里的写法）
  if ('start' in c) trial.q.start = day(kind, c.start, c.label)
  if ('end' in c) trial.q.end = day(kind, c.end, c.label)
  if ('codes' in c) trial.q.codes = c.codes
  if ('fields' in c) trial.chosen = new Set(c.fields)
  const r = await trial.fetch()
  trial.accept(r)
  const req = trial.request()
  const { name, body } = trial.exported()
  const csv = `${String(n + 1).padStart(2, '0')}.csv`
  await writeFile(join(outDir, csv), body)
  out.push({
    label: c.label, id: c.id, shape: meta.shape.kind, q: { ...trial.q }, picked: trial.picked(),
    python: snip.python(req), sql: snip.sql(req), prompt: snip.prompt(req), whole: req.whole,
    total: r.total, truncated: r.truncated, tooBig: r.tooBig, files: r.files.length, mode: r.mode,
    columns: r.columns, kinds: await kinds(db, meta, r.columns), rows: r.rows.map(row => row.map(tag)),
    csv, exportName: name,
  })
}
await writeFile(join(outDir, 'cases.json'), JSON.stringify(out))
console.log(`EAQS OK snippets ${out.length} 个取法，用时 ${((performance.now() - began) / 1000).toFixed(1)} 秒`)
