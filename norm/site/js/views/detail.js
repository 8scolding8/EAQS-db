// 一张表的页：一行是什么、最新一天长什么样、现在能不能用；接着是取数台（条件、图、结果、两种写法），再往下是每一列和来源。
// 试运行和页面给的 Python 用同一组参数，取到的数逐值相同。
import { MAX_ROWS, MAX_BYTES, toCSV, text, normalizeDate, isBusiness, asNumbers, weigh, forCodes, AUTO } from '../eaqs-data.js'
import { el, icon, levelPill, layerTag, tip, num, bytes, clock, day, skeleton, failure, copy, download, announce, keepFocus, nextFrame, pace } from '../ui.js'
import { gist, steady } from '../market.js'
import { scale, written, zeroed } from '../figures.js'
import { model, verdict, reasons, zeroNote, stateOf, unitText, loose, sourceOf, STATES, STATE_HINTS, FREQ, stageText, LAYERS, HOWS } from '../model.js'
import * as snip from '../snippets.js'
import { draw, fetchECharts, numericColumns, toNumber, MAX_LINES, SERIES, DASHES } from '../chart.js'
import { createSheet, cell as inWords } from '../sheet.js'
import { timeText, movedText, checkText } from '../track.js'
import { tableHref, themeHref, isStock } from '../state.js'
import { isEmpty } from '../roles.js'
import { reader } from '../rows.js'

const PAGE = 20   // 默认取的是最近一天的全部，和上面那张表是同一天：这里少列几行，翻页看，下载的是全部
const AUTO_BYTES = AUTO  // 打开详情页时自动试运行一次的上限（预计要读的文件）

// 两种写法的页签：编号、名称、面板上方的一句说明
const TABS = [['python', 'Python', '取数函数在看板文件夹的 eaqs_norm.py；结果与页面上的试运行逐值相同'],
  ['sql', 'SQL', '只读；表名就是这张表的英文名，规范层、应用层、贴源层的表都能查']]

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

/**
 * 打开详情页时的默认取法：一行一个代码的表（面板、报告期）取最近一天、最近一期的全部代码（用户 2026-12-23 定，不先挑一只）；
 * 序列、宽表近 1 年；事件近 30 天；月度季度全部。code：人自己点了、搜了某一只时才有，取它近 1 年（报告期是全部各期）。
 */
export function defaults(meta, code = null) {
  const { date, date_kind: kind, kind: shape } = meta.shape
  const first = firstOf(meta.files), last = lastOf(meta.files)
  const q = { start: '', end: '', codes: [] }
  if (date && last) {
    q.end = last
    if (!code && (shape === 'panel' || shape === 'report')) q.start = last
    else if (kind !== 'day' || shape === 'report') q.start = first
    else if (shape === 'event') q.start = later(first, shift(kind, last, { days: 30 }))
    else q.start = later(first, shift(kind, last, { years: 1 }))
  }
  if (code && meta.shape.code) q.codes = [String(code)]
  return q
}

function section(id, title, ...children) {
  return el('section', { class: 'blk', id, 'aria-labelledby': `${id}-h` },
    el('h2', { id: `${id}-h`, tabindex: '-1' }, title), ...children)
}

function facts(pairs) {
  return el('dl', { class: 'facts' }, pairs.filter(Boolean).map(([k, ...v]) =>
    el('div', {}, el('dt', {}, k), el('dd', {}, ...v))))
}

/** 最近更新、最近检查：和「数据质量」页同一份记录（eaqs_db/track.py），不拿取数做完的时间当检查时间。 */
function traced(meta, index) {
  const e = meta.entry, u = meta.update, sub = (...x) => el('span', { class: 'sub-1' }, ...x), checked = e.rows ? index.summary.last_check?.utc : null
  const failed = u && meta.catalog.mode !== 'file' && !['done', 'skipped'].includes(u.state) ? sub(`最近一轮没有取成${u.reason ? `：${u.reason}` : ''}`) : null
  const made = e.layer !== '贴源层'
  return [...(made ? [['来源抓取', e.fetched ? timeText(e.fetched) : e.layer === '应用层' ? '从规范表算，不抓来源' : '试算的，没有记'],
    ['转进这张表', e.loaded ? `${timeText(e.loaded)}${e.moved ? `，${movedText(e).join('，')}` : ''}` : '—', e.skip ? sub(e.skip) : null, e.gone ? sub(`来源撤掉的 ${num(e.gone)} 行还留着、做了标记，看数和取数都不算它们`) : null]]
    : [['最近更新', e.asked ? `${timeText(e.asked)}，${movedText(e).join('，')}` : '还没有去取过', e.asked && e.changed && e.changed < e.asked ? sub(`上一次有变化是 ${timeText(e.changed)}`) : null, e.skip ? sub(e.skip) : null, failed]]),
    ['最近检查', checked ? `${timeText(checked)}，${checkText(e)}` : checkText(e), sub('时刻都是北京时间。', el('a', { href: `#/quality?q=${encodeURIComponent(e.id)}&l=all&o=${encodeURIComponent(e.id)}${e.rows ? '' : '&none=1'}` }, '每一次更新和检查'))]]
}

/** 目录里登记的那一条：补没补过历史只写在目录里。 */
const listed = (index, e) => index.tables.find(t => t.id === e.id) ?? e

/** 「关于这张表」：多久更新、库里有哪几天、最近一次更新和检查、从哪来。 */
function about(meta, index) {
  const e = meta.entry, c = meta.catalog, m = model(index), full = e.layer === '贴源层' || e.stage === '正式', isFile = c.mode === 'file', key = (meta.shape.key ?? []).map(k => label(meta.fields.find(f => f.field === k)) || k)
  const at = !isFile && c.release && c.release !== '未注明' ? `，${c.release}` : ''
  return facts([
    ['哪一层', e.layer, el('span', { class: 'sub-1' }, `${LAYERS[e.layer] ?? ''}`)],
    ['做到哪一步', e.stage, el('span', { class: 'sub-1' }, stageText(listed(index, e)))],
    ['多久更新', isFile ? '文件入库，不自动更新' : `${full || e.freq === '停更' ? '' : '来源是'}${FREQ[e.freq] ?? e.freq ?? '—'}${at}`],
    ['库里有', e.rows ? `${e.first ? `${day(e.first)} 到 ${day(e.last)}，` : '现有名单，没有历史，'}${num(e.rows)} 条` : '还没有数据',
      full && m.byId.get(e.id)?.thin ? el('span', { class: 'sub-1' }, `${new Date(m.main).toISOString().slice(0, 10)} 以前只有零散几行，不是完整历史`) : null],
    e.start ? ['来源最早到', day(e.start), e.first && e.start < e.first ? el('span', { class: 'sub-1' }, '更早的还没有下载') : null] : null,
    ...traced(meta, index),
    ['一行由什么定', key.join(' + ') || '—']])
}

/** 一列的大白话名字；没有就用登记的含义，再没有用字段名。 */
const label = f => f?.name || f?.meaning || f?.field || ''

/**
 * 字段表：名字（下面小字是字段名）、说明、一格真实样例、单位、类型。单位紧跟样例值，抄数时不用来回对。
 * 规范层的说明写每一列怎么来的（直接取、换算、计算）和来自哪几张来源表；标「暂无」的列另放一段，先收着。
 */
function fieldTable(meta, sample, focus) {
  const none = meta.fields.filter(isEmpty), live = meta.fields.filter(f => !isEmpty(f)), n = new Map()
  for (const f of live) if (f.how && f.how !== '公共') n.set(f.how, (n.get(f.how) ?? 0) + 1)
  return [
    n.size ? el('p', { class: 'muted hows' }, [...n].map(([k, v]) => el('span', { title: HOWS[k] ?? '' }, el('b', {}, k), ` ${num(v)} 列`)), none.length ? el('span', {}, el('b', {}, '暂无'), ` ${num(none.length)} 列`) : null) : null,
    fieldRows(meta, live, sample, focus),
    none.length ? el('details', { class: 'disc nones', open: none.some(f => f.field === focus) || null }, el('summary', {}, `还有 ${num(none.length)} 列标了「暂无」：万得有这几列，tushare 没有这个数，位置先留着`), fieldRows(meta, none, null, focus)) : null]
}
function fieldRows(meta, fields, sample, focus) {
  // 换源期间不列 tushare 的样例（页面不读这张表的数据，前后要一致）
  const key = new Set(meta.shape.key ?? []), row = meta.failover ? null : sample?.rows?.[0]
  const at = c => (row ? row[sample.columns.indexOf(c)] : undefined)
  return el('div', { class: 'tw' }, el('table', { class: 'grid fields-t' },
    el('thead', {}, el('tr', {}, el('th', { scope: 'col' }, '名字'), el('th', { scope: 'col' }, '说明'), el('th', { scope: 'col', class: 'num' }, '样例'), el('th', { scope: 'col' }, '单位'), el('th', { scope: 'col' }, '类型'))),
    el('tbody', {}, fields.map(f => {
      const v = at(f.field), numeric = typeof v === 'number' || typeof v === 'bigint'
      return el('tr', { class: isBusiness(f.field) ? (f.field === focus ? 'hit' : null) : 'tech', 'data-f': f.field },
        el('td', { class: 'c-field' }, el('b', {}, label(f)), el('code', {}, f.field), el('span', { class: 'ftags' },
          key.has(f.field) ? el('span', { class: 'tag' }, '主键') : null,
          f.field === meta.shape.date ? el('span', { class: 'tag' }, '日期列') : null,
          !isBusiness(f.field) && f.field !== meta.shape.date ? el('span', { class: 'tag-q' }, '技术列') : null,
          f.all_null === '是' && !isEmpty(f) ? el('span', { class: 'tag-q' }, f.how ? '现在没有数' : '整列为空') : null)),
        el('td', { class: 'c-note' }, f.how ? el('b', { class: `how h-${HOW_CLASS[f.how] ?? 'x'}`, title: HOWS[f.how] ?? '' }, f.how) : null, f.note || (f.meaning && f.meaning !== label(f) ? f.meaning : ''), f.source_field && f.source_field !== f.field ? el('span', { class: 'muted' }, ` 来源里叫 ${f.source_field}`) : ''),
        el('td', { class: `num v${v === null || v === undefined ? ' nil' : numeric ? ' whole' : ''}`, title: v === null || v === undefined ? null : text(v) }, v === null || v === undefined ? '—' : numeric ? num(v) : /T.*(Z|\+00:00)$/.test(text(v)) ? clock(text(v)) : text(v)),
        el('td', { class: f.unit === '未注明' ? 'nil' : '' }, f.unit && f.unit !== '—' ? (loose(f.unit) ? '各行不同' : f.unit) : '—'),
        el('td', { class: 'nil' }, f.type ?? '—'))
    }))))
}

const HOW_CLASS = { 直接取: 'as', 换算: 'to', 计算: 'by', 固定值: 'fix', 自编: 'fix', 公共: 'fix', 暂无: 'no' }

/** 检查：能不能用、后果、怎么解决；逐条原话折起来（都在）。 */
function checkBlock(meta) {
  const ch = meta.check, e = meta.entry, v = verdict(e)
  const issues = (ch.issues ?? []).filter(i => i.level !== 'OK' || i.reason), unsure = (meta.track?.checks ?? []).filter(x => x.result === 'unsure')
  return facts([
    ['能不能用', el('span', { class: `can ${v.can}` }, v.title), v.list.map(x => el('span', { class: 'sub-1' }, x.say, x.fix ? ` ${x.fix}` : ''))],
    reasons(e).length ? ['查到了什么', reasons(e).map(x => el('span', { class: 'sub-1' }, x.text, x.note ? `。${x.note}` : ''))] : zeroNote(e) ? ['零占位', zeroNote(e)] : null,
    // 没法判的原因各不相同（历史太短、缺某个市场自己的日历），和「数据质量」页同一份说法
    unsure.length ? ['没法判的', unsure.map(u => el('span', { class: 'sub-1' }, `${u.name}：${u.say || '没有记原因'}`))] : null,
    issues.length ? ['检查记录', el('details', { class: 'disc' }, el('summary', {}, `程序写的 ${issues.length} 条原话，给维护的人看`),
      el('ul', {}, issues.map(i => el('li', {}, levelPill(i.level), ` ${i.rule}`, i.period ? ` ${day(i.period)}` : '', i.reason ? `：${i.reason}` : ''))))] : null,
  ])
}

/** 结果表照库里的原样写，和代码取回来的逐字相同；登记了单位、存成文字的数只是靠右排。 */
function cell(v, right = false) {
  if (v === null || v === undefined) return el('td', { class: 'nil' }, '—')
  const numeric = right || typeof v === 'number' || typeof v === 'bigint'
  return el('td', { class: numeric ? 'num' : '' }, text(v))
}

/** 没有数据的表为什么没有：没取到、还没下载，各一句。 */
const whyEmpty = e => `${STATES[stateOf(e)]}：${STATE_HINTS[stateOf(e)] ?? '全量下载后补齐'}。`

function sourceBlock(meta, index) {
  const e = meta.entry, link = id => { const t = index.tables.find(x => x.id === id); return el('li', {}, el('a', { href: tableHref(id) }, t?.name ?? id), ' ', el('code', {}, id)) }, chain = (ids, none) => (ids?.length ? el('ul', { class: 'plain chain-1' }, ids.map(link)) : none)
  const into = chain(e.into, el('span', { class: 'muted' }, e.layer === '贴源层' ? '没用上，只留在贴源层' : '没有'))
  const flow = [[e.layer === '应用层' ? '从哪几张规范表算' : '从哪几张来源表来', chain(e.from, '—')], [e.layer === '贴源层' ? '做成了哪几张规范表' : '拿它再算的', into]]
  const rest = e.layer === '贴源层' ? (index.left ?? []).filter(x => x.api === e.id) : []
  if (rest.length) flow.push(['没进规范层的', rest.map(x => el('span', { class: 'sub-1' }, x.part === '整张表' ? `整张表：${x.why}。${x.use ? `能用的：${x.use}。` : ''}` : `${x.part.replace('部分', '有些')}：${x.what}。${x.why}。`))])
  if (e.layer !== '贴源层') return facts([['来源', sourceOf(e)], ...flow, ['一行', e.row || '—'], ['存放位置', el('code', {}, `${e.layer === '应用层' ? 'app' : 'norm'}/${e.id}/`)],
    e.layer === '规范层' ? ['表结构', e.own ? '万得没有对应的表，我们照同样的写法自己加的' : '照万得落地数据库的表名、列名、单位'] : null])
  const c = meta.catalog, r = meta.revisions, f = meta.failover
  const alt = e.source_id !== 'tushare'
  let files = []
  try { files = c.original_files ? JSON.parse(c.original_files) : [] } catch { files = [] }
  return facts([
    ['来源', c.origin || c.source || '—',
      meta.doc ? el('a', { href: meta.doc, target: '_blank', rel: 'noopener noreferrer', class: 'ext' }, 'tushare 文档', icon('link')) : null],
    ...flow,
    ['存放位置', el('code', {}, `raw/${c.primary ?? ''}/`)],
    alt && c.why_not_tushare ? ['为什么不是 tushare', c.why_not_tushare] : null,
    alt && c.source_evidence ? ['实测', c.source_evidence] : null,
    alt && c.decided_by ? ['谁定的', c.decided_by] : null,
    alt && c.review_on ? ['下次复核', day(c.review_on.replace(/-/g, ''))] : null,
    files.length ? ['原始文件留档', el('ul', { class: 'plain' }, files.map(x => el('li', {}, `${x.name} · ${bytes(x.bytes)} · `,
      el('code', { class: 'hash', title: x.sha256 }, `SHA-256 ${String(x.sha256).slice(0, 12)}…`))))] : null,
    ['备用源', c.backup && c.backup !== '无' ? c.backup : '无', c.backup && c.backup !== '无'
      ? el('span', { class: 'muted' }, (index.summary.standby ?? []).some(b => b.backs === meta.id) ? '，已建备用库，平时不用，tushare 出故障且有人批准时才临时顶上' : '，只是候选，还没登记、没入库，现在换不了') : ''],
    ['换源', f ? (f.notice ?? '换源中') : '没有换源',
      f?.approved_by ? el('span', { class: 'muted' }, ` · 批准人 ${f.approved_by} · 原因 ${f.reason ?? '—'} · 开始于 ${clock(f.opened_utc)}`) : ''],
    ['来源修订', !r ? '没有记录' : r.old ? `改过或撤回旧数 ${num(r.old)} 处，最近 ${clock(r.last_utc)}` : '没有改过旧数',
      r && r.total > r.old ? el('span', { class: 'muted' }, `；另有 ${num(r.total - r.old)} 条是新一天的数据，或每天跟着变的计算截至日`) : ''],
    // 来源文档里的取数限制、登记时的编号：用数的人不用看，维护的人要查得到
    ['登记备注', el('details', { class: 'disc' }, el('summary', {}, '来源文档的原话和登记依据，给维护的人看'),
      [['来源文档', c.description], ['备注', c.note], ['依据', c.evidence]].filter(x => x[1]).map(([k, v]) => el('p', {}, `${k}：${v}`)))],
  ])
}

/**
 * 取数与试运行、导出、两种写法、图表（一个对象管一张表的状态）。
 * 取数、收结果、两种写法、导出几步不碰页面，测试（tests/site/snippets.mjs）直接用它们核对页面给的写法。
 */
export class Trial {
  constructor(db, meta, sample, index) {
    Object.assign(this, { db, meta, sample, index })
    this.shape = meta.shape
    this.first = firstOf(meta.files)
    this.last = lastOf(meta.files)
    this.q = defaults(meta)
    this.business = meta.fields.map(f => f.field).filter(c => isBusiness(c) && c !== this.shape.date && c !== this.shape.code && !this.blank(c))
    this.chosen = new Set(this.business)
    this.result = null
    this.page = 0
    this.token = 0
    // 换源期间（站点数据里这张表的 failover 有值）：接缝日起的行在备用库，页面不读备用库（服务也不给），
    // 只读 tushare 的话会与取数函数的结果对不上，所以页面上不试运行、不导出、不出图，只给两种写法
    this.switch = meta.failover?.from ? meta.failover : null
    this.tab = 'python'
    this.chartState = { field: null, fields: null, code: null, kline: false }
  }

  /** 标「暂无」的列：没有数，挑列的框里不列，取数也不带。 */
  blank(c) { return isEmpty(this.meta.fields.find(f => f.field === c)) }

  dateInput(id, label, value) {
    const kind = this.shape.date_kind
    const hint = kind === 'month' ? '2026-12' : kind === 'quarter' ? '2026Q3' : '2026-12-07'
    const input = el('input', { id, name: id.replace('t-', ''), type: 'text', inputmode: kind === 'quarter' ? 'text' : 'numeric', autocomplete: 'off',
      value: snip.showDate(kind, value), placeholder: `例如 ${hint}`, 'aria-describedby': `${id}-err`, spellcheck: 'false' })
    input.addEventListener('change', () => { this.spanned = true; this.readForm(false) })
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
          this.spanned = true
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
      const v = raw ? snip.real(kind, normalizeDate(kind, raw)) : ''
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
    if (codes) {
      const had = this.q.codes.length > 0, list = codes.value.split(/[\s,，、;；]+/).map(s => s.trim()).filter(Boolean)
      this.q.codes = list
      if (ok && had !== list.length > 0) this.respan(had, list.length > 0)
    }
    for (const b of this.form.querySelectorAll('.presets button')) {
      b.setAttribute('aria-pressed', String(b.dataset.a === this.q.start && b.dataset.b === this.q.end))
    }
    if (!strict) this.renderSnippets()
    return ok
  }

  /** 填上了代码、起止还是默认的最新一天：换成近 1 年（照旧只看一天，就只有一行，也没有走势）；代码清空了，换回最新一天的全部。自己选过区间、改过起止的不动。 */
  respan(had, has) {
    if (this.spanned) return
    const was = defaults(this.meta, had ? '-' : null), to = defaults(this.meta, has ? '-' : null)
    if (this.q.start !== was.start || this.q.end !== was.end || was.start === to.start && was.end === to.end) return
    Object.assign(this.q, { start: to.start, end: to.end })
    this.fillInputs()
  }

  renderForm() {
    const s = this.shape
    const parts = []
    if (s.date) {
      parts.push(el('div', { class: 'bank dates' }, this.presets(),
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
      const own = this.meta.fields.find(x => x.field === f), name = label(own)
      return el('label', { class: 'fchk', title: own?.note ?? '' }, el('input', { type: 'checkbox', value: f, checked: this.chosen.has(f),
        onchange: e => { e.target.checked ? this.chosen.add(f) : this.chosen.delete(f); this.renderSnippets() } }),
      el('span', {}, name), name !== f ? el('code', {}, f) : null)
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
      ? el('div', { class: 'bank actions' }, el('span', { class: 'muted small' }, '换源中，页面不运行；条件改了，两种写法跟着变。'))
      : el('div', { class: 'bank actions' },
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
    const one = this.sample.rows.map(r => r[i]).find(v => v !== null)
    return one ? `只想看某几个的时候才填，写法像 ${one}` : ''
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
    if (!fields.length) return all.filter(c => isBusiness(c) && !this.blank(c))
    return [...new Set([this.shape.date, this.shape.code, ...fields].filter(Boolean))].filter(c => all.includes(c))
  }

  async run() {
    if (!this.readForm(true)) {
      this.form.querySelector('[aria-invalid="true"]')?.focus()
      return
    }
    if (this.switch) {   // 换源期间不在页面上读（见构造函数）；区间按钮、条件照样改两种写法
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
      this.lostChart(err)
      return
    }
    if (token !== this.token) return  // 后到的旧请求不覆盖新结果
    this.accept(r)
    clearTimeout(dim)
    this.out.classList.remove('stale')
    this.out.removeAttribute('aria-busy')
    // 行数和耗时在结果上方那一行里写了；窄屏结果在屏幕外，按钮旁也留一句（宽屏由样式收起）
    status.textContent = r.tooBig ? '' : `共 ${num(r.total)} 行`
    this.form.dataset.state = 'done'
    announce(r.tooBig ? '要读的文件太大，没有在浏览器里读' : `共 ${num(r.total)} 行 · ${(r.ms / 1000).toFixed(1)} 秒`)
    this.renderResult()
    this.renderSnippets()
    this.renderChart()
  }

  /** 没读到时「走势」那块也说一声：还停在「正在读…」的话，人会一直等。上一次的图和现在的条件对不上，一起换掉。 */
  lostChart(err) {
    const box = this.chartBox
    if (!box?.isConnected) return
    this.ctl = null
    box.classList.remove('few')
    box.replaceChildren(el('div', { class: 'empty' }, failure(`走势没有读到：${err.message}`, () => this.run())))
  }

  /** 这组条件写成一串：和上次运行的一样，两种写法才按上次的结果写。 */
  asking() {
    return JSON.stringify([this.q.start || null, this.q.end || null, this.q.codes, this.columns(), this.only ?? null])
  }

  /** 按表单上这组条件取数（不碰页面）。 */
  fetch() {
    return this.db.query(this.meta.id, { start: this.q.start || undefined, end: this.q.end || undefined,
      codes: this.q.codes, fields: this.picked(), only: this.only })
  }

  /** 收下一次取数的结果：结果表、导出和两种写法都按它（两种写法用这次结果的列）。 */
  accept(r) {
    this.result = r
    this.kept = this.only   // 这份结果筛没筛：下载的文件名、行数旁边的话按它写
    this.ran = this.asking()
    this.page = 0
  }

  /** 「导出」的是取到的全部行：页面上只列前 20,000 行时，照同一组条件再取一次，不截断。 */
  async complete() {
    const r = this.result
    if (!r.truncated) return this.exported()
    const [start, end, codes, , only] = JSON.parse(this.ran)
    return this.exported(await this.db.query(this.meta.id, { start: start ?? undefined, end: end ?? undefined, codes, fields: r.columns, only: only ?? undefined, limit: Infinity }))
  }

  /** 「导出 CSV」的文件名和内容。 */
  exported(r = this.result) {
    return { name: `${this.meta.id}${this.kept ? `_${this.onlyName}` : ''}_${r.start ?? 'all'}_${r.end ?? 'all'}${r.truncated ? '_前20000行' : ''}.csv`,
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
    if (this.kept && this.result?.raw) {
      return [el('p', {}, `这一段里有 ${num(this.result.raw)} 行，没有一行是「${this.onlyName}」。`),
        act(`${num(this.result.raw)} 行都要`, () => { this.only = null })]
    }
    if (this.q.codes.length) {
      return [el('p', {}, `代码 ${this.q.codes.join('、')} 在所选区间没有数据。代码要写全${this.codeHint() ? `，${this.codeHint()}` : ''}。`),
        act('清空代码，看全部', () => { this.q.codes = [] })]
    }
    return [el('p', {}, '所选条件没有数据。'),
      act('恢复默认条件', () => { this.q = defaults(this.meta); this.chosen = new Set(this.business) })]
  }

  /** 财报的结果里，同一家同一期有好几版（重述过、更新过）的：一共几家；一家一行的不用说，给 0。取了好几期的数的是「哪家哪一期」，不说。 */
  versions(r) {
    const s = this.shape, extra = (s.key ?? []).filter(k => k !== s.date && k !== s.code)
    if (s.kind !== 'report' || r.start !== r.end || !extra.length || !extra.every(k => /ann_date$|^update_flag$|type$|ANN_DT$|TYPE$/.test(k))) return 0
    const at = r.columns.indexOf(s.code), n = new Set(r.rows.map(x => x[at])).size
    return n < r.rows.length ? n : 0
  }

  renderResult() {
    const r = this.result
    this.out.closest('.desk')?.classList.toggle('brief', r.tooBig || r.rows.length <= 12)
    const kind = this.shape.date_kind
    if (r.tooBig) {
      this.out.replaceChildren(el('div', { class: 'note warn' }, icon('warn'),
        el('span', {}, `要读的文件共 ${bytes(r.bytes)}，超过浏览器里 ${bytes(MAX_BYTES)} 的上限，没有读。请缩小区间、少勾几列，或者用下面的 Python 取。`)))
      return
    }
    const range = this.shape.date ? `${r.start ? snip.showDate(kind, r.start) : '最早'} 至 ${r.end ? snip.showDate(kind, r.end) : '最新'}` : '整表'
    const head = el('div', { class: 'rfacts' },
      el('span', {}, '共 ', el('b', { class: 'num' }, num(r.total)), ` 行${this.kept ? `，只有「${this.onlyName}」` : ''}`,
        // 筛没筛看得见，也能不筛
        this.part && !(this.kept && r.raw === r.total) ? [' ', el('button', { type: 'button', class: 'lk', 'data-focus': 'part', onclick: async () => {
          this.only = this.kept ? null : this.part
          await this.run()
          this.out.querySelector('[data-focus="part"]')?.focus()
        } }, this.kept ? `${num(r.raw)} 行都要` : `只要「${this.onlyName}」`)] : null),
      el('span', {}, range),
      el('span', {}, `来源 ${sourceOf(this.meta.entry)}`),
      el('span', {}, `数据截至 ${day(this.last)}`),
      el('span', {}, `读了 ${r.files.length} 个文件，${r.mode === 'range' ? '分段读' : r.mode === 'whole' ? '整文件读' : '—'}`,
        r.fallback ? tip(r.fallback, '为什么改为整文件读') : null),
      el('span', {}, `${num(r.ms)} 毫秒`),
      r.truncated ? el('span', { class: 'tag-q' }, `下面只列前 ${num(MAX_ROWS)} 行，导出的是全部`) : null)
    if (!r.total) {
      this.out.replaceChildren(head, el('div', { class: 'empty' }, this.emptyState()))
      return
    }
    const twice = this.versions(r)
    if (twice) head.append(el('span', { class: 'twice' }, `同一家改过的几版都在：${num(twice)} 家 ${num(r.rows.length)} 行。要加总，先一家只留公告日最晚的那一行（同一天公告的留更新标识是 1 的），不然会重复算`))
    const actions = el('div', { class: 'bank actions' },
      el('button', { type: 'button', class: 'btn', 'data-focus': 'export', onclick: async e => {
        // 先把「正在导出…」画出来，下一帧再拼 CSV、下载。几千行拼起来要 100 毫秒上下（S5 实测：股票列表 5,929 行，92–151 毫秒），
        // 放在点击这一帧里，点击的响应就要等它（问题清单 4-18）
        const button = e.currentTarget, label = button.querySelector('.lbl')
        if (button.getAttribute('aria-busy') === 'true') return
        button.setAttribute('aria-busy', 'true')
        label.textContent = '正在导出…'
        await nextFrame()
        try {
          const { name, body } = await this.complete()
          download(name, body)
          announce(`已导出 ${name}`)
        } catch (err) {
          announce(`没导出成：${err.message}`)
        } finally {
          button.removeAttribute('aria-busy')
          label.textContent = '导出 CSV'
        }
      } }, icon('download'), el('span', { class: 'lbl' }, '导出 CSV')),
      el('details', { class: 'menu' }, el('summary', { class: 'btn ghost', 'data-focus': 'files' }, icon('download'), `下载原文件（${r.files.length}）`),
        el('ul', { class: 'plain' }, r.files.map(p => {
          const f = this.meta.files.find(x => x.path === p)
          return el('li', {}, el('a', { href: this.db.url(p), download: p.split('/').at(-1) }, p.split('/').at(-1)),
            el('span', { class: 'muted' }, `　${bytes(f?.bytes)}，${num(f?.rows)} 行`))
        }))))
    const numeric = new Set(this.derived(r).nums.map(x => x.field)), as = asNumbers(r.columns, r.rows.slice(0, 200), this.meta.fields).rows
    this.right = r.columns.map((c, i) => as.some(x => typeof x[i] === 'number' || typeof x[i] === 'bigint'))
    this.pages = Math.ceil(r.rows.length / PAGE)
    const own = c => this.meta.fields.find(f => f.field === c)
    this.caption = el('caption', { class: 'sr' })
    this.tbody = el('tbody', {})
    const table = el('div', { class: 'tw' }, el('table', { class: 'grid data' },
      this.caption,
      el('thead', {}, el('tr', {}, r.columns.map((c, i) => el('th', { scope: 'col', title: c, class: this.right[i] ? 'num' : '' },
        numeric.has(c) && this.shape.kind !== 'snapshot' && this.shape.kind !== 'event'
          ? el('button', { type: 'button', class: 'th-chart', 'aria-label': `${label(own(c)) || c} 看图`, title: '看图',
            onclick: () => this.showChart(c) }, icon('chart')) : null, el('span', {}, label(own(c)) || c))))),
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
    this.tbody.replaceChildren(...rows.map(row => el('tr', {}, row.map((v, i) => cell(v, this.right[i])))))
  }

  request() {
    const r = this.result
    const fresh = r && this.ran === this.asking()
    return snip.request(this.meta, { start: this.q.start, end: this.q.end, codes: this.q.codes, only: this.only,
      columns: fresh && !r.tooBig ? r.columns : this.columns() }, fresh ? r : {})
  }

  /**
   * 两种写法。条件改了、试运行跑完只换三段代码的文字，页签和面板不重建（焦点不动）。
   */
  renderSnippets() {
    if (!this.snips) return
    const req = this.request()
    this.code = { python: snip.python(req), sql: snip.sql(req) }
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
      const pre = el('pre', { tabindex: '0', 'data-focus': `pre-${k}`, 'aria-label': `${label}写法` }, code)
      const none = el('p', { class: 'muted', hidden: true }, '这张表写不成 SQL，请用 Python。')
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

  /** 走势画的是不是全部代码：一行一个代码的表，上次运行（没运行过就是现在的条件）没填代码。 */
  everyone() {
    return !!this.shape.code && ['panel', 'report'].includes(this.shape.kind) && !(this.result ? JSON.parse(this.ran)[2] : this.q.codes).length
  }

  /**
   * 全部代码时一天画一个什么数：mid 中位数（带上中间一半）、sum 合计、count 只数有多少条。
   * 清单里有的数照清单定的（config/site/groups.csv、market.csv），和首页、「全部股票」那一页是同一个数；
   * 清单里没有的：一行一只股票的取中位数；指数、合约这类一行一个单位，只有百分数、倍数放在一起有意思，别的只数条数。
   * 同一个代码一天有好几行的（每个营业部一行），也只数条数。
   */
  manner(field, stocks) {
    // 三张报表的主键里还有公告日、报表类型：清单里登记了怎么挑最后公告的那一行（newest），挑完就是一家一行
    // 规范层的表主键里多了报表类型，库里只有合并报表，本来就是一家一行（one）
    const more = this.newest || this.shape.one ? [] : (this.shape.key ?? []).filter(k => k !== this.shape.date && k !== this.shape.code && k !== 'update_flag')
    if (more.length) return 'count'
    const known = this.known?.(field)
    if (known) return { mid: 'mid', updown: 'mid', top: 'mid', sum: 'sum' }[known.all.middle] ?? (stocks ? 'mid' : 'count')
    return stocks || ['%', '倍', '小数比例'].includes(this.meta.fields.find(f => f.field === field)?.unit) ? 'mid' : 'count'
  }

  /** 每一天（每一期）全部代码合起来的那个数。和结果表分开读：结果只有最近一天，走势要好多天；选了一段的只画那一段。 */
  overall(field) {
    const s = this.shape, [start, end] = this.result ? JSON.parse(this.ran) : [this.q.start, this.q.end], one = !start || !end || start === end, id = `${field}|${one ? '' : `${start}|${end}`}`
    this.overalls ??= new Map()
    if (!this.overalls.has(id)) { const p = work.call(this); this.overalls.set(id, p); p.catch(() => this.overalls.delete(id)) }
    return this.overalls.get(id)

    async function work() {
      // 从最近的文件往回，够大就停；只按要读的那几列算。一年一个文件的表，图上最多画 60 天，不用从年初读起
      let size = 0, from = null
      const cols = [s.date, s.code, field, ...(this.newest ?? [])]
      for (const f of this.meta.files.filter(f => f.rows && f.last).sort((a, b) => (a.last < b.last ? 1 : -1))) {
        const w = weigh(this.meta, [f], cols)
        if (from && size + w > 2 * AUTO_BYTES) break
        size += w
        if (!from || f.first < from) from = f.first
      }
      if (one && s.kind !== 'report' && s.date_kind === 'day' && this.last) from = later(from, shift('day', this.last, { days: 100 }))
      const newest = this.newest ?? [], r = await this.db.query(this.meta.id, { start: one ? from : start > from ? start : from, end: one ? this.last : end, fields: [field, ...newest], limit: Infinity, maxBytes: Infinity, packed: true })
      // 几十万行：不拆成一行一行，按列取第几行的那一格；每做十来毫秒让一次，页面照样能点
      const n = r.pack.n, col = c => (r.columns.includes(c) ? reader(r.pack.cols[c]) : () => null), dayOf = col(s.date), codeOf = col(s.code), valueOf = col(field), by = newest.map(col), some = Math.min(n, 400), rest = pace()
      let known = 0
      for (let i = 0; i < some; i++) if (isStock(String(codeOf(i)))) known++
      const stocks = known > some / 2
      const how = this.manner(field, stocks), listed = stocks && how !== 'count' ? await this.roster?.() : null, days = new Map()   // 个股的只算在市的 A 股，和「全部股票」那一页是同一批
      for (let i = 0; i < n; i++) {
        if (i % 2000 === 0) await rest()
        const c = codeOf(i)
        if (listed && !listed.has(c)) continue
        const d = dayOf(i), day1 = days.get(d) ?? days.set(d, how === 'count' ? { n: 0, who: new Set() } : new Map()).get(d)
        if (how === 'count') { day1.n++; day1.who.add(c); continue }
        const old = by.length ? day1.get(c) : undefined   // 记的是第几行
        if (old !== undefined) { const f = by.find(g => String(g(i) ?? '') !== String(g(old) ?? '')); if (f && String(f(i) ?? '') < String(f(old) ?? '')) continue }
        day1.set(c, i)
      }
      const list = [...days].sort((a, b) => (a[0] < b[0] ? -1 : 1)), zero = zeroed(this.meta.fields.find(f => f.field === field))
      let nil = 0
      const number = i => { const v = toNumber(valueOf(i)); return zero && v === 0 ? (nil++, null) : v }
      const read = how === 'count' ? list : []
      if (how !== 'count') for (const [d, m] of list) { await rest(); for (const [c, i] of m) m.set(c, number(i)); read.push([d, m]) }
      await rest()
      // 数还不全的那一期不画（刚公布一半，或者有一批有行没有数）：和首页同一条规矩
      const kept = how === 'count' ? null : new Set(steady(read.map(x => x[1]), { total: how === 'sum', report: s.kind === 'report' }))
      const rows = []
      for (const [i, [d, m]] of read.entries()) { if (kept && !kept.has(i)) continue; await rest(); const x = how === 'count' ? { d, n: m.n } : { d, ...gist([...m.values()]) }; if (x.n) rows.push(x) }
      // 只数条数的照画，最近一期比上一期少了一成的说一声；每天换一批的名单不说
      const [a, b] = read.slice(-2).map(x => x[1]), less = how === 'count' && b && a.n >= 50 && [...a.who].filter(c => b.who.has(c)).length > a.who.size / 2 && b.n < a.n * .95 ? a.n - b.n : 0
      return { how, stocks, zero: nil > 0, less, rowsOnly: how === 'count' && this.meta.fields.every(f => this.manner(f.field, stocks) === 'count'), rows: rows.slice(-(s.kind === 'report' ? 12 : one ? 60 : rows.length)), short: kept ? read.filter((_, i) => !kept.has(i)).map(x => x[0]) : [] }
    }
  }

  /** 按当前状态建图表控件。控件改了只改状态，再调 syncControls（控件跟着状态走）和 replot。 */
  chartControls(d, valid, ohlc, textTag, byCode) {
    const s = this.shape, st = this.chartState
    const box = el('div', { class: 'bank chart-ctl' })
    if (this.everyone()) byCode = ohlc = false
    // 代码：面板、报告期先选代码
    if (byCode) {
      box.append(el('label', { class: 'fld' }, el('span', { class: 'lab' }, `代码（${d.codes.length}）`),
        el('select', { 'data-focus': 'code', onchange: e => { st.code = e.target.value; this.replot() } },
          d.codes.slice(0, 500).map(c => { const n = this.nameOf?.(c) ?? c; return el('option', { value: c, selected: c === st.code }, n === c ? c : `${n} ${c}`) }))))
    }
    if (s.kind === 'event') {
      box.append(el('span', { class: 'muted small' }, `按${label(this.meta.fields.find(f => f.field === s.date)) || s.date}计数`))
    } else if (s.kind === 'wide') {
      box.append(el('fieldset', { class: 'lines' }, el('legend', {}, `线（最多 ${MAX_LINES} 条）`),
        valid.map(f => el('label', { class: 'fchk' },
          el('input', { type: 'checkbox', value: f, 'data-focus': `line-${f}`,
            onchange: e => { st.fields = e.target.checked ? [...st.fields, f] : st.fields.filter(x => x !== f); this.syncControls(); this.replot() } }),
          el('span', { class: 'swatch', hidden: true }),
          el('span', {}, label(this.meta.fields.find(x => x.field === f)) || f)))))
    } else {
      box.append(el('label', { class: 'fld' }, el('span', { class: 'lab' }, '字段'),
        el('select', { 'data-focus': 'field', onchange: e => { st.field = e.target.value; st.kline = false; this.syncControls(); this.replot() } },
          valid.map(f => el('option', { value: f, selected: f === st.field }, label(this.meta.fields.find(x => x.field === f)) || f)))))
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
      const [say, act] = Array.isArray(message) ? message : [message]
      box.replaceChildren(el('div', { class: 'empty' }, el('p', {}, say), act))
    }
    const go = () => el('button', { type: 'button', class: 'btn primary', onclick: () => this.run() }, icon('play'), el('span', { class: 'lbl' }, '按右边的条件运行'))
    if (s.kind === 'snapshot') return empty('快照表没有时间维度，不出图。')
    if (this.switch) return empty('换源中，页面不读这张表的数据，不出图。')
    const every = this.everyone() && this.first
    if (!every && (!r || r.tooBig || !r.total)) {
      return empty(!this.first ? '库里还没有这张表的数据，没有图。'
        : !r ? [`这张表有 ${bytes(this.meta.entry.bytes)}，没有自动运行。少勾几列、缩短日子会快一些`, go()] : r.tooBig ? '要读的文件太大，没有结果可画。' : '结果是空的，没有可画的点。')
    }
    const basis = every && (!r || r.tooBig || !r.total) ? { columns: this.columns(), rows: this.sample?.rows ?? [] } : r
    if (every && basis !== r) this.derivedFor = null
    const d = this.derived(basis)
    if (every) return this.drawEvery(d, keep, empty)
    const di = r.columns.indexOf(s.date)
    const ci = s.code ? r.columns.indexOf(s.code) : -1
    const byCode = ci >= 0 && s.kind !== 'event'
    const st = this.chartState
    if (byCode && !d.codes.includes(st.code)) st.code = d.codes[0]
    if (s.kind !== 'event' && !d.nums.length) return empty('这几列里没有数字，画不了图。')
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
    // 同一个代码同一天有几行（主键里还有别的列，例如每家期货公司一行）：首尾连成一条线是假走势，不画。
    // 报告期表同一期有几版时取 update_flag 最大的那行，图下写明
    let picked = ''
    if (s.kind !== 'event' && new Set(rows.map(x => x[di])).size < rows.length) {
      const ui = r.columns.indexOf('update_flag'), by = new Map()
      if (s.kind === 'report' && ui >= 0) {
        for (const x of rows) { const o = by.get(x[di]); if (!o || String(x[ui] ?? '') >= String(o[ui] ?? '')) by.set(x[di], x) }
        rows = [...by.values()]
        picked = '；同一期有几版的，取最新一版'
      } else {
        const more = (s.key ?? []).filter(k => k !== s.date && k !== s.code)
        return empty(`同一天有多行${more.length ? `（主键还有 ${more.join('、')}）` : ''}，连成线会是假走势，不画。逐行的数在结果表里。`)
      }
    }
    const kind = s.date_kind, named = c => label(this.meta.fields.find(f => f.field === c)) || c
    let spec
    if (s.kind === 'event') {
      const count = new Map()
      for (const x of rows) count.set(x[di], (count.get(x[di]) ?? 0) + 1)
      spec = { kind: 'count', labels: [...count.keys()].map(v => snip.showDate(kind, v)), series: [{ name: '条数', data: [...count.values()] }] }
    } else {
      const labels = rows.map(x => snip.showDate(kind, x[di]))
      if (s.kind === 'wide') {
        spec = { kind: 'lines', labels, series: st.fields.map(f => ({ name: named(f), data: rows.map(x => toNumber(x[r.columns.indexOf(f)])) })) }
      } else if (st.kline && ohlc) {
        const at = ohlc.map(c => r.columns.indexOf(c))  // open high low close → ECharts 要 [open, close, low, high]
        spec = { kind: 'kline', labels, series: [{ name: 'K 线' }],
          ohlc: rows.map(x => [toNumber(x[at[0]]), toNumber(x[at[3]]), toNumber(x[at[2]]), toNumber(x[at[1]])]) }
      } else {
        const i = r.columns.indexOf(st.field)
        spec = { kind: 'line', labels, series: [{ name: named(st.field), data: rows.map(x => toNumber(x[i])) }] }
      }
    }
    const textTag = spec.kind === 'line' && !!d.nums.find(x => x.field === st.field)?.text
    const points = spec.labels.length, few = points < 4 && spec.kind !== 'kline'   // 不到 4 个点只列读数：不留画图的高度，切图形、缩放的按钮也收起
    box.classList.toggle('few', few)
    const values = (spec.series[0]?.data ?? []).filter(v => v !== null && v !== undefined)
    const title = spec.kind === 'count' ? '按日计数' : spec.kind === 'kline' ? `${st.code ? this.nameOf?.(st.code) ?? st.code : ''} K 线` : spec.kind === 'lines'
      ? `${spec.series.length} 条线` : `${named(st.field)}${st.code ? ` ${st.code}` : ''}`
    const unit = spec.kind === 'line' ? this.meta.fields.find(f => f.field === st.field)?.unit : null
    const summary = `${title}：${spec.labels[0] ?? ''} 至 ${spec.labels.at(-1) ?? ''}，${num(points)} 个点`
      + (spec.kind === 'line' && values.length ? `，最新 ${num(values.at(-1))}${unitText(unit)}` : '') + picked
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
    for (const x of controls.querySelectorAll('.seg, [data-focus="reset"]')) x.hidden = few
    if (few) {
      below([el('p', { class: 'muted small' }, `只有 ${points} 个点，不画线，直接列出读数：`),
        el('ul', { class: 'readings' }, spec.labels.map((label, i) => el('li', {}, el('span', {}, label),
          el('b', { class: 'num' }, spec.series.map(x => (spec.kind === 'line' ? inWords(this.meta.fields.find(f => f.field === st.field), x.data[i]) : num(x.data[i]))).join(' · ')))))])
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

  /** 没填代码：全部代码每天的中位数、合计或者条数。 */
  async drawEvery(d, keep, empty) {
    const box = this.chartBox, st = this.chartState, s = this.shape, valid = d.nums.map(x => x.field), turn = this.turnOf = (this.turnOf ?? 0) + 1
    st.code = null; st.kline = false
    if (!valid.length) return empty('这几列里没有数字，画不了图。')
    if (!valid.includes(st.field)) st.field = valid.includes(s.chart?.field) ? s.chart.field : valid[0]
    // 来源整列都没有给的（柜台债的收益率）：先画有数的那一列；人自己挑了它，再说这一列是空的
    const r = this.result, full = f => { const i = r.columns.indexOf(f); return r.rows.some(x => x[i] !== null && x[i] !== undefined && x[i] !== '') }
    if (!keep && r?.rows.length && !full(st.field)) st.field = valid.find(full) ?? st.field
    const same = keep && this.ctl && this.ctl.parentNode === box && this.ctlTag === 'every'
    if (same) this.syncControls()
    else { box.replaceChildren(this.chartControls(d, valid, null, false, false), el('p', { class: 'muted small' }, '正在读…')); this.ctlTag = 'every' }
    const controls = this.ctl, put = (...x) => { while (controls.nextSibling) controls.nextSibling.remove(); box.append(...x) }
    let got
    try { got = await this.overall(st.field) } catch (err) { if (turn === this.turnOf && box.isConnected) put(failure(`走势没有读到：${err.message}`, () => this.renderChart())); return }
    if (turn !== this.turnOf || !box.isConnected) return
    const { how, rows, stocks, short, zero, less } = got, f = this.meta.fields.find(x => x.field === st.field), name = label(f) || st.field, unit1 = s.kind === 'report' ? '期' : '天', who = stocks && how !== 'count' ? '全部股票' : '全部代码'
    if (!rows.length) return put(el('div', { class: 'empty' }, el('p', {}, r?.rows.length && !full(st.field) ? `「${name}」这一列来源没有给数，都是空的。换一列看。` : '这一段没有可画的点。')))
    const item = { unit: f?.unit, name, field: st.field, theme: this.theme }, v = rows.map(x => (how === 'sum' ? x.sum : how === 'mid' ? x.mid : x.n)), k = how === 'count' ? { f: num, u: '条', k: 1 } : scale(item, v.at(-1), v), n = x => +(x * k.k).toPrecision(12), say = x => how === 'count' ? `${num(x)} 条` : `${written(item, { ...k, f: y => k.f(y / k.k) }, x)}${k.u ? `${k.u === '%' ? '' : ' '}${k.u}` : ''}`
    const labels = rows.map(x => snip.showDate(s.date_kind, x.d)), word = { mid: '中位数', sum: '合计', count: '条数' }[how], few = rows.length < 4
    const spec = how === 'mid' ? { kind: 'band', labels, series: [{ name: word, data: v.map(n) }], low: rows.map(x => n(x.q1)), high: rows.map(x => n(x.q3)), say } : { kind: how === 'sum' ? 'line' : 'count', labels, series: [{ name: word, data: v.map(n) }] }
    const summary = `${how === 'count' ? '这张表' : `${name}：${who}`}每${unit1}的${word}，${labels[0]} 至 ${labels.at(-1)}，${num(rows.length)} ${unit1}，最新 ${say(n(v.at(-1)))}${how === 'mid' ? `；淡色是中间一半，最新 ${say(spec.low.at(-1))} ～ ${say(spec.high.at(-1))}` : ''}${zero ? '；写 0 的当成没有，没算进去' : ''}${less ? `；比上一${unit1}少 ${num(less)} 条，可能还没有给全` : ''}${short.length ? `；${short.length > 3 ? `${short[0] > rows.at(-1).d ? `${snip.showDate(s.date_kind, short[0])} 起的` : '另有'} ${num(short.length)} ${unit1}数不全` : `${short.map(d => snip.showDate(s.date_kind, d)).join('、')} 有一批没有数`}，没画` : ''}`
    const note = how === 'count' ? `${(s.key ?? []).length > 2 ? `一个代码一${unit1}有好几行` : '一行一个单位，放在一起取中间没有意思'}，所以画的是条数。` : '', hint1 = `${note}要看单独一个怎么走：点上面表里的一行，或者在「代码」里填。`
    box.classList.toggle('few', few)
    for (const x of controls.querySelectorAll('.seg, [data-focus="reset"]')) x.hidden = few
    controls.querySelector('.fld').hidden = got.rowsOnly   // 只数条数的表，换哪一列都一样，不放挑列的框
    if (few) return put(el('p', { class: 'muted small cap' }, summary), el('ul', { class: 'readings' }, labels.map((l, i) => el('li', {}, el('span', {}, l), el('b', { class: 'num' }, say(n(v[i])))))), el('p', { class: 'muted small' }, hint1))
    const canvas = box.querySelector(':scope > .chart') ?? el('div', { class: 'chart', role: 'img' })
    canvas.setAttribute('aria-label', summary)
    if (!canvas.isConnected || canvas.nextSibling?.className !== 'muted small cap') put(canvas, el('p', { class: 'muted small cap' }), el('p', { class: 'muted small tail' }))
    box.querySelector(':scope > .cap').textContent = summary
    ;(box.querySelector(':scope > .tail') ?? box.appendChild(el('p', { class: 'muted small tail' }))).textContent = hint1
    try { this.zoomReset = (await draw(canvas, spec)).reset } catch (err) { put(failure(err.message, () => this.renderChart())) }
  }

  mount() {
    this.form = el('form', { class: 'trial', 'aria-label': '试运行条件', novalidate: true, dataset: { state: 'idle', runs: '0' } })
    this.form.addEventListener('submit', e => { e.preventDefault(); this.run() })
    this.out = el('div', { class: 'result', role: 'region', 'aria-label': '试运行结果' })
    this.snips = el('div', { class: 'snips' })
    this.chartBox = el('div', { class: `chart-box${(this.meta.entry.recent ?? [1, 1, 1, 1]).filter(Boolean).length < 4 ? ' few' : ''}` })
    this.chartBox.replaceChildren(el('p', { class: 'muted small' }, '正在读…'))   // 大表要读几秒，先说一声
    this.renderForm()
    const sw = this.switch
    this.out.replaceChildren(sw
      ? el('div', { class: 'empty' },
        el('p', {}, `换源中：${day(sw.from)} 起的行在备用库（${sw.standby}），页面不读备用库，这张表在页面上不试运行、不导出、不出图。`),
        el('p', { class: 'muted' }, '用两种写法取数：它们按接缝日读，之前是 tushare 的行，之后是备用源的行，每行带来源标记 _src。'))
      : this.first ? (this.meta.entry.kind === 'snapshot' ? el('div', { class: 'empty' }, el('p', {}, '选好条件，点「运行」。')) : '')   // 有图表区的表，说明和按钮在图表区里
        : el('div', { class: 'empty' }, el('p', {}, '库里还没有这张表的数据'), el('p', { class: 'muted' }, whyEmpty(this.meta.entry)),
          el('p', { class: 'muted' }, '两种写法现在就能复制，有数据以后直接用。')))
    return { form: this.form, out: this.out, snips: this.snips, chart: this.chartBox }
  }

  /** 照现在的条件，要读多大。 */
  heavy() {
    let files = forCodes(this.meta, this.q.codes).files.filter(f => f.rows)
    if (this.shape.date) files = files.filter(f => !f.first || !f.last || ((!this.q.start || f.last >= this.q.start) && (!this.q.end || f.first <= this.q.end)))
    return files.length ? weigh(this.meta, files, this.columns()) : Infinity
  }

  /** 只看一个代码、表又很大：先只勾画图用得上的几列（开高低收、正在看的那一列），别的列要用再勾。 */
  lean() {
    if (!this.q.codes.length || this.heavy() <= AUTO_BYTES) return
    const chart = this.shape.chart ?? {}, want = new Set([...(chart.ohlc ?? []), chart.field, this.chartState.field].filter(Boolean))
    this.chosen = new Set(this.business.filter(f => want.has(f)))
    this.renderForm()
  }

  autoRun() {
    if (this.switch) return this.renderChart()
    this.lean()
    return this.heavy() <= AUTO_BYTES ? this.run() : this.renderChart()
  }
}

/** 面包屑里「规范层」这几个字点了去哪。 */
const WAY = { 规范层: '#/tables', 应用层: '#/tables?by=app', 贴源层: '#/tables?by=src' }

let current = null   // 现在这一页的 { chart, trial }：换深浅色时重画它的图。只挂一个监听，换页后不会一个个攒下来
globalThis.document?.addEventListener('themechange', () => { if (current?.chart.isConnected && current.trial.result) current.trial.replot() })

/** at：地址里带的——只看哪个代码、哪一天、找什么、点开第几行（sheet.js）。 */
export async function renderDetail(main, state, id, field, alive = () => true, at = {}) {
  const { db, index } = state
  // 没有数据的表没有样例文件，不去要（免得浏览器记一条 404）
  const e = index.tables.find(t => t.id === id), hasRows = (e?.rows ?? 0) > 0
  if (!e) {
    const like = index.tables.find(t => t.id.startsWith(id) || t.id.endsWith(`.${id}`))   // fina_indicator → fina_indicator_vip
    main.replaceChildren(el('div', { class: 'void' }, el('h1', { class: 'none', tabindex: '-1' }, '没找到'), el('p', { class: 'why-1' }, `数据库里没有叫「${id}」的表。`),
      el('p', { class: 'acts' }, like ? el('a', { class: 'btn primary', href: tableHref(like.id) }, `看 ${like.name}（${like.id}）`) : null, el('a', { class: 'btn', href: '#/tables' }, '看全部数据表'))))
    return
  }
  const theme = state.finder.themesOf(id)[0], it = state.items.find(c => c.table === id && c.field === field), know = it?.know, can = verdict(e), hold = el('div', { class: 'tb-b' }, skeleton(6, 'tall'))
  // 表名、一行是什么、能不能用在目录里就有，先写出来，不等详情
  main.replaceChildren(el('article', { class: 'tb' },
    el('nav', { class: 'crumb', 'aria-label': '位置' }, el('a', { class: 'up1', href: '#/tables', title: '按 Esc 也能退回去' }, icon('right'), '全部数据表'), el('a', { href: WAY[e.layer] ?? '#/tables' }, e.layer), e.layer === '规范层' ? el('a', { href: `#/tables?g=${encodeURIComponent(e.big)}` }, e.big) : el('a', { href: themeHref(theme) }, theme)),
    el('h1', { class: 'ttl', tabindex: '-1' }, e.name, e.rows ? layerTag(e) : null),
    el('p', { class: 'means idline' }, el('span', {}, '表名'), el('code', {}, e.id), e.from?.length ? el('span', { class: 'src-of' }, e.layer === '应用层' ? '从 ' : '从 tushare 的 ', e.from.slice(0, 4).map((x, i) => [i ? '、' : '', el('a', { href: tableHref(x) }, x)]), e.from.length > 4 ? ` 等 ${num(e.from.length)} 张` : '', e.layer === '应用层' ? ' 算出来' : ' 转来') : null),
    e.row ? el('p', { class: 'means' }, el('span', {}, '一行是什么'), e.row) : null,
    know && know !== '-' ? el('p', { class: 'means' }, el('span', {}, '要知道'), `${it.name}：${know}`) : null,
    el('div', { class: 'usable' }, el('span', { class: `can ${can.can}` }, can.title), can.list.filter(x => can.can !== 'ok' && x.say).map(x => el('span', {}, x.say, x.fix ? ` ${x.fix}` : ''))),
    hold))
  main.setAttribute('aria-busy', 'true')
  // 要出图的表，图表库和数据一起下载，不等数据读完；不到 4 天的表只列读数，用不着
  if (hasRows && e.kind !== 'snapshot' && !(e.recent && e.recent.filter(Boolean).length < 4)) fetchECharts()
  if (hasRows) db.warm()
  let meta, sample
  try {
    ;[meta, sample] = await Promise.all([db.table(id), hasRows ? db.sample(id) : null])
  } catch (err) {
    if (!alive()) return
    main.removeAttribute('aria-busy')
    hold.replaceChildren(failure(`这张表的详情没有读到：${err.message}`, () => renderDetail(main, state, id, field, alive, at)))
    return
  }
  if (!alive()) return   // 读的时候已经换到别的页了
  main.removeAttribute('aria-busy')
  // 从「每股分红（税前）」点进来，表名、列名都换了叫法：说清楚要的那个数在哪一列
  if (field && !meta.fields.some(f => f.field === field)) {   // 地址里写错的列名：说清楚没有，下面是整张表
    main.querySelector('.ttl')?.after(el('p', { class: 'means asked' }, el('span', {}, '你要的'), `这张表里没有「${field}」这一列，下面是整张表`))
    field = null
  }
  const col = label(meta.fields.find(f => f.field === field)), asked = state.items.filter(c => c.table === id && c.field === field)
  const part = asked.length === 1 && asked[0].only && !at?.k ? asked[0] : null, list = part && !part.top && /股票$/.test(part.name)
  if (asked.length === 1 && col && asked[0].name !== col && !(at?.k && /股票$/.test(asked[0].name))) main.querySelector('.ttl')?.after(el('p', { class: 'means asked' }, el('span', {}, '你要的'), list ? `「${part.name}」是这张表里的一部分，下面就是，先按「${col}」排` : `「${asked[0].name}」就是下面「${col}」那一列`))
  if (at?.d && meta.shape.date) at = { ...at, d: normalizeDate(meta.shape.date_kind, at.d) ?? at.d }
  const trial = new Trial(db, meta, sample, index)
  // 地址里写着看哪一天、看哪一只的，取数台也照着取
  if (at?.k && meta.shape.code) trial.q = defaults(meta, at.k)
  else if (at?.d && trial.last && at.d <= trial.last && at.d >= trial.first && ['panel', 'report'].includes(e.kind)) Object.assign(trial.q, { start: at.d, end: at.d })
  // 要的是一张名单的一部分（涨停股票）：取数台只留这一部分
  if (part) { Object.assign(trial, { only: part.only, part: part.only, onlyName: part.name }); trial.q = { start: at?.d || trial.last, end: at?.d || trial.last, codes: [] } }
  const parts = trial.mount(), plot = e.kind !== 'snapshot' && !!e.rows   // 快照没有时间维度、没数据的表没有点：不留图表区
  const sw = meta.failover?.from ? meta.failover : null, banner = []
  if (meta.failover) banner.push(el('div', { class: 'note hot', role: 'note' }, icon('warn'), el('span', {}, meta.failover.notice ?? '换源中')))
  if (e.stage !== '正式' && e.rows) main.querySelector('.usable')?.append(el('span', {}, `${e.stage}的数：${stageText(listed(index, e))}。`))
  if (e.layer === '贴源层' && e.source_id !== 'tushare' && meta.catalog.why_not_tushare) main.querySelector('.usable')?.append(el('span', {}, `数来自${e.source}。为什么不用 tushare：${meta.catalog.why_not_tushare.replace(/。$/, '')}。`))
  // 点了某一行的「看它这几天的走势」：取数台换成这个代码再跑一次，图上画这一列
  const onPick = plot && !sw ? async (code, f) => {
    lay()
    trial.only = trial.part = null
    trial.q = defaults(meta, code)
    Object.assign(trial.chartState, { code: String(code), field: f ?? trial.chartState.field, kline: false })
    trial.lean()
    trial.fillInputs()
    document.getElementById('s-chart')?.scrollIntoView({ block: 'start' })
    await trial.run()
    document.getElementById('s-chart-h')?.focus({ preventScroll: true })
  } : null
  const kin = state.items.filter(c => c.table === id)
  Object.assign(trial, { nameOf: state.nameOf, theme, newest: kin.find(c => c.newest)?.newest ?? null, known: f => kin.find(c => c.field === f && c.all) ?? null, roster: () => state.market.roster().then(x => x.at, () => null) })
  // 下半页等上面那张表画出来再放：几十列的表，下半页排一次版要半秒，一起放表就晚半秒出来。表读得慢、没有行，就不等
  let laid = false
  const lay = () => { if (laid || !alive()) return; laid = true; hold.append(...below()) }
  // 上面那张表读好了，图上画的就是正在看的那一列；读不到时照默认条件跑
  let begun = false
  const begin = async (f, gone) => {
    if (!alive()) return
    // 地址里那一天没有数，上面换成了最近一天，取数台跟着换。上面读得慢、取数台已经先跑起来的（下面那个 4 秒），换了再取一次；人正在改条件就不动
    const moved = gone && trial.q.start === gone && trial.q.end === gone && !(begun && trial.form.contains(document.activeElement))
    if (moved) { Object.assign(trial.q, { start: trial.last, end: trial.last }); trial.fillInputs(); trial.renderSnippets() }   // 大表不自动取，代码得自己跟着换
    if (begun) return void (moved && trial.autoRun())
    begun = true
    if (!document.hidden) await nextFrame()   // 先让上面那张表露面；在后台标签页里打开的没有「露面」，直接往下做
    if (!alive()) return
    lay()
    if (f && trial.business.includes(f)) trial.chartState.field = f
    if (at?.v !== 'k') return trial.autoRun()
    // 从「看 K 线」点进来的：图直接画成 K 线，停在图那里
    trial.chartState.kline = true
    document.getElementById('s-chart')?.scrollIntoView({ block: 'start' })
    await trial.autoRun()
    if (alive()) document.getElementById('s-chart-h')?.focus({ preventScroll: true })
  }
  const below = () => [
    // 取数台。页面里的先后（也是窄屏和键盘走的顺序）：条件、结果、图、写法；宽屏用网格把图和结果放左边、条件和写法放右边
    el('div', { class: `desk brief${plot ? '' : ' noplot'}` },
      section('s-trial', '取一段，拿去用', parts.form),
      parts.out,
      plot ? section('s-chart', '走势', parts.chart) : null,
      parts.snips),
    section('s-fields', `每一列是什么、怎么来的（${num(meta.fields.length)} 列）`, ...fieldTable(meta, sample, field).filter(Boolean)),
    section('s-src', '关于这张表', el('div', { class: 'cols-eq' }, el('div', {}, about(meta, index), checkBlock(meta)), sourceBlock(meta, index)))]
  const sheet = hasRows && !sw ? createSheet(state, meta, field, { onPick, onReady: begin, onEmpty: lay, alive, at }) : null
  hold.replaceChildren(...banner,
    sheet ? el('section', { class: 'duo', 'aria-label': '最新一期' }, sheet.root, sheet.card)
      : sw ? '' : el('div', { class: 'void' }, el('p', { class: 'none' }, '现在取不到'), el('p', { class: 'why-1' }, '这张表已经登记，数据还没有下载。下面写着等有了数据以后会有哪些列，代码也可以先复制。')))
  if (!sheet) { lay(); begin(field) } else setTimeout(lay, 1500)
  if (sheet) setTimeout(() => begin(field ?? sheet.focus), 4000)   // 上面那张表读得太慢、没读到：不等它了，画的还是它要看的那一列，不因为快慢换成别的列
  current = { chart: parts.chart, trial }
}
