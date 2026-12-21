// 数据目录（首页）：左边分类树（照 tushare 文档目录），右边数据集列表；搜索中文名、接口名、字段名和字段含义；
// 按来源、频率、校验结果、「只看有数据的」筛选。筛选条件写在地址里（#/?q=…），链接发出去照样打开。
import { el, icon, levelPill, rolePill, LEVELS, num, day, tip, keepFocus, nextFrame } from '../ui.js'
import { ruler } from '../ruler.js'

// 191 行一次画完，建节点加排版约 0.6 秒（S5 实测，Linux 上的 Chromium），首屏晚出来。
// 改为先画前 FIRST 行（1440×900 一屏约 12 行），以后每帧补 BATCH 行；补完之前表格标 aria-busy="true"。
// 每帧只补一小批：这台机器上一行的样式加排版要 2 到 3 毫秒（S5 实测），一批 8 行这一帧约 30 毫秒，
// 补行期间点别的不用久等。目录表的列宽是固定的（app.css），后补的行不会挤动已经画好的行。
const FIRST = 14
const BATCH = 8
let generation = 0   // 每换一次列表加一：条件改了或换了页，还没补完的旧批次作废

function more(gen, tbody, index, rest) {
  const step = () => {
    if (gen !== generation || !tbody.isConnected) return
    tbody.append(...rest.splice(0, BATCH).map(r => row(index, r)))
    if (rest.length) nextFrame().then(step)
    else tbody.closest('table')?.removeAttribute('aria-busy')
  }
  nextFrame().then(step)   // 先让已画的这一帧出来
}

const ROLE_FILTERS = [['', '全部来源'], ['tushare', 'tushare'], ['替代源', '替代源'], ['用户上传', '用户上传'], ['备用源', '备用源']]
const LEVEL_FILTERS = [['', '全部结果'], ['OK', '通过'], ['WARN', '提醒'], ['FAIL', '失败'], ['未下载', '没有数据']]

export function params(query) {
  const p = new URLSearchParams(query)
  return { q: p.get('q') ?? '', g: p.get('g') ?? '', role: p.get('role') ?? '', freq: p.get('freq') ?? '',
    level: p.get('level') ?? '', data: p.get('data') === '1' }
}

function toQuery(f) {
  const p = new URLSearchParams()
  for (const [k, v] of Object.entries(f)) {
    if (k === 'data' ? v : v) p.set(k, k === 'data' ? '1' : v)
  }
  const s = p.toString()
  return s ? `#/?${s}` : '#/'
}

/** 搜索：空格分开的每个词都要在中文名、编号、分类、字段名或字段含义里出现（不分大小写）。 */
export function matcher(index, q) {
  const words = q.trim().toLowerCase().split(/\s+/).filter(Boolean)
  if (!words.length) return () => ({ ok: true, via: [] })
  return t => {
    const own = [t.name, t.id, ...(t.group ?? [])].join(' ').toLowerCase()
    const fields = index.fields[t.id] ?? []
    const via = []
    for (const w of words) {
      if (own.includes(w)) continue
      const hit = fields.find(([f, m]) => f.toLowerCase().includes(w) || (m ?? '').toLowerCase().includes(w))
      if (!hit) return { ok: false, via: [] }
      if (!via.some(v => v[0] === hit[0])) via.push(hit)
    }
    return { ok: true, via }
  }
}

function roleOf(t) {
  return t.source_id === 'tushare' ? 'tushare' : t.role
}

function inGroup(t, g) {
  if (!g) return true
  const path = (t.group ?? []).join('/')
  return path === g || path.startsWith(g + '/')
}

export function filtered(index, f) {
  const match = matcher(index, f.q)
  const out = []
  for (const t of index.tables) {
    if (!inGroup(t, f.g)) continue
    if (f.role && roleOf(t) !== f.role) continue
    if (f.freq && t.freq !== f.freq) continue
    if (f.level && t.check !== f.level) continue
    if (f.data && !t.rows) continue
    const m = match(t)
    if (m.ok) out.push({ t, via: m.via })
  }
  return out
}

/** 分类树。go(改动) 按当时的筛选条件合上改动再换列表（树只在换分类时重画，别的条件改了只改链接地址）。 */
function tree(index, f, go) {
  const list = el('ul', { class: 'tree', role: 'list' })
  const all = el('li', {}, el('a', { href: toQuery({ ...f, g: '' }), class: 'node', 'data-focus': 'g:', 'aria-current': f.g ? false : 'true' },
    el('span', {}, '全部'), el('span', { class: 'cnt' }, num(index.tables.length))))
  list.append(all)
  const walk = (nodes, prefix, depth) => nodes.map(n => {
    const path = prefix ? `${prefix}/${n.name}` : n.name
    const open = f.g === path || f.g.startsWith(path + '/')
    const link = el('a', { href: toQuery({ ...f, g: path }), class: `node d${depth}`, 'data-focus': `g:${path}`, 'aria-current': f.g === path ? 'true' : false },
      el('span', {}, n.name), el('span', { class: 'cnt' }, num(n.count)))
    const li = el('li', {}, link)
    if (n.children?.length && (depth === 0 ? open || !f.g : open)) {
      li.append(el('ul', { role: 'list' }, walk(n.children, path, depth + 1)))
    }
    return li
  })
  list.append(...walk(index.tree, '', 0))
  // 窄屏：分类树换成下拉框
  const select = el('select', { id: 'f-group', class: 'tree-select', 'aria-label': '分类', onchange: e => go({ g: e.target.value }) },
    el('option', { value: '' }, `全部分类（${index.tables.length}）`))
  const opts = (nodes, prefix, depth) => {
    for (const n of nodes) {
      const path = prefix ? `${prefix}/${n.name}` : n.name
      select.append(el('option', { value: path, selected: f.g === path }, `${'　'.repeat(depth)}${n.name}（${n.count}）`))
      if (n.children?.length) opts(n.children, path, depth + 1)
    }
  }
  opts(index.tree, '', 0)
  return el('nav', { class: 'cat-tree', 'aria-label': '分类' }, list, select)
}

/** 校验结果四格；setQuad 按筛选条件改「选中」和链接地址（格子本身不换，焦点不丢）。 */
function quad(index) {
  const s = index.summary
  const cells = {}
  const cell = (level, n) => {
    const l = LEVELS[level]
    cells[level] = el('a', { id: `q-${level}`, class: `q-cell ${l.cls}${level === 'FAIL' && n > 0 ? ' is-hot' : ''}` },
      el('span', { class: 'q-k' }, icon(l.icon), l.label), el('span', { class: 'q-v' }, num(n ?? 0)))
    return cells[level]
  }
  const box = el('div', { class: 'quad', role: 'group', 'aria-label': '校验结果（点一格筛选）' },
    cell('OK', s.levels.OK), cell('WARN', s.levels.WARN), cell('FAIL', s.levels.FAIL), cell('未下载', s.levels['未下载']))
  return { box, cells }
}

function setQuad(cells, f) {
  for (const [level, a] of Object.entries(cells)) {
    const on = f.level === level
    a.classList.toggle('on', on)
    a.href = toQuery({ ...f, level: on ? '' : level })
    if (on) a.setAttribute('aria-current', 'true')
    else a.removeAttribute('aria-current')
  }
}

function row(index, { t, via }) {
  const end = index.summary.data_end
  const href = `#/t/${encodeURIComponent(t.id)}`
  const name = el('td', { class: 'c-name' },
    el('a', { href, class: 'tname' }, t.name ?? t.id),
    el('span', { class: 'tid' }, t.id),
    via.length ? el('span', { class: 'via' }, '字段 ', via.slice(0, 3).map(([f, m], i) =>
      el('span', {}, i ? ' · ' : '', el('code', {}, f), m ? ` ${m}` : ''))) : null,
    t.why ? el('span', { class: 'why', title: t.why }, t.why) : null,
    // 手机上覆盖、数据截至、频率三列收起，截止日和频率并到这一格（桌面上不显示）
    el('span', { class: 'm-meta' }, t.kind === 'snapshot' ? '整表快照' : t.last ? `截至 ${day(t.last)}` : '没有数据', t.freq ? ` · ${t.freq}` : ''))
  const span = t.kind === 'snapshot'
    ? el('span', { class: 'muted nowrap' }, '整表快照')
    : el('div', { class: 'cov' }, ruler({ start: t.start, first: t.first, last: t.last, end }),
      t.first ? el('span', { class: 'cov-t' }, `${day(t.first)} 起`) : null)   // 没有数据的行：校验列已写「没有数据」，这里不重复
  const tr = el('tr', { class: t.check === 'FAIL' ? 'is-fail' : '' },
    name,
    el('td', { class: 'c-src' }, rolePill(t)),
    el('td', { class: 'c-freq' }, t.freq ?? '—'),
    el('td', { class: 'c-cov' }, span),
    el('td', { class: 'c-end num' }, t.kind === 'snapshot' ? '—' : day(t.last)),
    el('td', { class: 'c-rows num' }, t.rows ? num(t.rows) : '—'),
    el('td', { class: 'c-chk' }, levelPill(t.check, t.freq)))
  tr.addEventListener('click', e => {
    if (e.target.closest('a, button')) return
    location.hash = href
  })
  return tr
}

function emptyList(f) {
  return el('div', { class: 'empty' }, el('p', {}, `没有符合条件的数据集。`),
    el('p', { class: 'muted' }, f.q ? `「${f.q}」没有出现在任何表名、接口名或字段里。可以换个说法，例如「收盘价」「close」「市盈率」。` : '放宽筛选条件试试。'),
    el('a', { class: 'btn', href: '#/' }, '清除全部条件'))
}

// 页面上现在这份目录。改筛选条件时原地更新（换列表、计数、选中的格子和分类），不整页重画：
// 整页重画在这台机器上要 100 多毫秒，再加上换下来的焦点放回去时的强制排版，一次下拉要 200 多毫秒才有反应（S5 实测）。
let view = null

export function renderCatalog(main, index, query) {
  const f = params(query)
  if (view && view.main === main && view.index === index && view.root.isConnected) return update(view, f)
  view = build(main, index, f)
}

/**
 * 换条件：下一帧再换列表。这一帧先把改好的下拉框、勾选框、按下的链接画出来，换列表的活不算进这次操作的响应；
 * 一帧里改了几次只按最后一次换。返回的 Promise 在换完后兑现（keepFocus 等它把焦点放回去）。
 */
function update(v, f) {
  v.next = f
  v.wait ??= nextFrame().then(() => {
    const n = v.next
    v.wait = v.next = null
    if (n && v.root.isConnected) apply(v, n)
  })
  return v.wait
}

function build(main, index, f) {
  const v = { main, index, f, next: null, wait: null, selects: {}, tbody: null }
  const go = patch => {
    const next = { ...(v.next ?? v.f), ...patch }
    history.replaceState(null, '', toQuery(next))
    // 分类下拉在分类树里，换分类时树会重画：焦点放回同一个控件
    keepFocus(main, () => update(v, next), '#q')
  }
  v.go = go
  const s = index.summary
  const freqs = [...new Set(index.tables.map(t => t.freq).filter(Boolean))]

  v.search = el('input', { type: 'search', id: 'q', name: 'q', value: f.q, placeholder: '中文名、接口名、字段，如「市盈率」',
    autocomplete: 'off', spellcheck: 'false' })
  let timer
  v.search.addEventListener('input', () => {
    clearTimeout(timer)
    timer = setTimeout(() => go({ q: v.search.value }), 200)
  })
  const select = (id, label, options, key) => {
    v.selects[key] = el('select', { id, name: key, onchange: e => go({ [key]: e.target.value }) },
      options.map(([val, text]) => el('option', { value: val, selected: val === f[key] }, text)))
    return el('label', { class: 'fld' }, el('span', { class: 'sr' }, label), v.selects[key])
  }
  v.data = el('input', { type: 'checkbox', id: 'f-data', name: 'data', checked: f.data, onchange: e => go({ data: e.target.checked }) })
  v.count = el('span', { class: 'count', 'aria-live': 'polite' })
  v.clear = el('a', { class: 'btn ghost sm', href: '#/' }, '清除条件')
  v.toolbar = el('div', { class: 'toolbar' },
    el('label', { class: 'fld search', for: 'q' }, icon('search'), el('span', { class: 'sr' }, '搜索'), v.search),
    select('f-role', '来源', ROLE_FILTERS, 'role'),
    select('f-freq', '频率', [['', '全部频率'], ...freqs.map(x => [x, x])], 'freq'),
    select('f-level', '校验结果', LEVEL_FILTERS, 'level'),
    el('label', { class: 'chk' }, v.data, '只看有数据的'),
    v.count)
  v.table = el('table', { class: 'grid cat' },
    el('caption', { class: 'sr' }, '数据集列表'),
    el('thead', {}, el('tr', {},
      el('th', { scope: 'col' }, '数据集'), el('th', { scope: 'col' }, '来源'), el('th', { scope: 'col' }, '频率'),
      el('th', { scope: 'col' }, '覆盖 ', ...tip('轨道从来源能回溯到的那天画到数据截止日；亮的一段是库里现有的数据，其余是还没下载的历史（一周试跑只下了最近一周）。', '覆盖怎么看')),
      el('th', { scope: 'col', class: 'num' }, '数据截至'), el('th', { scope: 'col', class: 'num' }, '行数'),
      el('th', { scope: 'col' }, '校验'))))
  v.tw = el('div', { class: 'tw' }, v.table)
  v.list = v.tw
  const q = quad(index)
  v.cells = q.cells
  setQuad(v.cells, f)
  v.tree = tree(index, f, go)
  v.root = el('div', { class: 'cat-body' },
    v.tree,
    el('section', { class: 'cat-list', 'aria-labelledby': 'cat-h' },
      el('h2', { id: 'cat-h', class: 'sr' }, '数据集'),
      v.toolbar,
      v.list))
  fill(v, f)
  main.replaceChildren(
    el('header', { class: 'vh' },
      el('h1', { tabindex: '-1' }, '数据目录'),
      el('p', { class: 'vq' }, '库里有哪些数据，哪些能用？'),
      el('div', { class: 'facts' },
        el('span', {}, el('b', { class: 'num' }, num(s.tables)), ' 张表'),
        el('span', {}, '有数据 ', el('b', { class: 'num' }, num(s.with_data))),
        el('span', {}, '数据截至 ', el('b', { class: 'num' }, day(s.data_end))),
        el('span', { class: 'tag-q' }, '一周试跑'))),
    // 换源中的表（计划 3.3：总览页有全局提示）；每张表一句，与详情页、取数结果里的提示相同
    ...(s.failover ?? []).map(n => el('div', { class: 'note hot', role: 'note' }, icon('warn'), el('span', {}, n))),
    q.box,
    v.root)
  return v
}

/** 按新条件改页面：选中的格子、分类树、工具条上的控件、计数、列表。 */
function apply(v, f) {
  const old = v.f
  v.f = f
  setQuad(v.cells, f)
  // 分类树：换了分类要重画（展开的枝不一样）；没换只改链接地址（地址里带着其余条件）
  if (old.g !== f.g) {
    const t = tree(v.index, f, v.go)
    v.tree.replaceWith(t)
    v.tree = t
  } else {
    for (const a of v.tree.querySelectorAll('a.node')) a.href = toQuery({ ...f, g: a.dataset.focus.slice(2) })
  }
  // 条件从地址来（点了链接）时，工具条上的控件跟着改；正在打字的搜索框不动
  if (v.search.value !== f.q && document.activeElement !== v.search) v.search.value = f.q
  for (const [key, s] of Object.entries(v.selects)) if (s.value !== f[key]) s.value = f[key]
  v.data.checked = f.data
  fill(v, f)
}

/** 计数、「清除条件」和列表（先画 FIRST 行，其余分批补）。 */
function fill(v, f) {
  const rows = filtered(v.index, f)
  const gen = ++generation
  v.count.textContent = `${num(rows.length)} 张`
  const active = f.q || f.g || f.role || f.freq || f.level || f.data
  if (active && !v.clear.isConnected) v.toolbar.append(v.clear)
  else if (!active) v.clear.remove()   // 焦点在它上面时跟着丢，keepFocus 把焦点给搜索框
  let list = v.tw
  if (rows.length) {
    const tbody = el('tbody', {}, rows.slice(0, FIRST).map(r => row(v.index, r)))
    if (v.tbody) v.tbody.replaceWith(tbody)
    else v.table.append(tbody)
    v.tbody = tbody
    if (rows.length > FIRST) v.table.setAttribute('aria-busy', 'true')
    else v.table.removeAttribute('aria-busy')
    if (rows.length > FIRST) more(gen, tbody, v.index, rows.slice(FIRST))
  } else {
    list = emptyList(f)
  }
  if (list !== v.list) {
    v.list.replaceWith(list)
    v.list = list
  }
}
