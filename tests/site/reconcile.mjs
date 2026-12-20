// 逐值对账的 Node 一侧：用看板网页的读数模块（site/js/eaqs-data.js）经 HTTP 读，按 canon.py 的写法算每列的规范摘要。
// 用法：
//   node reconcile.mjs files <数据根地址> <输入 JSON> <输出 JSON> [auto|whole]
//       输入是 [{path, bytes}]：逐个文件读全部列
//   node reconcile.mjs query <数据根地址> <输入 JSON> <输出 JSON>
//       输入是 [{id, start, end, codes, fields, limit, maxBytes}]：按看板的取数（Database.query）取
// 类型必须对得上：64 位整数要是 BigInt，小数要是 number，文字要是 string，否则直接报错。
import { createHash } from 'node:crypto'
import { readFile, writeFile } from 'node:fs/promises'
import { Database, kindOf, COMPRESSORS } from '../../site/js/eaqs-data.js'
import { parquetMetadataAsync } from '../../site/vendor/hyparquet/index.js'

// 时间保留原始整数，统一成纳秒（与 canon.py 一样）
const RAW = {
  timestampFromMilliseconds: v => BigInt(v) * 1000000n,
  timestampFromMicroseconds: v => BigInt(v) * 1000n,
  timestampFromNanoseconds: v => BigInt(v),
}
const TAG = { I: 0x49, T: 0x54, D: 0x44, S: 0x53 }
const encoder = new TextEncoder()

class Sink {
  constructor() { this.hash = createHash('sha256'); this.buf = Buffer.allocUnsafe(1 << 20); this.pos = 0 }
  room(n) {
    if (this.pos + n > this.buf.length) {
      this.flush()
      if (n > this.buf.length) this.buf = Buffer.allocUnsafe(n)
    }
  }
  flush() { if (this.pos) { this.hash.update(this.buf.subarray(0, this.pos)); this.pos = 0 } }
  digest() { this.flush(); return this.hash.digest('hex') }
}

function canon(kind, values, name) {
  let nulls = 0
  if (kind === 'I' || kind === 'T' || kind === 'D') {
    const s = new Sink()
    for (let i = 0; i < values.length; i++) {
      const v = values[i]
      s.room(9)
      const b = s.buf, p = s.pos
      if (v === null || v === undefined) {
        b.fill(0, p, p + 9)
        nulls++
      } else if (kind === 'D') {
        if (typeof v !== 'number') throw new Error(`${name} 第 ${i} 行应是小数（number），读到 ${typeof v}`)
        b[p] = TAG.D
        if (Number.isNaN(v)) { b.fill(0, p + 1, p + 7); b[p + 7] = 0xf8; b[p + 8] = 0x7f } else b.writeDoubleLE(v, p + 1)
      } else {
        if (typeof v !== 'bigint') throw new Error(`${name} 第 ${i} 行应是 64 位整数（BigInt），读到 ${typeof v}`)
        b[p] = TAG[kind]
        b.writeBigInt64LE(v, p + 1)
      }
      s.pos += 9
    }
    return [kind, nulls, s.digest()]
  }
  if (kind === 'S') {
    const head = new Sink(), body = new Sink()
    for (let i = 0; i < values.length; i++) {
      const v = values[i]
      head.room(5)
      if (v === null || v === undefined) {
        head.buf.fill(0, head.pos, head.pos + 5)
        nulls++
      } else {
        if (typeof v !== 'string') throw new Error(`${name} 第 ${i} 行应是文字，读到 ${typeof v}`)
        body.room(v.length * 3)
        const { written } = encoder.encodeInto(v, body.buf.subarray(body.pos))
        body.pos += written
        head.buf[head.pos] = TAG.S
        head.buf.writeUInt32LE(written, head.pos + 1)
      }
      head.pos += 5
    }
    return [kind, nulls, head.digest() + ':' + body.digest()]
  }
  throw new Error(`对账不支持的类型：${name} ${kind}`)
}

async function files(db, items, mode) {
  const out = {}
  for (const { path, bytes } of items) {
    const r = await db.readColumns(path, bytes, { parsers: RAW })
    out[path] = {
      rows: r.rows, mode: r.stats.mode, fallback: r.stats.fallback,
      columns: r.names.map(n => {
        const values = r.columns[n]
        if (values.length !== r.rows) throw new Error(`${path} 的 ${n} 读到 ${values.length} 行，文件里是 ${r.rows} 行`)
        return [n, ...canon(r.kinds[n], values, `${path}:${n}`)]
      }),
    }
  }
  return out
}

async function queries(db, items) {
  const out = []
  for (const q of items) {
    const r = await db.query(q.id, { ...q, parsers: RAW })
    if (r.tooBig) { out.push({ id: q.id, tooBig: true, bytes: r.bytes, files: r.files }); continue }
    // 每列的类型照这张表第一个文件的元数据（与 Python 一侧各自独立地判断）
    const meta = await db.table(q.id)
    const first = meta.files.find(f => f.rows > 0)
    const md = await parquetMetadataAsync(await db.open(first.path, first.bytes))
    const kinds = Object.fromEntries(md.schema.slice(1).map(e => [e.name, kindOf(e)]))
    out.push({
      id: q.id, total: r.total, truncated: r.truncated, files: r.files, mode: r.mode, rows: r.rows.length,
      columns: r.columns.map((c, j) => [c, ...canon(kinds[c], r.rows.map(row => row[j]), `${q.id}:${c}`)]),
    })
  }
  return out
}

const [command, base, input, output, mode = 'auto'] = process.argv.slice(2)
const db = new Database(base, { mode })
const items = JSON.parse(await readFile(input, 'utf8'))
const began = performance.now()
const result = command === 'files' ? await files(db, items, mode) : command === 'query' ? await queries(db, items) : null
if (result === null) throw new Error(`不认识的命令：${command}`)
await writeFile(output, JSON.stringify({ result, ms: Math.round(performance.now() - began), compressors: Object.keys(COMPRESSORS) }))
console.log(`EAQS OK reconcile ${command} ${items.length} 项，用时 ${((performance.now() - began) / 1000).toFixed(1)} 秒`)
