// 数据集详情（计划 4.3）：概览 · 字段 · 样例 · 取数与试运行（导出、三种写法）· 图表 · 来源与修订。
// 版块顺序参照 tushare 接口文档页，再加试运行、导出、图表。试运行和页面给的 Python 用同一组参数，取到的数逐值相同。
import { MAX_ROWS, MAX_BYTES, toCSV, text, normalizeDate, isBusiness } from '../eaqs-data.js'
import { el, icon, levelPill, rolePill, tip, num, bytes, utc, secs, day, skeleton, failure, copy, download, announce, keepFocus,
  nextFrame } from '../ui.js'
import { ruler } from '../ruler.js'
import * as snip from '../snippets.js'
import { draw, numericColumns, toNumber, MAX_LINES, SERIES, DASHES } from '../chart.js'

const PAGE = 50
const AUTO_BYTES = 20 * 1000 * 1000  // 打开详情页时自动试运行一次的上限（预计要读的文件）

const KIND_NAMES = { panel: '面板（代码 × 日期）', series: '单条时间序列', wide: '宽表曲线', report: '报告期',
  period: '月度、季度', event: '事件、公告', snapshot: '快照、名单' }

// 三种写法的页签：编号、名称、面板上方的一句说明
const TABS = [['prompt', '提示词', '给接了 eaqs-db（MCP）的 AI；接法见「MCP 配置指南」'],
  ['python', 'Python', '取数函数在包里的 eaqs_api；结果与页面上的试运行逐值相同'],
  ['sql', 'SQL', '只读 SQL；表名写 tushare.接口名，其他来源写 来源.名称']]

function lastOf(files) {
  return files.filter(f => f.rows && f.last).map(f => f.last).sort().at(-1) ?? null
}
function firstOf(files) {
  return files.filter(f => f.rows && f.first).map(f => f.first).sort()[0] ?? null
}

function shift(kind, v, { years = 0, days = 0, periods = 0 }) {
  if (!v) return v
  if (kind === 'month') {
    const y = +v.slice(0, 4), m = +v.slice(4, 6) - 1 - periods
    const d = new Date(Date.UTC(y, m, 1))
    return `${d.getUTCFullYear()}${String(d.getUTCMonth() + 1).padStart(2, '0')}`
  }
  if (kind === 'quarter') {
    const y = +v.slice(0, 4), q = +v.slice(5) - 1 - periods
    const yy = y + Math.floor(q / 4), qq = ((q % 4) + 4) % 4
    return `${yy}Q${qq + 1}`
  }
  const d = new Date(Date.UTC(+v.slice(0, 4) - years, +v.slice(4, 6) - 1, +v.slice(6) - days))
  return `${d.getUTCFullYear()}${String(d.getUTCMonth() + 1).padStart(2, '0')}${String(d.getUTCDate()).padStart(2, '0')}`
}

const later = (a, b) => (!a ? b : !b ? a : a > b ? a : b)

/** 打开详情页时的默认取法（我定，设计简报）：面板、报告期取一只代码；序列、宽表近 1 年；事件近 30 天；月度季度全部。 */
export function defaults(meta, sample) {
  const { date, code, date_kind: kind, kind: shape } = meta.shape
  const first = firstOf(meta.files), last = lastOf(meta.files)
  const q = { start: '', end: '', codes: [] }
  if (date && last) {
    q.end = last
    if (kind !== 'day' || shape === 'report') q.start = first
    else if (shape === 'event') q.start = later(first, shift(kind, last, { days: 30 }))
    else q.start = later(first, shift(kind, last, { years: 1 }))
  }
  if (code && (shape === 'panel' || shape === 'report') && sample?.rows?.length) {
    const i = sample.columns.indexOf(code)
    const v = i >= 0 ? sample.rows.find(r => r[i] !== null)?.[i] : null
    if (v !== null && v !== undefined) q.codes = [String(v)]
  }
  return q
}

function section(id, title, ...children) {
  return el('section', { class: 'blk', id, 'aria-labelledby': `${id}-h` },
    el('h2', { id: `${id}-h`, tabindex: '-1' }, title), ...children)
}

function facts(pairs) {
  return el('dl', { class: 'kv' }, pairs.filter(Boolean).map(([k, ...v]) =>
    el('div', {}, el('dt', {}, k), el('dd', {}, ...v))))
}

function overview(meta, index) {
  const e = meta.entry, c = meta.catalog, u = meta.update, ch = meta.check
  const first = firstOf(meta.files), last = lastOf(meta.files)
  const isFile = c.mode === 'file'
  // 这张表在最近一次更新里：取了（新增、修改、撤回各多少）/ 没到重取的日子（写原因）/ 失败
  const updateLine = !u ? '—'
    : isFile ? [utc(u.run_utc), ' · 文件入库']
      : u.state === 'done' ? [utc(u.run_utc), ` · ${u.mode ?? ''} · 成功 · 新增 ${num(u.added ?? 0)} 行 · 修改 ${num(u.changed_cells ?? 0)} 格 · 撤回 ${num(u.withdrawn ?? 0)} 行`]
        : u.state === 'skipped' ? [utc(u.run_utc), ` · ${u.mode ?? ''} · 本轮没取`, u.reason ? `（${u.reason.replace(/\d{8}/g, d => day(d))}）` : '']
          : [utc(u.run_utc), ` · ${u.mode ?? ''} · `, u.run_ok === false || u.quality === 'FAIL' ? '失败' : (u.state ?? '—'), u.reason ? ` · ${u.reason}` : '']
  const release = c.release && c.release !== '未注明' ? ` · 来源 ${c.release} 出数` : ''
  const tier = u?.tier && u.tier !== '未执行' ? ` · ${u.tier}` : ''
  const issues = (ch.issues ?? []).filter(i => i.level !== 'OK' || i.reason)
  const checkLine = [levelPill(ch.level, e.freq), ' ', utc(ch.checked_utc)]
  return el('div', { class: 'ov' },
    el('div', { class: 'ov-cov' },
      el('div', { class: 'ov-cov-h' },
        el('span', {}, '覆盖'),
        ...tip('轨道左端是来源能回溯到的那天（登记的起点），右端是数据截止日；亮的一段是库里现有的数据。一周试跑只下载了最近一周，全量下载后补齐。', '覆盖怎么看')),
      e.kind === 'snapshot'
        ? el('p', { class: 'muted' }, '整表快照（每次更新整表替换，没有历史区间）')
        : [ruler({ start: e.start, first, last, end: index.summary.data_end }, 'big'),
          el('div', { class: 'md-ln' },
            el('span', {}, '库里现有 ', el('b', { class: 'num' }, first ? `${day(first)} 至 ${day(last)}` : '没有数据')),
            el('span', {}, '来源可回溯到 ', el('b', { class: 'num' }, e.start ? day(e.start) : '未登记')))]),
    facts([
      ['说明', c.description || '—'],
      ['频率', `${e.freq ?? '—'}`, isFile ? ' · 文件入库，不自动更新' : release, isFile ? '' : tier],
      ['最近一次更新', ...[updateLine].flat()],
      ['最近一次校验', ...checkLine, ch.reason ? el('span', { class: 'why' }, ch.reason) : null,
        issues.length ? el('details', { class: 'disc' }, el('summary', {}, `${issues.length} 条明细`),
          el('ul', {}, issues.map(i => el('li', {}, levelPill(i.level), ` ${i.rule}`, i.period ? ` · ${day(i.period)}` : '',
            i.reason ? ` · ${i.reason}` : '')))) : null],
      ['规模', `${num(e.rows)} 行 · ${num(e.files)} 个文件 · ${bytes(e.bytes)} · ${num(e.fields)} 个字段`],
      ['主键', el('code', {}, (meta.shape.key ?? []).join(' + ') || '—')],
      ['形态', KIND_NAMES[e.kind] ?? e.kind, ...tip('看板按数据形态决定显示哪些控件，不看来源：面板（代码 × 日期）、单条时间序列、宽表曲线、报告期、月度季度、事件公告、快照名单。形态由数据目录里已有的登记项推出。', '形态是什么')],
      c.note ? ['口径备注', el('details', { class: 'disc' }, el('summary', {}, '展开'), el('p', {}, c.note))] : null,
    ]))
}

function fieldTable(meta) {
  const key = new Set(meta.shape.key ?? [])
  return el('div', { class: 'tw' }, el('table', { class: 'grid' },
    el('thead', {}, el('tr', {}, ['字段', '含义', '类型', '单位'].map(h => el('th', { scope: 'col' }, h)))),
    el('tbody', {}, meta.fields.map(f => el('tr', { class: isBusiness(f.field) ? '' : 'tech' },
      // 主键、日期列、技术列的标记紧跟字段名（原先单独一列在最右，宽屏上离字段名太远）
      el('td', { class: 'c-field' }, el('code', {}, f.field), el('span', { class: 'ftags' },
        key.has(f.field) ? el('span', { class: 'tag' }, '主键') : null,
        f.field === meta.shape.date ? el('span', { class: 'tag' }, '日期列') : null,
        !isBusiness(f.field) && f.field !== meta.shape.date ? el('span', { class: 'tag-q' }, '技术列') : null)),
      el('td', {}, f.meaning || '—', f.source_field && f.source_field !== f.field ? el('span', { class: 'muted' }, ` · 来源字段 ${f.source_field}`) : ''),
      el('td', {}, f.type ?? '—'),
      el('td', {}, f.unit && f.unit !== '—' ? f.unit : '—'))))))
}

function cell(v) {
  if (v === null || v === undefined) return el('td', { class: 'nil' }, '—')
  const numeric = typeof v === 'number' || typeof v === 'bigint'
  return el('td', { class: numeric ? 'num' : '' }, text(v))
}

/** 同分类里有数据的表：从最细的一级往上找，找到有数据的那一级。 */
function groupWithData(index, group) {
  for (let n = (group ?? []).length; n > 0; n--) {
    const g = group.slice(0, n).join('/')
    const k = index.tables.filter(t => t.rows > 0 && (t.group ?? []).slice(0, n).join('/') === g).length
    if (k) return { g, name: group[n - 1], k }
  }
  return null
}

function sampleBlock(sample, meta, index) {
  if (!sample) {
    const e = meta.entry
    const near = groupWithData(index, e.group)
    return el('div', { class: 'empty' }, el('p', {}, e.availability === '有数据' ? '没有样例。' : '库里还没有这张表的数据。'),
      el('p', { class: 'muted' }, e.availability && e.availability !== '有数据' ? `目录登记：${e.availability}。全量下载后补齐。` : '这一周来源没有返回数据。'),
      near ? el('a', { class: 'btn sm', href: `#/?g=${encodeURIComponent(near.g)}&data=1` }, `看「${near.name}」里有数据的 ${num(near.k)} 张表`) : null)
  }
  return [
    el('p', { class: 'muted small' }, `${sample.order} · 共 ${sample.rows.length} 行 · 出自 ${sample.files.join('、')}`),
    el('div', { class: 'tw' }, el('table', { class: 'grid data' },
      el('thead', {}, el('tr', {}, sample.columns.map(c => el('th', { scope: 'col', class: isBusiness(c) ? '' : 'tech' }, c)))),
      el('tbody', {}, sample.rows.map(r => el('tr', {}, r.map(cell))))))]
}

function sourceBlock(meta) {
  const c = meta.catalog, r = meta.revisions, f = meta.failover
  const alt = meta.entry.source_id !== 'tushare'
  let files = []
  try { files = c.original_files ? JSON.parse(c.original_files) : [] } catch { files = [] }
  return facts([
    ['来源', rolePill(meta.entry), ' ', c.origin || c.source || '—',
      meta.doc ? el('a', { href: meta.doc, target: '_blank', rel: 'noopener noreferrer', class: 'ext' }, 'tushare 文档', icon('link')) : null],
    ['存放位置', el('code', {}, `raw/${c.primary ?? ''}/`)],
    alt && c.why_not_tushare ? ['为什么不是 tushare', c.why_not_tushare] : null,
    alt && c.source_evidence ? ['实测', c.source_evidence] : null,
    alt && c.decided_by ? ['谁定的', c.decided_by] : null,
    alt && c.review_on ? ['下次复核', day(c.review_on.replace(/-/g, ''))] : null,
    files.length ? ['原始文件留档', el('ul', { class: 'plain' }, files.map(x => el('li', {}, `${x.name} · ${bytes(x.bytes)} · `,
      el('code', { class: 'hash', title: x.sha256 }, `SHA-256 ${String(x.sha256).slice(0, 12)}…`))))] : null,
    ['备用源', c.backup && c.backup !== '无' ? c.backup : '无', c.backup && c.backup !== '无'
      ? el('span', { class: 'muted' }, ' · 平时不用，tushare 出故障且有人批准时才临时顶上') : ''],
    ['换源', f ? (f.notice ?? '换源中') : '没有换源',
      f?.approved_by ? el('span', { class: 'muted' }, ` · 批准人 ${f.approved_by} · 原因 ${f.reason ?? '—'} · 开始于 ${utc(f.opened_utc)}`) : ''],
    ['来源修订', r ? `${num(r.total)} 条 · ${Object.entries(r.kinds).map(([k, v]) => `${k || '其他'} ${num(v)}`).join(' · ')} · 最近 ${utc(r.last_utc)}` : '没有记录',
      meta.revised_cells_30d ? ` · 近 30 天修改 ${num(meta.revised_cells_30d)} 格` : ''],
    ['依据', c.evidence || '—'],
  ])
}

/**
 * 取数与试运行、导出、三种写法、图表（一个对象管一张表的状态）。
 * 取数、收结果、三种写法、导出几步不碰页面，测试（tests/site/snippets.mjs）直接用它们核对页面给的写法。
 */
export class Trial {
  constructor(db, meta, sample, index) {
    Object.assign(this, { db, meta, sample, index })
    this.shape = meta.shape
    this.first = firstOf(meta.files)
    this.last = lastOf(meta.files)
    this.q = defaults(meta, sample)
    this.business = meta.fields.map(f => f.field).filter(c => isBusiness(c) && c !== this.shape.date && c !== this.shape.code)
    this.chosen = new Set(this.business)
    this.result = null
    this.page = 0
    this.token = 0
    // 换源期间（站点数据里这张表的 failover 有值）：接缝日起的行在备用库，页面不读备用库（服务也不给），
    // 只读 tushare 的话会与取数函数、MCP 的结果对不上，所以页面上不试运行、不导出、不出图，只给三种写法
    this.switch = meta.failover?.from ? meta.failover : null
    this.tab = 'prompt'
    this.chartState = { field: null, fields: null, code: null, kline: false }
  }

  dateInput(id, label, value) {
    const kind = this.shape.date_kind
    const hint = kind === 'month' ? '2026-12' : kind === 'quarter' ? '2026Q3' : '2026-12-07'
    const input = el('input', { id, name: id.replace('t-', ''), type: 'text', inputmode: kind === 'quarter' ? 'text' : 'numeric', autocomplete: 'off',
      value: snip.showDate(kind, value), placeholder: `例如 ${hint}`, 'aria-describedby': `${id}-err`, spellcheck: 'false' })
    input.addEventListener('change', () => this.readForm(false))
    return el('label', { class: 'fld' }, el('span', { class: 'lab' }, label), input,
      el('span', { class: 'err', id: `${id}-err` }))
  }

  presets() {
    const kind = this.shape.date_kind, last = this.last, first = this.first
    if (!last) return null
    const list = kind === 'day'
      ? [['最新一天', last, last], ['近 1 月', later(first, shift(kind, last, { days: 30 })), last],
        ['近 1 年', later(first, shift(kind, last, { years: 1 })), last], ['全部', first, last]]
      : [['最新一期', last, last], ['近 12 期', later(first, shift(kind, last, { periods: 11 })), last], ['全部', first, last]]
    // 区间相同的按钮只留一个，名字取最后那个（一周库里「近 1 月」「近 1 年」与「全部」是同一段，只显示「全部」）
    const same = new Map()
    for (const p of list) same.set(`${p[1]}|${p[2]}`, p)
    // 按下：只改起止两个框，再运行（运行时读表单、改按下状态）；整张表单不重画
    return el('div', { class: 'seg presets', role: 'group', 'aria-label': '区间' }, [...same.values()].map(([label, a, b]) =>
      el('button', { type: 'button', 'aria-pressed': String(this.q.start === a && this.q.end === b), dataset: { a, b, focus: `preset-${label}` },
        onclick: () => {
          for (const [id, v] of [['t-start', a], ['t-end', b]]) {
            const input = this.form.querySelector(`#${id}`)
            if (input) input.value = snip.showDate(kind, v)
          }
          this.run()
        } }, label)))
  }

  readForm(strict) {
    const kind = this.shape.date_kind
    let ok = true
    for (const [id, key] of [['t-start', 'start'], ['t-end', 'end']]) {
      const input = this.form.querySelector(`#${id}`)
      if (!input) continue
      const err = this.form.querySelector(`#${id}-err`)
      const raw = input.value.trim()
      const v = raw ? normalizeDate(kind, raw) : ''
      if (raw && !v) {
        ok = false
        input.setAttribute('aria-invalid', 'true')
        // 提示画在框下预留的一行里，要短到不超出框宽（窄屏 8.5em）；20261207、202612 这种写法照样认
        err.textContent = kind === 'month' ? '写成 2026-12' : kind === 'quarter' ? '写成 2026Q3' : '写成 2026-12-07'
      } else {
        input.removeAttribute('aria-invalid')
        err.textContent = ''
        this.q[key] = v
      }
    }
    if (ok && this.q.start && this.q.end && this.q.start > this.q.end) {
      ok = false
      const err = this.form.querySelector('#t-end-err')
      if (err) err.textContent = '止不能早于起'
      this.form.querySelector('#t-end')?.setAttribute('aria-invalid', 'true')
    }
    const codes = this.form.querySelector('#t-codes')
    if (codes) this.q.codes = codes.value.split(/[\s,，、;；]+/).map(s => s.trim()).filter(Boolean)
    for (const b of this.form.querySelectorAll('.presets button')) {
      b.setAttribute('aria-pressed', String(b.dataset.a === this.q.start && b.dataset.b === this.q.end))
    }
    if (!strict) this.renderSnippets()
    return ok
  }

  renderForm() {
    const s = this.shape
    const parts = []
    if (s.date) {
      parts.push(el('div', { class: 'row dates' }, this.presets(),
        this.dateInput('t-start', '起', this.q.start), this.dateInput('t-end', '止', this.q.end)))
    }
    if (s.code) {
      const input = el('input', { id: 't-codes', name: 'codes', type: 'text', value: this.q.codes.join(', '), autocomplete: 'off',
        spellcheck: 'false', placeholder: '不填就是全部；多个用逗号分开', 'aria-describedby': 't-codes-hint' })
      input.addEventListener('change', () => this.readForm(false))
      parts.push(el('label', { class: 'fld wide' }, el('span', { class: 'lab' }, `代码（${s.code}）`), input,
        el('span', { class: 'hint', id: 't-codes-hint' }, this.codeHint())))
    }
    const boxes = this.business.map(f => {
      const meaning = this.meta.fields.find(x => x.field === f)?.meaning ?? ''
      return el('label', { class: 'fchk', title: meaning }, el('input', { type: 'checkbox', value: f, checked: this.chosen.has(f),
        onchange: e => { e.target.checked ? this.chosen.add(f) : this.chosen.delete(f); this.renderSnippets() } }),
      el('code', {}, f), meaning ? el('span', { class: 'muted' }, meaning) : null)
    })
    const fixed = [s.date, s.code].filter(Boolean)
    parts.push(el('fieldset', { class: 'fields' },
      el('legend', {}, `字段（${this.business.length + fixed.length}）`),
      el('div', { class: 'fbar' },
        fixed.length ? el('span', { class: 'muted small' }, `总带 ${fixed.join('、')}`) : null,
        // 全选、清空只改勾选框（整张表单不重画，焦点留在按钮上）
        el('button', { type: 'button', class: 'btn ghost sm', 'data-focus': 'all', onclick: () => { this.chosen = new Set(this.business); this.fillChecks(); this.renderSnippets() } }, '全选'),
        el('button', { type: 'button', class: 'btn ghost sm', 'data-focus': 'none', onclick: () => { this.chosen = new Set(); this.fillChecks(); this.renderSnippets() } }, '清空')),
      el('div', { class: 'fgrid' }, boxes)))
    parts.push(this.switch
      ? el('div', { class: 'row actions' }, el('span', { class: 'muted small' }, '换源中，页面不运行；条件改了，下面三种写法跟着变。'))
      : el('div', { class: 'row actions' },
        el('button', { type: 'submit', class: 'btn primary' }, icon('play'), '运行'),
        el('span', { class: 'status', role: 'status', 'aria-live': 'polite' })))
    this.form.replaceChildren(...parts)
    this.renderSnippets()
  }

  /**
   * 把 this.q 写回表单上已有的起止、代码框，清掉出错标记；不重画表单。
   * 空状态的按钮原先整张表单重画，点一下要重排、重画大半屏（没有显卡的机器上 160–270 毫秒，S5 二次复测）。
   */
  fillInputs() {
    const kind = this.shape.date_kind
    for (const [id, key] of [['t-start', 'start'], ['t-end', 'end']]) {
      const input = this.form.querySelector(`#${id}`)
      if (!input) continue
      input.value = snip.showDate(kind, this.q[key])
      input.removeAttribute('aria-invalid')
      const err = this.form.querySelector(`#${id}-err`)
      if (err) err.textContent = ''
    }
    const codes = this.form.querySelector('#t-codes')
    if (codes) codes.value = this.q.codes.join(', ')
  }

  /** 把 this.chosen 写回字段勾选框；不重画表单。 */
  fillChecks() {
    for (const box of this.form.querySelectorAll('fieldset.fields input[type="checkbox"]')) box.checked = this.chosen.has(box.value)
  }

  codeHint() {
    if (!this.sample?.rows?.length) return ''
    const i = this.sample.columns.indexOf(this.shape.code)
    const seen = [...new Set(this.sample.rows.map(r => r[i]).filter(v => v !== null))].slice(0, 3)
    return seen.length ? `例如 ${seen.join('、')}` : ''
  }

  /** 传给取数的字段：勾了的业务字段；一个都没勾时只带日期列、代码列（快照表没有这两列时取全部业务字段）。 */
  picked() {
    const list = this.business.filter(f => this.chosen.has(f))
    return list.length ? list : [this.shape.date, this.shape.code].filter(Boolean)
  }

  /** 结果的列（与 Database.query 的算法相同：日期列、代码列在前，再按目录顺序）。 */
  columns() {
    const all = this.meta.fields.map(f => f.field)
    const fields = this.picked()
    if (!fields.length) return all.filter(isBusiness)
    return [...new Set([this.shape.date, this.shape.code, ...fields].filter(Boolean))].filter(c => all.includes(c))
  }

  async run() {
    if (!this.readForm(true)) {
      this.form.querySelector('[aria-invalid="true"]')?.focus()
      return
    }
    if (this.switch) {   // 换源期间不在页面上读（见构造函数）；区间按钮、条件照样改三种写法
      this.renderSnippets()
      return
    }
    const token = ++this.token
    const status = this.form.querySelector('.status')
    // 运行状态写在表单的 data-state 上（idle / running / done / error），data-runs 是运行次数；测试按它们等
    this.form.dataset.state = 'running'
    this.form.dataset.runs = String(token)
    status.textContent = '正在读…'
    this.out.setAttribute('aria-busy', 'true')
    // 旧结果变淡推迟到取数超过 200 毫秒才做。本机取数多半更快，不推迟的话每点一次「运行」整块结果区都要闪一下，
    // 这次重绘也算进点击的响应（S5 实测，无显卡的机器上 170–220 毫秒）
    const dim = setTimeout(() => { if (token === this.token) this.out.classList.add('stale') }, 200)
    await nextFrame()   // 先把「正在读…」画出来；本机取数很快，不让出这一帧的话，结果表要算进这次点击的响应
    if (token !== this.token) return
    let r
    try {
      r = await this.fetch()
    } catch (err) {
      if (token !== this.token) return
      clearTimeout(dim)
      this.out.classList.remove('stale')
      this.out.removeAttribute('aria-busy')
      status.textContent = ''
      this.form.dataset.state = 'error'
      this.out.replaceChildren(failure(`读取失败：${err.message}`, () => this.run()))
      return
    }
    if (token !== this.token) return  // 后到的旧请求不覆盖新结果
    this.accept(r)
    clearTimeout(dim)
    this.out.classList.remove('stale')
    this.out.removeAttribute('aria-busy')
    // 行数和耗时在结果上方那一行里写了，按钮旁不再重复；读屏照样念一遍
    status.textContent = ''
    this.form.dataset.state = 'done'
    announce(r.tooBig ? '要读的文件太大，没有在浏览器里读' : `共 ${num(r.total)} 行 · ${(r.ms / 1000).toFixed(1)} 秒`)
    this.renderResult()
    this.renderSnippets()
    this.renderChart()
  }

  /** 按表单上这组条件取数（不碰页面）。 */
  fetch() {
    return this.db.query(this.meta.id, { start: this.q.start || undefined, end: this.q.end || undefined,
      codes: this.q.codes, fields: this.picked() })
  }

  /** 收下一次取数的结果：结果表、导出和三种写法都按它（三种写法用这次结果的列）。 */
  accept(r) {
    this.result = r
    this.ran = JSON.stringify([this.q.start || null, this.q.end || null, this.q.codes, this.columns()])
    this.page = 0
  }

  /** 「导出 CSV」的文件名和内容。 */
  exported() {
    const r = this.result
    return { name: `${this.meta.id}_${r.start ?? 'all'}_${r.end ?? 'all'}${r.truncated ? '_前20000行' : ''}.csv`,
      body: toCSV(r.columns, r.rows) }
  }

  /** 结果为空：一句原因，加一个下一步。 */
  emptyState() {
    const kind = this.shape.date_kind
    const { start, end } = this.q
    // 按了以后这个按钮会随结果一起换掉，焦点交给「运行」。只改表单上对应的框再运行（同区间按钮），整张表单不重画
    const act = (label, change) => el('button', { type: 'button', class: 'btn sm', onclick: () => {
      change(); this.fillInputs(); this.fillChecks(); this.run(); this.form.querySelector('button[type="submit"]')?.focus()
    } }, label)
    if (!this.first) return [el('p', {}, '库里还没有这张表的数据，全量下载后补齐。')]
    if ((start && start > this.last) || (end && end < this.first)) {
      return [el('p', {}, `所选区间在库里没有数据：库里现有 ${snip.showDate(kind, this.first)} 至 ${snip.showDate(kind, this.last)}`
        + (this.meta.entry.start ? `；来源可回溯到 ${day(this.meta.entry.start)}，全量下载后补齐。` : '。')),
      act('改成库里现有的区间', () => { this.q.start = this.first; this.q.end = this.last })]
    }
    if (this.q.codes.length) {
      return [el('p', {}, `代码 ${this.q.codes.join('、')} 在所选区间没有数据。代码要写全，例如 ${this.codeHint().replace('例如 ', '') || '600519.SH'}。`),
        act('清空代码，看全部', () => { this.q.codes = [] })]
    }
    return [el('p', {}, '所选条件没有数据。'),
      act('恢复默认条件', () => { this.q = defaults(this.meta, this.sample); this.chosen = new Set(this.business) })]
  }

  renderResult() {
    const r = this.result
    const kind = this.shape.date_kind
    if (r.tooBig) {
      this.out.replaceChildren(el('div', { class: 'note warn' }, icon('warn'),
        el('span', {}, `要读的文件共 ${bytes(r.bytes)}，超过浏览器里 ${bytes(MAX_BYTES)} 的上限，没有读。请缩小区间，或用下面的 Python、MCP 写法导出。`)))
      return
    }
    const range = this.shape.date ? `${r.start ? snip.showDate(kind, r.start) : '最早'} 至 ${r.end ? snip.showDate(kind, r.end) : '最新'}` : '整表'
    const head = el('div', { class: 'rfacts' },
      el('span', {}, '共 ', el('b', { class: 'num' }, num(r.total)), ' 行'),
      el('span', {}, range),
      el('span', {}, `来源 ${this.meta.entry.source_id === 'tushare' ? 'tushare' : this.meta.entry.source}`),
      el('span', {}, `数据截至 ${day(this.last)}`),
      el('span', {}, `读了 ${r.files.length} 个文件 · ${r.mode === 'range' ? '分段读' : r.mode === 'whole' ? '整文件读' : '—'}`,
        r.fallback ? tip(r.fallback, '为什么改为整文件读') : null),
      el('span', {}, `${num(r.ms)} 毫秒`),
      r.truncated ? el('span', { class: 'tag-q' }, `只显示前 ${num(MAX_ROWS)} 行`) : null)
    if (!r.total) {
      this.out.replaceChildren(head, el('div', { class: 'empty' }, this.emptyState()))
      return
    }
    const actions = el('div', { class: 'row actions' },
      el('button', { type: 'button', class: 'btn', 'data-focus': 'export', onclick: async e => {
        // 先把「正在导出…」画出来，下一帧再拼 CSV、下载。几千行拼起来要 100 毫秒上下（S5 实测：股票列表 5,929 行，92–151 毫秒），
        // 放在点击这一帧里，点击的响应就要等它（问题清单 4-18）
        const button = e.currentTarget, label = button.querySelector('.lbl')
        if (button.getAttribute('aria-busy') === 'true') return
        button.setAttribute('aria-busy', 'true')
        label.textContent = '正在导出…'
        await nextFrame()
        try {
          const { name, body } = this.exported()
          download(name, body)
          announce(`已导出 ${name}`)
        } finally {
          button.removeAttribute('aria-busy')
          label.textContent = '导出 CSV'
        }
      } }, icon('download'), el('span', { class: 'lbl' }, '导出 CSV')),
      el('details', { class: 'menu' }, el('summary', { class: 'btn ghost', 'data-focus': 'files' }, icon('download'), `下载原文件（${r.files.length}）`),
        el('ul', { class: 'plain' }, r.files.map(p => {
          const f = this.meta.files.find(x => x.path === p)
          return el('li', {}, el('a', { href: this.db.url(p), download: p.split('/').at(-1) }, p.split('/').at(-1)),
            el('span', { class: 'muted' }, ` · ${bytes(f?.bytes)} · ${num(f?.rows)} 行`))
        }))))
    const numeric = new Set(this.derived(r).nums.map(x => x.field))
    this.pages = Math.ceil(r.rows.length / PAGE)
    const meaning = c => this.meta.fields.find(f => f.field === c)?.meaning ?? ''
    this.caption = el('caption', { class: 'sr' })
    this.tbody = el('tbody', {})
    const table = el('div', { class: 'tw' }, el('table', { class: 'grid data' },
      this.caption,
      el('thead', {}, el('tr', {}, r.columns.map(c => el('th', { scope: 'col', title: meaning(c) },
        el('span', {}, c), numeric.has(c) && this.shape.kind !== 'snapshot' && this.shape.kind !== 'event'
          ? el('button', { type: 'button', class: 'th-chart', 'aria-label': `${c} 看图`, title: '看图',
            onclick: () => this.showChart(c) }, icon('chart')) : null)))),
      this.tbody))
    this.pager = this.pages > 1 ? {
      prev: el('button', { type: 'button', class: 'btn ghost sm', 'data-focus': 'prev', onclick: () => this.turn(-1) }, '上一页'),
      label: el('span', { class: 'num' }),
      next: el('button', { type: 'button', class: 'btn ghost sm', 'data-focus': 'next', onclick: () => this.turn(1) }, '下一页'),
    } : null
    const pager = this.pager ? el('nav', { class: 'pager', 'aria-label': '翻页' }, this.pager.prev, this.pager.label, this.pager.next) : ''
    this.syncPager()
    this.fillPage()
    // 重跑时焦点留在原来的按钮上；按钮变灰时交给另一个
    keepFocus(this.out, () => this.out.replaceChildren(head, actions, table, pager), '.result .pager button:not([disabled])')
  }

  /**
   * 翻页：页码和按钮这一帧就改好，表体下一帧再换；表头、导出这些不动。
   * 原先翻一页整块结果重建，这台没有显卡的机器上要 130 到 140 毫秒才有反应（S5 实测）。
   */
  turn(delta) {
    this.page = Math.min(Math.max(this.page + delta, 0), this.pages - 1)
    this.syncPager()
    this.turning ??= nextFrame().then(() => {
      this.turning = null
      if (this.tbody?.isConnected) this.fillPage()
    })
  }

  syncPager() {
    const p = this.pager
    if (!p) return
    p.label.textContent = `${this.page + 1} / ${this.pages}`
    p.prev.disabled = this.page === 0
    p.next.disabled = this.page >= this.pages - 1
    // 翻到头，按着的按钮变灰：焦点交给另一个
    const a = document.activeElement
    if ((a === p.prev || a === p.next) && a.disabled) (a === p.prev ? p.next : p.prev).focus()
  }

  fillPage() {
    const rows = this.result.rows.slice(this.page * PAGE, (this.page + 1) * PAGE)
    this.caption.textContent = `试运行结果，第 ${this.page + 1} 页，共 ${this.pages} 页`
    this.tbody.replaceChildren(...rows.map(row => el('tr', {}, row.map(cell))))
  }

  request() {
    const r = this.result
    const fresh = r && this.ran === JSON.stringify([this.q.start || null, this.q.end || null, this.q.codes, this.columns()])
    return snip.request(this.meta, { start: this.q.start, end: this.q.end, codes: this.q.codes,
      columns: fresh && !r.tooBig ? r.columns : this.columns() }, fresh ? r : {})
  }

  /**
   * 三种写法。条件改了、试运行跑完只换三段代码的文字，页签和面板不重建（焦点不动）。
   */
  renderSnippets() {
    if (!this.snips) return
    const req = this.request()
    this.code = { prompt: snip.prompt(req), python: snip.python(req), sql: snip.sql(req) }
    if (!this.panes) this.buildSnippets()
    for (const [k] of TABS) {
      const p = this.panes[k], value = this.code[k]
      p.bar.hidden = p.pre.hidden = value === null
      p.none.hidden = value !== null
      if (value !== null && p.code.textContent !== value) p.code.textContent = value
    }
  }

  /**
   * 页签和三个面板。三个面板叠在同一格里，只显示选中的那个，格子高度取三者最高：换页签时下面的图表、来源各版块不上下挪。
   * 原先换一次页签整块重建、面板高度跟着变，下面整页的内容都要重画，这台没有显卡的机器上要 100 多毫秒（S5 实测）。
   */
  buildSnippets() {
    const tabs = el('div', { class: 'tabs', role: 'tablist', 'aria-label': '调用方式' }, TABS.map(([k, label], i) =>
      el('button', { type: 'button', role: 'tab', id: `tab-${k}`, 'aria-controls': `tab-panel-${k}`, onclick: () => this.showTab(k, true),
        onkeydown: e => {
          const j = e.key === 'ArrowRight' ? (i + 1) % TABS.length : e.key === 'ArrowLeft' ? (i + TABS.length - 1) % TABS.length
            : e.key === 'Home' ? 0 : e.key === 'End' ? TABS.length - 1 : -1
          if (j >= 0) { e.preventDefault(); this.showTab(TABS[j][0], true) }
        } }, label)))
    this.panes = {}
    const stack = el('div', { class: 'panes' }, TABS.map(([k, label, note]) => {
      const code = el('code', {})
      const bar = el('div', { class: 'code-bar' }, el('span', { class: 'muted small' }, note),
        el('button', { type: 'button', class: 'btn sm', 'data-focus': `copy-${k}`, onclick: e => copy(this.code[k], e.currentTarget) },
          icon('copy'), el('span', { class: 'lbl' }, '复制')))
      const pre = el('pre', { tabindex: '0', 'data-focus': `pre-${k}`, class: k === 'prompt' ? 'wrap' : false, 'aria-label': `${label}写法` }, code)
      const none = el('p', { class: 'muted', hidden: true }, '这张表的日期列是分区辅助列（_p_ 开头），SQL 里没有这一列，请用 Python 或提示词。')
      const pane = el('div', { id: `tab-panel-${k}`, role: 'tabpanel', 'aria-labelledby': `tab-${k}`, class: 'code' }, bar, pre, none)
      this.panes[k] = { pane, bar, pre, code, none }
      return pane
    }))
    this.snips.replaceChildren(tabs, stack)
    this.showTab(this.tab, false)
  }

  /** 换页签：改选中状态，显示对应的面板（不重建）。 */
  showTab(k, focus) {
    this.tab = k
    for (const [t] of TABS) {
      const on = t === k
      const tab = this.snips.querySelector(`#tab-${t}`)
      tab.setAttribute('aria-selected', String(on))
      tab.tabIndex = on ? 0 : -1
      this.panes[t].pane.classList.toggle('off', !on)
    }
    if (focus) this.snips.querySelector(`#tab-${k}`)?.focus()
  }

  showChart(field) {
    const st = this.chartState
    st.field = field
    if (this.shape.kind === 'wide') st.fields = [field, ...(st.fields ?? []).filter(f => f !== field)].slice(0, MAX_LINES)
    st.kline = false
    this.syncControls()
    this.replot()
    document.getElementById('s-chart')?.scrollIntoView({ block: 'start' })
    document.getElementById('s-chart-h')?.focus({ preventScroll: true })
  }

  /** 重画图表区（新结果）：控件重建；重建前焦点在哪个控件，重建后放回同一个。 */
  renderChart() {
    return keepFocus(this.chartBox, () => this.drawChart())
  }

  /**
   * 图表控件改了（换代码、换字段、勾线、折线 / K 线）：控件原地改，不重建（焦点不动），下一帧再取点、画图；
   * 一帧里改了几次只画最后一次。原先每点一次重建全部控件（面板表的结果有 500 个代码选项）再取点，
   * 点击要 60 到 70 毫秒才处理完，加上重画，切一次 K 线 200 毫秒上下（S5 实测）。
   */
  replot() {
    this.replotting ??= nextFrame().then(() => {
      this.replotting = null
      return keepFocus(this.chartBox, () => this.drawChart({ keep: true }))
    })
    return this.replotting
  }

  /** 每个结果只算一次：能画图的数值字段、代码列表（面板表的结果最多 2 万行）。 */
  derived(r) {
    if (this.derivedFor !== r) {
      const ci = this.shape.code ? r.columns.indexOf(this.shape.code) : -1
      this.derivedData = { nums: numericColumns(this.meta, r),
        codes: ci >= 0 ? [...new Set(r.rows.map(x => x[ci]).filter(v => v !== null))].sort() : [] }
      this.derivedFor = r
    }
    return this.derivedData
  }

  /** 按当前状态建图表控件。控件改了只改状态，再调 syncControls（控件跟着状态走）和 replot。 */
  chartControls(d, valid, ohlc, textTag, byCode) {
    const s = this.shape, st = this.chartState
    const box = el('div', { class: 'row chart-ctl' })
    // 代码：面板、报告期先选代码
    if (byCode) {
      box.append(el('label', { class: 'fld' }, el('span', { class: 'lab' }, `代码（${d.codes.length}）`),
        el('select', { 'data-focus': 'code', onchange: e => { st.code = e.target.value; this.replot() } },
          d.codes.slice(0, 500).map(c => el('option', { value: c, selected: c === st.code }, c)))))
    }
    if (s.kind === 'event') {
      box.append(el('span', { class: 'muted small' }, `按${this.meta.fields.find(f => f.field === s.date)?.meaning || s.date}计数`))
    } else if (s.kind === 'wide') {
      box.append(el('fieldset', { class: 'lines' }, el('legend', {}, `线（最多 ${MAX_LINES} 条）`),
        valid.map(f => el('label', { class: 'fchk' },
          el('input', { type: 'checkbox', value: f, 'data-focus': `line-${f}`,
            onchange: e => { st.fields = e.target.checked ? [...st.fields, f] : st.fields.filter(x => x !== f); this.syncControls(); this.replot() } }),
          el('span', { class: 'swatch', hidden: true }),
          el('code', {}, f)))))
    } else {
      box.append(el('label', { class: 'fld' }, el('span', { class: 'lab' }, '字段'),
        el('select', { 'data-focus': 'field', onchange: e => { st.field = e.target.value; st.kline = false; this.syncControls(); this.replot() } },
          valid.map(f => el('option', { value: f, selected: f === st.field }, `${f} ${this.meta.fields.find(x => x.field === f)?.meaning ?? ''}`)))))
      if (ohlc) {
        box.append(el('div', { class: 'seg', role: 'group', 'aria-label': '图形' },
          el('button', { type: 'button', 'data-focus': 'line', onclick: () => { st.kline = false; this.syncControls(); this.replot() } }, '折线'),
          el('button', { type: 'button', 'data-focus': 'kline', onclick: () => { st.kline = true; this.syncControls(); this.replot() } }, 'K 线')))
      }
      if (textTag) box.append(el('span', { class: 'tag-q' }, '文字转数'))
    }
    box.append(el('button', { type: 'button', class: 'btn ghost sm', 'data-focus': 'reset', onclick: () => this.zoomReset?.() }, '重置缩放'))
    this.ctl = box
    this.syncControls()
    return box
  }

  /** 控件跟着状态走：选中的代码和字段、折线 / K 线哪个按下、哪几条线勾上（线的颜色和线型按勾选的先后）。 */
  syncControls() {
    const c = this.ctl, st = this.chartState
    if (!c) return
    const code = c.querySelector('[data-focus="code"]')
    if (code && st.code != null && code.value !== st.code) code.value = st.code
    const field = c.querySelector('[data-focus="field"]')
    if (field && st.field && field.value !== st.field) field.value = st.field
    for (const b of c.querySelectorAll('.seg button')) b.setAttribute('aria-pressed', String((b.dataset.focus === 'kline') === !!st.kline))
    const lines = st.fields ?? []
    for (const input of c.querySelectorAll('.lines input')) {
      const i = lines.indexOf(input.value)
      input.checked = i >= 0
      input.disabled = i < 0 && lines.length >= MAX_LINES
      const sw = input.nextElementSibling
      sw.hidden = i < 0
      if (i >= 0) {
        sw.style.setProperty('--c', SERIES[i])
        sw.dataset.dash = String(DASHES[i])
      }
    }
  }

  /** 画图表区。keep：控件已经在页面上、还是同一个结果时原地改控件，只换控件下面的图或读数。 */
  async drawChart({ keep = false } = {}) {
    const box = this.chartBox
    if (!box) return
    const s = this.shape, r = this.result
    const empty = message => {
      this.ctl = null
      box.replaceChildren(el('div', { class: 'empty' }, el('p', {}, message)))
    }
    if (s.kind === 'snapshot') return empty('快照表没有时间维度，不出图。')
    if (this.switch) return empty('换源中，页面不读这张表的数据，不出图。')
    if (!r || r.tooBig || !r.total) {
      return empty(!this.first ? '库里还没有这张表的数据，没有图。'
        : !r ? '先在上面运行试运行，图跟着结果画。' : r.tooBig ? '要读的文件太大，没有结果可画。' : '结果是空的，没有可画的点。')
    }
    const d = this.derived(r)
    const di = r.columns.indexOf(s.date)
    const ci = s.code ? r.columns.indexOf(s.code) : -1
    const byCode = ci >= 0 && s.kind !== 'event'
    const st = this.chartState
    if (byCode && !d.codes.includes(st.code)) st.code = d.codes[0]
    if (s.kind !== 'event' && !d.nums.length) return empty('结果里没有能画图的数值字段（可以在上面多勾几个字段再运行）。')
    const valid = d.nums.map(x => x.field)
    const ohlc = s.kind !== 'event' && s.kind !== 'wide' && (s.chart?.ohlc ?? []).every(c => r.columns.includes(c)) && s.chart?.ohlc
    if (s.kind === 'wide') {
      st.fields = (st.fields ?? valid.slice(0, MAX_LINES)).filter(f => valid.includes(f)).slice(0, MAX_LINES)
      if (!st.fields.length) st.fields = valid.slice(0, 1)
    } else if (s.kind !== 'event' && !valid.includes(st.field)) {
      st.field = valid.includes(s.chart?.field) ? s.chart.field : valid[0]
    }
    let rows = byCode ? r.rows.filter(x => x[ci] === st.code) : r.rows
    rows = [...rows].sort((a, b) => (a[di] < b[di] ? -1 : a[di] > b[di] ? 1 : 0))
    const kind = s.date_kind
    let spec
    if (s.kind === 'event') {
      const count = new Map()
      for (const x of rows) count.set(x[di], (count.get(x[di]) ?? 0) + 1)
      spec = { kind: 'count', labels: [...count.keys()].map(v => snip.showDate(kind, v)), series: [{ name: '条数', data: [...count.values()] }] }
    } else {
      const labels = rows.map(x => snip.showDate(kind, x[di]))
      if (s.kind === 'wide') {
        spec = { kind: 'lines', labels, series: st.fields.map(f => ({ name: f, data: rows.map(x => toNumber(x[r.columns.indexOf(f)])) })) }
      } else if (st.kline && ohlc) {
        const at = ohlc.map(c => r.columns.indexOf(c))  // open high low close → ECharts 要 [open, close, low, high]
        spec = { kind: 'kline', labels, series: [{ name: 'K 线' }],
          ohlc: rows.map(x => [toNumber(x[at[0]]), toNumber(x[at[3]]), toNumber(x[at[2]]), toNumber(x[at[1]])]) }
      } else {
        const i = r.columns.indexOf(st.field)
        spec = { kind: 'line', labels, series: [{ name: st.field, data: rows.map(x => toNumber(x[i])) }] }
      }
    }
    const textTag = spec.kind === 'line' && !!d.nums.find(x => x.field === st.field)?.text
    const points = spec.labels.length
    const values = (spec.series[0]?.data ?? []).filter(v => v !== null && v !== undefined)
    const title = spec.kind === 'count' ? '按日计数' : spec.kind === 'kline' ? `${st.code ?? ''} K 线` : spec.kind === 'lines'
      ? `${spec.series.length} 条线` : `${st.field}${st.code ? ` · ${st.code}` : ''}`
    const summary = `${title}：${spec.labels[0] ?? ''} 至 ${spec.labels.at(-1) ?? ''} · ${num(points)} 个点`
      + (spec.kind === 'line' && values.length ? ` · 最新 ${num(values.at(-1))}` : '')
    // 控件：同一个结果、同一套控件时原地改；否则重建
    const same = keep && this.ctl && this.ctl.parentNode === box && this.ctlFor === r && this.ctlTag === textTag
    let controls = this.ctl
    if (same) this.syncControls()
    else {
      controls = this.chartControls(d, valid, ohlc, textTag, byCode)
      this.ctlFor = r
      this.ctlTag = textTag
    }
    // 控件下面换成 nodes；控件留着时不动它（焦点不丢）
    const below = nodes => {
      if (!same) return box.replaceChildren(controls, ...nodes)
      while (controls.nextSibling) controls.nextSibling.remove()
      box.append(...nodes)
    }
    if (points < 4 && spec.kind !== 'kline') {
      below([el('p', { class: 'muted small' }, `只有 ${points} 个点，不画线，直接列出读数：`),
        el('ul', { class: 'readings' }, spec.labels.map((label, i) => el('li', {}, el('span', {}, label),
          el('b', { class: 'num' }, spec.series.map(x => num(x.data[i])).join(' · ')))))])
      return
    }
    // 图的容器沿用上一次的（ECharts 实例跟着它，换字段、换代码、切 K 线只换数据，不重建，旧图留到新图画好）
    let canvas = box.querySelector(':scope > .chart')
    let cap = box.querySelector(':scope > .cap')
    if (!same || !canvas || !cap) {
      canvas ??= el('div', { class: 'chart', role: 'img' })
      cap = el('p', { class: 'muted small cap' })
      below([canvas, cap])
    }
    cap.textContent = summary
    canvas.setAttribute('aria-label', summary)
    try {
      const { reset } = await draw(canvas, spec)
      this.zoomReset = reset
    } catch (err) {
      below([failure(err.message, () => this.renderChart())])
    }
  }

  mount() {
    this.form = el('form', { class: 'trial', 'aria-label': '试运行条件', novalidate: true, dataset: { state: 'idle', runs: '0' } })
    this.form.addEventListener('submit', e => { e.preventDefault(); this.run() })
    this.out = el('div', { class: 'result', role: 'region', 'aria-label': '试运行结果' })
    this.snips = el('div', { class: 'snips' })
    this.chartBox = el('div', { class: 'chart-box' })
    this.renderForm()
    const sw = this.switch
    this.out.replaceChildren(sw
      ? el('div', { class: 'empty' },
        el('p', {}, `换源中：${day(sw.from)} 起的行在备用库（${sw.standby}），页面不读备用库，这张表在页面上不试运行、不导出、不出图。`),
        el('p', { class: 'muted' }, '用下面三种写法取数：它们按接缝日读，之前是 tushare 的行，之后是备用源的行，每行带来源标记 _src。'))
      : el('div', { class: 'empty' }, el('p', {}, this.first
        ? '选好条件，点「运行」。' : '库里还没有这张表的数据；下面三种写法在全量下载后可以直接用。')))
    return { form: this.form, out: this.out, snips: this.snips, chart: this.chartBox }
  }

  autoRun() {
    if (this.switch) return this.renderChart()
    const s = this.shape
    let files = this.meta.files.filter(f => f.rows)
    if (s.date) files = files.filter(f => !f.first || !f.last || ((!this.q.start || f.last >= this.q.start) && (!this.q.end || f.first <= this.q.end)))
    const total = files.reduce((n, f) => n + f.bytes, 0)
    if (files.length && total <= AUTO_BYTES) this.run()
    else this.renderChart()
  }
}

export async function renderDetail(main, db, index, id) {
  main.setAttribute('aria-busy', 'true')
  main.replaceChildren(el('div', { class: 'vh' }, skeleton(2)), skeleton(6, 'tall'))
  let meta, sample
  // 没有数据的表没有样例文件，不去要（免得浏览器记一条 404）
  const hasRows = (index.tables.find(t => t.id === id)?.rows ?? 0) > 0
  try {
    ;[meta, sample] = await Promise.all([db.table(id), hasRows ? db.sample(id) : null])
  } catch (err) {
    main.removeAttribute('aria-busy')
    const known = index.tables.some(t => t.id === id)
    main.replaceChildren(el('header', { class: 'vh' }, el('h1', { tabindex: '-1' }, id)),
      known ? failure(`这张表的详情没有读到：${err.message}`, () => renderDetail(main, db, index, id))
        : el('div', { class: 'empty' }, el('p', {}, `数据目录里没有「${id}」。`), el('a', { class: 'btn', href: '#/' }, '回到数据目录')))
    return
  }
  main.removeAttribute('aria-busy')
  const e = meta.entry
  const trial = new Trial(db, meta, sample, index)
  const parts = trial.mount()
  const nav = [['s-ov', '概览'], ['s-fields', '字段'], ['s-sample', '样例'], ['s-trial', '取数与试运行'], ['s-chart', '图表'], ['s-src', '来源与修订']]
  const banner = []
  const sw = meta.failover?.from ? meta.failover : null
  if (meta.failover) {
    banner.push(el('div', { class: 'note hot', role: 'note' }, icon('warn'), el('span', {}, meta.failover.notice ?? '换源中')))
  }
  if (e.source_id !== 'tushare' && meta.catalog.why_not_tushare) {
    banner.push(el('div', { class: 'note alt', role: 'note' }, icon('info'),
      el('span', {}, el('b', {}, `${e.role} · ${e.source}`), `：${meta.catalog.why_not_tushare}`)))
  }
  if (meta.catalog.mode === 'file' && meta.catalog.release?.includes('不自动更新')) {
    banner.push(el('div', { class: 'note', role: 'note' }, icon('info'), el('span', {}, '没有自动更新：数据到原文件的最后一天为止')))
  }
  main.replaceChildren(
    el('header', { class: 'vh' },
      el('nav', { class: 'crumbs', 'aria-label': '位置' }, el('a', { href: '#/' }, '数据目录'),
        (e.group ?? []).map((g, i) => [' / ', el('a', { href: `#/?g=${encodeURIComponent(e.group.slice(0, i + 1).join('/'))}` }, g)])),
      el('h1', { tabindex: '-1' }, e.name ?? e.id),
      el('div', { class: 'facts' },
        el('code', { class: 'tid big' }, e.id), rolePill(e), levelPill(e.check, e.freq),
        e.freq ? el('span', {}, '频率 ', el('b', {}, e.freq)) : null,
        // 换源期间库里 tushare 文件的截止日不是对外读到的截止日（接缝日起读备用源），不写日期
        sw ? el('span', { class: 'pill warn' }, icon('warn'), '换源中')
          : e.kind !== 'snapshot' ? el('span', {}, `数据截至 `, el('b', { class: 'num' }, day(lastOf(meta.files)))) : null)),
    ...banner,
    el('nav', { class: 'secnav', 'aria-label': '本页' }, nav.map(([id, label]) => el('a', { href: `#${id}`,
      onclick: ev => { ev.preventDefault(); document.getElementById(id)?.scrollIntoView({ block: 'start' }); document.getElementById(`${id}-h`)?.focus({ preventScroll: true }) } }, label))),
    section('s-ov', '概览', overview(meta, index)),
    section('s-fields', `字段（${meta.fields.length}）`, fieldTable(meta)),
    section('s-sample', '样例', sw
      ? el('div', { class: 'empty' }, el('p', {}, '换源中，页面不列这张表的数据；取数用「取数与试运行」里的写法。'))
      : sampleBlock(sample, meta, index)),
    section('s-trial', '取数与试运行', parts.form, parts.out,
      el('h3', {}, '调用方式'), parts.snips),
    section('s-chart', '图表', parts.chart),
    section('s-src', '来源与修订', sourceBlock(meta)))
  trial.autoRun()
}
