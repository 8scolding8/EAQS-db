/**
 * EAQS-db 读数模块（第二版计划 4.5）。看板网页（浏览器）和对账测试（Node 18 以上）用的是同一份代码。
 *
 * 只读数据根（网页旁边的 data/）里的两类文件，全部用相对地址，不连任何外部地址：
 *   _site/*.json   站点数据（eaqs site build 生成：总览、分类树、每张表的详情和样例）
 *   *.parquet      数据文件（清单里登记的分区；读数库 hyparquet，zstd 解压用 fzstd，都在 ../vendor/）
 *
 * - 分段读（HTTP Range）：只取用到的列。服务器不支持分段（回 200）、分段请求出错或回来的长度不对时，
 *   自动改为整文件读，结果不变（stats.mode 记下用的是哪种，stats.fallback 记下为什么改）。
 * - 取数（query）：与取数函数 eaqs_norm.get 同一套规则（页面上给的 Python 代码取到的数与页面相同）：
 *   先按清单里每个文件的起止日挑文件，再用读数库的过滤条件（日期区间、代码）取行，按完整主键稳定排序；
 *   默认字段是业务字段（不含来源标记、采集时间两个技术列和 _p_ 开头的分区列），指定字段时日期列、代码列总在前面。
 * - 上限：结果最多 20,000 行（多的截断并标明）；预计要读的文件超过 200 MB 不在浏览器里读，
 *   返回 tooBig，由页面提示改用 Python。
 * - 读文件、解压、挑行、排序在另一个线程做（reader.js），页面不卡；没有线程可用（node、浏览器不给）就在原地做，是同一份代码（rows.js）。
 *   刚读过的字节和结果留 20 秒：打开一张表时，上面的表、取数台、走势要的多半是同一批数，只读一次、只解一次。
 * - 取值：文字是字符串，小数是 number，64 位整数是 BigInt（不丢精度），空值是 null。
 */
import { R, isTech, isEmpty, GONE } from './roles.js'
import { readPart, arrange, unpack } from './rows.js'

// 读数库和 zstd 解压到真正读 Parquet 时才加载（动态导入）。目录、质量、来源几页用不到它们；
// 静态导入时首页要先逐层下载读数库的 30 多个文件，S5 实测把首页取站点数据推迟了约 1 秒。
let libs = null
let zstd = null
export function parquetLibs() {
  libs ??= Promise.all([import('../vendor/hyparquet/index.js'), import('../vendor/fzstd/index.mjs')])
    .then(([hyparquet, fzstd]) => { zstd = fzstd.decompress; return hyparquet })
    .catch(err => { libs = null; throw err })  // 加载失败不记住，下次再试
  return libs
}

/** 解压函数表（传给读数库）。只在 parquetLibs() 加载完之后用到。 */
export const COMPRESSORS = Object.freeze({ ZSTD: input => zstd(input) })
export const MAX_ROWS = 20000
export const MAX_BYTES = 200 * 1000 * 1000  // 十进制 200 MB（计划 4.3，页面上写 200.00 MB）

/** 浏览器自己报的断网（各家浏览器写法不同，都是一长串英文）换成一句人话；别的错照原样。 */
export const OFFLINE = /^(localhost|127(\.\d+){3}|\[::1\])$/.test(globalThis.location?.hostname ?? '')
  ? '看板程序停了，重新打开启动看板'   // 在自己电脑上开的：断的不是网，是那个黑窗口关了
  : '网断了，没取到，过一会儿再试'
const CUT = /failed to fetch|fetch failed|networkerror|network error|load failed|error loading dynamically imported|importing a module script failed/i
export const plainly = err => (CUT.test(err?.message ?? '') ? new Error(OFFLINE, { cause: err }) : err)

/** 读数统计：mode 是 range（分段）或 whole（整文件），fallback 是改为整文件读的原因。 */
export function newStats() {
  return { mode: null, fallback: null, requests: 0, bytes: 0 }
}

/** 文件的大小和清单写的不一样：清单写好以后，文件又更新过。size 是现在的大小。 */
class Resized extends Error {
  constructor(url, was, size) {
    super(was === size ? `文件正在更新：${url}` : `文件大小与清单不符：${url}（清单 ${was} 字节，实际 ${size} 字节）`)
    this.size = size
  }
}
/** 分段读的回答里写着整个文件现在多大（Content-Range: bytes 0-99/1234）；没写的、压缩过再传的（那是压缩后的大小）返回 null。 */
const sizeOf = res => { const m = !res.headers?.get?.('content-encoding') && /\/(\d+)$/.exec(res.headers?.get?.('content-range') ?? ''); return m ? Number(m[1]) : null }

function cancel(res) {
  try { res.body?.cancel?.().catch?.(() => {}) } catch { /* 已经读完或不支持 */ }
}

/**
 * HTTP 上的文件（读数库要的 AsyncBuffer：byteLength + slice）。
 * byteLength 来自清单（不用再发 HEAD）。mode：auto（先分段，不行再整文件）或 whole（直接整文件）。
 */
export function httpFile(url, byteLength, { fetch = globalThis.fetch.bind(globalThis), mode = 'auto', stats = newStats() } = {}) {
  if (!Number.isSafeInteger(byteLength) || byteLength < 0) throw new Error(`文件大小未知：${url}`)
  let whole, tag = null   // tag 是文件的版本号（ETag）：一个文件分几次读，中途换了新的就从头再读，不把两版拼在一起

  function checked(buffer) {
    stats.requests++
    stats.bytes += buffer.byteLength
    if (buffer.byteLength !== byteLength) throw new Resized(url, byteLength, buffer.byteLength)
    return buffer
  }

  function wholeFile(reason, response) {
    if (!whole) {
      stats.mode = 'whole'
      if (reason) stats.fallback = reason
      whole = (response ? Promise.resolve(response) : fetch(url, { cache: 'no-cache' }))
        .then(res => {
          if (!res.ok) throw new Error(`读不到 ${url}：HTTP ${res.status}`)
          return res.arrayBuffer()
        })
        .then(checked)
    } else if (response) {
      cancel(response)
    }
    return whole
  }

  return {
    byteLength,
    async slice(start, end) {
      const stop = end ?? byteLength
      if (whole || mode === 'whole') return (await wholeFile(null)).slice(start, stop)
      let res
      try {
        res = await fetch(url, { headers: { Range: `bytes=${start}-${stop - 1}` }, cache: 'no-cache' })
      } catch (err) {
        return (await wholeFile(`分段请求出错（${err?.message ?? err}），改为整文件读`)).slice(start, stop)
      }
      const size = res.status === 206 || res.status === 416 ? sizeOf(res) : null
      if (size !== null && size !== byteLength) {
        cancel(res)
        throw new Resized(url, byteLength, size)
      }
      if (res.status === 206) {
        const now = res.headers?.get?.('etag') ?? null
        if (tag && now && now !== tag) { cancel(res); throw new Resized(url, byteLength, byteLength) }
        tag ??= now
        const buffer = await res.arrayBuffer()
        stats.requests++
        stats.bytes += buffer.byteLength
        if (buffer.byteLength === stop - start) {
          stats.mode ??= 'range'
          return buffer
        }
        return (await wholeFile('分段读回来的长度不对，改为整文件读')).slice(start, stop)
      }
      if (res.status === 200) {
        // 服务器不认 Range，回的就是整个文件：直接用它
        return (await wholeFile('服务器不支持分段读（回 200），改为整文件读', res)).slice(start, stop)
      }
      cancel(res)
      return (await wholeFile(`分段请求返回 HTTP ${res.status}，改为整文件读`)).slice(start, stop)
    },
  }
}

const SMALL = 1 << 19   // 不到 512 KB 的文件一次读完
/** 读过的段留着：再要的时候只去取还没有的那几截，同时要同一段的只发一次请求。 */
function pieces(file) {
  const { byteLength } = file, have = []   // [从, 到, 取这一段的 Promise]，按从哪起排好，互不重叠
  const add = (a, b) => {
    const seg = [a, b, Promise.resolve(file.slice(a, b))]
    seg[2].catch(() => { const i = have.indexOf(seg); if (i >= 0) have.splice(i, 1) })   // 没取到的不留，下次再取
    have.push(seg)
    have.sort((x, y) => x[0] - y[0])
  }
  return {
    byteLength,
    async slice(start, end = byteLength) {
      const from = start < 0 ? Math.max(0, byteLength + start) : start
      if (byteLength < SMALL && !have.length) add(0, byteLength)
      let at = from
      for (const [a, b] of [...have]) { if (b <= at || a >= end) continue; if (a > at) add(at, a); at = b }
      if (at < end) add(at, end)
      const segs = have.filter(([a, b]) => a < end && b > from), got = await Promise.all(segs.map(s => s[2]))
      if (segs.length === 1) return segs[0][0] === from && segs[0][1] === end ? got[0] : got[0].slice(from - segs[0][0], end - segs[0][0])
      const out = new Uint8Array(end - from)
      segs.forEach(([a, b], i) => { const x = Math.max(a, from); out.set(new Uint8Array(got[i], x - a, Math.min(b, end) - x), x - from) })
      return out.buffer
    },
  }
}

const HOLD = 20000, ROOM = 64e6   // 刚读过的留多久（毫秒）、文件最多一共留多少字节
/** 留一小会儿的东西：过了时间、太多了就丢，先丢最早的。weight 是这一样有多重。 */
function shelf(room) {
  const all = new Map(), drop = () => { const now = Date.now(); let sum = 0; for (const [k, x] of [...all].reverse()) { sum += x.weight; if (now - x.at > HOLD || sum > room && sum > x.weight) all.delete(k) } }
  return {
    get(key) { drop(); return all.get(key)?.value },
    put(key, value, weight = 1) { all.set(key, { value, weight, at: Date.now() }); drop(); setTimeout(drop, HOLD + 100)?.unref?.(); return value },
    drop: key => all.delete(key),
  }
}

/** 打开一个文件。at：{ fetch, mode, sizes, files }——怎么取、文件现在多大、刚打开过的。返回 { file, stats }。 */
async function openFile(at, url, bytes) {
  const key = `${url} ${bytes}`, old = at.files.get(key)
  if (old) return old
  const stats = newStats()
  return at.files.put(key, { file: pieces(httpFile(url, bytes, { fetch: at.fetch, mode: at.mode, stats })), stats }, Math.min(bytes, 16e6))
}

/**
 * 打开一个文件，交给 work 去读。每晚更新的那几分钟（文件换了、清单还没重写），还有页面开着没刷新的时候，
 * 文件比清单写的大或小：按它现在的大小从头再读，不报错。work 可能被叫两三次，读到的东西要每次重新装。
 */
async function reading(at, url, bytes, stats, work) {
  for (let size = at.sizes.get(url) ?? bytes, left = 3; ; left--) {
    const { file, stats: own } = await openFile(at, url, size), was = { ...own }
    try {
      const got = await work(file)
      stats.mode = own.mode ?? stats.mode   // 这几段刚读过、这次没发请求的，写的是当时怎么读的
      stats.fallback = own.fallback ?? stats.fallback
      stats.requests += own.requests - was.requests
      stats.bytes += own.bytes - was.bytes
      return got
    } catch (err) {
      at.files.drop(`${url} ${size}`)   // 没读成的不留着
      if (!(err instanceof Resized) || !left) throw err
      size = err.size
      at.sizes.set(url, size)
    }
  }
}

/** 怎么取数据文件、刚打开过哪些。 */
export const opener = ({ fetch = globalThis.fetch.bind(globalThis), mode = 'auto' } = {}) => ({ fetch, mode, sizes: new Map(), files: shelf(ROOM) })

/** 一次取数：读几个文件、挑行、排好，装成一包（rows.js）。job 里只有字和数，能原样交给另一个线程。 */
export async function readJob(at, job, parsers) {
  const lib = await parquetLibs(), stats = newStats(), parts = []
  for (const f of job.files) parts.push(await reading(at, f.url, f.bytes, stats, file => readPart(file, lib, job, { compressors: COMPRESSORS, parsers })))
  return { ...arrange(parts, job), stats }
}

/** 另一个线程（reader.js）。返回 run(job)，不给 job 就只是先开起来；浏览器不给开、开了没起来的，run 给 null，由叫它的人在原地做。 */
function helper() {
  let worker = null, serial = 0
  const waiting = new Map(), gone = () => { worker?.terminate(); worker = null; for (const [, done] of waiting) done(null); waiting.clear() }
  return job => {
    try { worker ??= Object.assign(new Worker(new URL('./reader.js', import.meta.url), { type: 'module' }), { onerror: e => { e.preventDefault?.(); gone() }, onmessageerror: gone,
      onmessage: ({ data }) => { const done = waiting.get(data.id); waiting.delete(data.id); done?.(data) } }) } catch { return Promise.resolve(null) }
    if (!job) return null
    return new Promise(done => { waiting.set(++serial, done); worker.postMessage({ id: serial, job }) })
  }
}

/** 64 位整数等转成适合显示、导出的文字。 */
export function text(value) {
  if (value === null || value === undefined) return ''
  if (typeof value === 'number') return Number.isNaN(value) ? 'NaN' : String(value)
  if (value instanceof Date) return value.toISOString()
  return String(value)
}

/** 导出 CSV（UTF-8 带 BOM，Excel 能直接打开）。 */
export function toCSV(columns, rows) {
  const cell = v => {
    const s = text(v)
    return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
  }
  const lines = [columns.map(cell).join(',')]
  for (const row of rows) lines.push(row.map(cell).join(','))
  return '﻿' + lines.join('\r\n') + '\r\n'
}

/** 页面上的日期写法（2026-12-07、2026-12、2026Q3）→ 库里的写法（20261207、202612、2026Q3）。 */
export function normalizeDate(kind, value) {
  if (value === null || value === undefined || value === '') return null
  const w = /^(\d{4})\s*[-/.年\s]\s*(\d{1,2})(?:\s*[-/.月\s]\s*(\d{1,2}))?\s*[月日]?$/.exec(String(value).trim())   // 月和日没补零的（2026-12-8、2026/12/8、2026年12月8日）也认
  const s = w ? w[1] + w[2].padStart(2, '0') + (w[3]?.padStart(2, '0') ?? '') : String(value).trim().toUpperCase().replace(/[-/.\s]/g, '')
  if (kind === 'quarter') return /^\d{4}Q[1-4]$/.test(s) ? s : null
  if (kind === 'month') return /^\d{6}$/.test(s) ? s : (/^\d{8}$/.test(s) ? s.slice(0, 6) : null)
  return /^\d{8}$/.test(s) ? s : null
}

/** 登记了单位的列就是数。来源有时把它存成文字（「4」「850.4239」），直接拿来写、拿来排都会错。 */
const NUMBER = /^[-+]?(\d+\.?\d*|\.\d+)(e[-+]?\d+)?$/i
const UNITLESS = new Set(['—', '', '未注明'])
/**
 * 把登记了单位、却存成文字的列换成数。fields 是登记的字段（要 field、unit、values）。整列里有一格不是数，这一列就不动。
 * 不改传进来的行（下载、代码取回来的还是库里的原样）：有要换的才另做一份。返回 { rows, was }，was(行) 是换之前的那一行。
 */
export function asNumbers(columns, rows, fields) {
  const own = new Map(fields.map(f => [f.field, f]))
  const at = columns.map((c, i) => [own.get(c), i]).filter(([f, i]) => f && !f.values && !UNITLESS.has(f.unit ?? '')
    && rows.some(r => typeof r[i] === 'string' && r[i] !== '') && rows.every(r => typeof r[i] !== 'string' || r[i] === '' || NUMBER.test(r[i]))).map(x => x[1])
  if (!at.length) return { rows, was: r => r }
  const old = new Map()
  const out = rows.map(r => { const n = [...r]; for (const i of at) if (typeof n[i] === 'string') n[i] = n[i] === '' ? null : Number(n[i]); old.set(n, r); return n })
  return { rows: out, was: r => old.get(r) ?? r }
}

function unique(list) {
  return [...new Set(list.filter(Boolean))]
}

/** 业务字段：取数函数默认返回的字段（去掉每行都带的来源、时间几列）。 */
export function isBusiness(name) {
  return !isTech(name)
}
/** 这几列要读多少字节：一列占文件几分之几由生成程序量好（meta.share）；没量过的按整个文件算。 */
/** 自动读的上限：从本机打开的，读硬盘很快，放宽到 80 MB；从网上打开的 20 MB。再大等人点。 */
export const AUTO = /^(127\.|localhost$|\[::1\])/.test(globalThis.location?.hostname ?? '') ? 80e6 : 20e6
export const weigh = (meta, files, columns) => { const s = meta.share, part = !s || !columns ? 1 : Math.min(1, columns.reduce((n, c) => n + (s[c] ?? .02), 0)); return files.reduce((n, f) => n + (f.read ?? f.bytes), 0) * part }

/**
 * 只看几个代码、这张表又按代码另存过一份（data/by_code/，eaqs_db/norm.py）：把要读的文件换成那几份，行和列跟原表一样。
 * read 是大概要读多少：一份里按代码排好、分成小段，看一只只读它那一两段。
 */
export function forCodes(meta, codes) {
  const want = [...new Set((codes ?? []).map(c => String(c).trim().toUpperCase()).filter(Boolean))]
  // 每天新增的日子另放一小份（by_code_parts：一段有两个文件，早的在前）；没有分开放的还是一段一个文件（by_code）
  const at = meta.by_code_parts ?? (meta.by_code && Object.fromEntries(Object.entries(meta.by_code).map(([k, x]) => [k, [{ path: `by_code/${meta.id}/${k}.parquet`, ...x }]])))
  if (!at || !want.length || want.length > 12 || !want.every(c => /^\d{6}\.[A-Z]+$/.test(c))) return meta
  const keys = [...new Set(want.map(c => c.slice(4, 6)))]
  return { ...meta, files: keys.flatMap(k => at[k] ?? []).map(f => ({ ...f, read: Math.min(1, 3 / f.stocks) * f.bytes })) }
}

export class Database {
  /**
   * @param {string|URL} base 数据根的地址（网页里默认是 data/，相对于网页；Node 里要写完整地址）
   * @param {{fetch?: typeof fetch, mode?: 'auto'|'whole'}} [options]
   */
  constructor(base = 'data/', { fetch, mode = 'auto' } = {}) {
    const page = globalThis.location?.href
    this.base = new URL(base, page)
    if (!this.base.href.endsWith('/')) this.base = new URL(this.base.href + '/')
    this.fetch = fetch ?? globalThis.fetch.bind(globalThis)
    this.mode = mode
    this.cache = new Map()
    this.at = opener({ fetch: this.fetch, mode })
    this.asked = shelf(3)   // 刚取过的几次结果
    this.away = !fetch && mode === 'auto' && globalThis.document && globalThis.Worker ? helper() : null
  }

  /** 马上要读数据文件了：先把另一个线程开起来、读数库装上。 */
  warm() { this.away?.() }

  url(path) {
    return new URL(path.split('/').map(encodeURIComponent).join('/'), this.base).href
  }

  json(path) {
    if (!this.cache.has(path)) {
      const p = this.fetch(this.url(path), { cache: 'no-cache' }).then(res => {
        if (!res.ok) throw new Error(`读不到 ${path}：HTTP ${res.status}`)
        return res.json()
      }).catch(err => { throw plainly(err) })
      p.catch(() => this.cache.delete(path))
      this.cache.set(path, p)
    }
    return this.cache.get(path)
  }

  /** 总览、分类树、表列表、搜索用的字段。 */
  index() { return this.json('_site/index.json') }

  /** 现在库里最新的总目录，不用记着的那份：看数据库更新过没有。 */
  async latest() {
    const res = await this.fetch(this.url('_site/index.json'), { cache: 'no-cache' })
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    return res.json()
  }

  /** 一张表的详情（概览、字段、文件、检查、更新、形态）。 */
  table(id) { return this.json(`_site/tables/${id}.json`) }

  /** 一张表最新 10 行（没有数据的表返回 null）。 */
  async sample(id) {
    try {
      return await this.json(`_site/samples/${id}.json`)
    } catch {
      return null
    }
  }

  /**
   * 一本名单：Map(代码 → 名字)。只读名单文件里的两列（公募基金三万多只，约 400 KB），读过一次就记着。
   * 页面先把表画出来，再叫它；读不到时抛错，由页面决定照旧写代码。
   */
  names(book) {
    const key = `names:${book}`
    if (!this.cache.has(key)) {
      const p = Promise.all((R.books[book] ?? []).map(async ([id, code, name]) => {
        const meta = await this.table(id)
        const now = R.now?.[id]   // 同一个代码有新旧两行的（申万行业），还在用的那行排在后面，留下的就是它
        const parts = await Promise.all(meta.files.filter(f => f.rows).map(f => this.readColumns(f.path, f.bytes, { columns: now ? [code, name, now] : [code, name] })))
        const rows = parts.flatMap(x => Array.from(x.columns[code], (c, i) => [c, x.columns[name][i], now ? Number(x.columns[now][i]) : 0]))
        return now ? rows.sort((a, b) => a[2] - b[2]) : rows
      })).then(lists => new Map(lists.flat().filter(x => x[0] && x[1])))
      p.catch(() => this.cache.delete(key))
      this.cache.set(key, p)
    }
    return this.cache.get(key)
  }

  /**
   * 读一个文件的若干列（不拼行，给对账和图表用）。
   * 返回 { rows, names, kinds, columns: {列名: 取值数组}, stats }。kinds 是每列的物理类型。
   */
  async readColumns(...args) {
    try { return await this.#readColumns(...args) } catch (err) { throw plainly(err) }
  }

  async #readColumns(path, bytes, { columns, parsers } = {}) {
    const stats = newStats()
    const { parquetMetadataAsync, parquetRead } = await parquetLibs()
    return reading(this.at, this.url(path), bytes, stats, async file => {
      const metadata = await parquetMetadataAsync(file)
      const leaves = metadata.schema.slice(1)
      const names = leaves.map(e => e.name).filter(n => !columns || columns.includes(n))
      const kinds = Object.fromEntries(leaves.filter(e => names.includes(e.name)).map(e => [e.name, kindOf(e)]))
      const chunks = Object.fromEntries(names.map(n => [n, []]))
      await parquetRead({
        file, metadata, columns: names, compressors: COMPRESSORS, parsers,
        onChunk: ({ columnName, columnData, rowStart }) => chunks[columnName].push([rowStart, columnData]),
      })
      const out = {}
      for (const n of names) {
        const parts = chunks[n].sort((a, b) => a[0] - b[0])
        out[n] = parts.length === 1 ? parts[0][1] : parts.flatMap(([, d]) => Array.from(d))
      }
      return { rows: Number(metadata.num_rows), names, kinds, columns: out, stats }
    })
  }

  /**
   * 取数（试运行）：按日期区间、代码、字段取一张表的数据。
   * @param {string} id 表编号
   * @param {{start?: string, end?: string, codes?: string[], fields?: string[], only?: object, limit?: number, maxBytes?: number, parsers?: object, packed?: boolean}} [q]
   *   不给 fields 时取全部业务字段，结构里留了位置、来源没有数的列（暂无）不取。only 只要一部分行（fits）：不管那一列要不要都照样筛，先筛再截前 limit 行；结果的 raw 是筛之前的行数。
   *   packed：不拆成一行一行，给 pack（rows.js 的 reader 按列取），几十万行的走势用。
   */
  async query(...args) {
    try { return await this.#query(...args) } catch (err) { throw plainly(err) }
  }

  async #query(id, { start, end, codes, fields, only, limit = MAX_ROWS, maxBytes = MAX_BYTES, parsers, packed = false } = {}) {
    const began = (globalThis.performance ?? Date).now()
    const meta = forCodes(await this.table(id), codes)
    const { date, code, date_kind: kind } = meta.shape
    const from = date ? normalizeDate(kind, start) : null
    const to = date ? normalizeDate(kind, end) : null
    if ((start && date && !from) || (end && date && !to)) throw new Error('日期写法不对（日：2026-12-07；月：2026-12；季：2026Q3）')
    let files = meta.files.filter(f => f.rows > 0)
    if (date) {
      files = files.filter(f => !f.first || !f.last || ((!from || f.last >= from) && (!to || f.first <= to)))
    }
    const all = meta.fields.map(f => f.field), gone = all.includes('CHANGE_FLAG') ? GONE : null   // 来源撤掉的行还在表里：不给
    const columns = fields?.length ? unique([date, code, ...fields]).filter(c => all.includes(c)) : meta.fields.filter(f => isBusiness(f.field) && !isEmpty(f)).map(f => f.field)
    const bytes = files.reduce((s, f) => s + f.bytes, 0)
    const base = { id, files: files.map(f => f.path), bytes, start: from, end: to }
    if (weigh(meta, files, unique([...columns, ...Object.keys(gone ?? {})])) > maxBytes) return { ...base, tooBig: true, columns: [], rows: [], total: 0, raw: 0, truncated: false }
    const wanted = (codes ?? []).map(c => String(c).trim()).filter(Boolean)
    const key = (meta.shape.key ?? []).filter(k => all.includes(k))
    const picks = Object.keys({ ...gone, ...only }), lost = picks.find(c => !all.includes(c))
    if (lost) throw new Error(`这张表里没有「${lost}」这一列，筛不了`)
    const need = unique([...columns, ...key, ...picks])  // 排序要用主键、筛行要用 only 里的列，不在结果里也要读
    const job = { files: files.map(f => ({ url: this.url(f.path), bytes: f.bytes })), need, columns, date, from, to, code, codes: wanted, gone, only: only ?? null, key, limit }
    const got = await this.#answer(job, parsers), { raw, total, stats } = got
    const ms = Math.round((globalThis.performance ?? Date).now() - began)
    return { ...base, tooBig: false, columns, key, ...(packed ? { pack: got } : { rows: unpack(got, columns, limit) }), total, raw, truncated: total > limit, mode: stats.mode, fallback: stats.fallback,
      requests: stats.requests, read: stats.bytes, ms }
  }

  /** 照 job 取回来的那一包。刚问过一样的（列的先后、只要前几行不算不一样）直接给那一份，正在读的等同一份。 */
  #answer(job, parsers) {
    if (parsers) return readJob(this.at, job, parsers)
    const { limit, columns, need, ...rest } = job, key = JSON.stringify([rest, [...columns].sort(), [...need].sort()]), old = this.asked.get(key)
    if (old && old.limit >= limit) return old.got
    const got = (async () => {
      const r = await this.away?.(job)
      if (!r) return readJob(this.at, job)
      if (r.error) throw new Error(r.error)
      return r.got
    })()
    got.catch(() => this.asked.drop(key))
    return this.asked.put(key, { limit, got }).got
  }
}

/** 只看哪些行：only 里每一列都要对上。{列: 值} 是等于，{列: {not: […]}} 是除了这几个。 */
export const fits = (only, get) => Object.entries(only).every(([c, v]) => (v?.not ? !v.not.includes(String(get(c))) : String(get(c)) === v))

/** 列的物理类型：S 文字、I 64 位整数、T 时间、D 小数、i 32 位整数、F 单精度、B 布尔、X 其他。 */
export function kindOf(element) {
  const logical = element.logical_type?.type
  switch (element.type) {
    case 'BYTE_ARRAY': return 'S'
    case 'INT64': return logical === 'TIMESTAMP' || element.converted_type?.startsWith('TIMESTAMP') ? 'T' : 'I'
    case 'DOUBLE': return 'D'
    case 'INT32': return 'i'
    case 'FLOAT': return 'F'
    case 'BOOLEAN': return 'B'
    default: return 'X'
  }
}
