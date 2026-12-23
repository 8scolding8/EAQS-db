// 数据质量：一张表一行，数据到哪天、最近一次去来源取是什么时候、最近一次检查结果怎样。
// 点开一行看查了哪几项、有问题的后果和办法、最近几次去取。每一次更新的图、来源改过的旧数、没有数据的原因收在最下面。
import { el, svg as sv, icon, statePill, num, utc, secs, day, failure, download, announce, nextFrame } from '../ui.js'
import { verdict, STATE_HINTS, span, FREQ } from '../model.js'
import { toCSV } from '../eaqs-data.js'
import { marked, fade } from '../pieces.js'
import { tableHref } from '../state.js'
import { SHORT } from './tables.js'
import { PICKS, read, write, choose, lately, sheet, dateText, dueText, timeText, skipText, movedText, checkText } from '../track.js'

const link = (index, id, cls) => el('a', { href: tableHref(id), class: cls }, index.tables.find(t => t.id === id)?.name ?? id)
const md = d => day(d).slice(5)
const can = t => SHORT[verdict(t).can]

const JOBS = { update: '更新', backfill: '补数', ingest: '文件入库' }

/**
 * 每次作业一列：上面的点是作业的截止日，下面三行是耗时、调用、改了几处旧数。三种作业三种点：更新实心、补数空心、文件入库小方块；没成的画叉。
 * 台阶线只由更新推着往上走：补数是回头补旧日子，不代表整个库推进到哪天；文件入库只动一张表，没有截止日，画在最下面一道。
 */
function progress(index) {
  const runs = index.runs ?? []
  if (!runs.length) return el('p', { class: 'muted' }, '还没有更新记录。')
  const file = r => r.command === 'ingest', dated = runs.some(r => !file(r)) ? runs.filter(r => !file(r)) : runs
  const ends = [...new Set(dated.map(r => r.end))].sort()
  const a = span(ends[0])[0], z = span(ends.at(-1))[0]
  const H = 168, top = 22, bottom = 26, y = d => H - bottom - (z > a ? (span(d)[0] - a) / (z - a) : 1) * (H - top - bottom)
  const at = r => (file(r) ? H - 7 : y(r.end)), tell = r => `${JOBS[r.command] ?? '更新'}${r.ok === false ? `没成${r.fails?.length ? `：${r.fails.join('、')}` : ''}` : file(r) ? '，只动一张表' : `，截止日 ${day(r.end)}`}`
  const n = runs.length, W = 1000, cw = W / n, x = i => (i + .5) * cw
  const svg = sv('svg', { viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: 'none', class: 'pg-svg', 'aria-hidden': 'true' })
  // 纵轴只写放得下的几天：首尾一定写，中间的彼此至少隔 20 像素
  const shown = ends.filter((e, i) => i === 0 || i === ends.length - 1)
  for (const e of ends.slice(1, -1).reverse()) if (shown.every(q => Math.abs(y(q) - y(e)) >= 20)) shown.push(e)
  for (const e of shown) sv('line', { x1: 0, x2: W, y1: y(e), y2: y(e), class: 'p-rule' }, svg)
  let best = null, d = ''
  runs.forEach((r, i) => {
    if (r.ok !== false && (r.command ?? 'update') === 'update' && (best === null || r.end > best)) best = r.end
    if (best) d += `${d ? 'L' : 'M'}${x(i) - (d ? cw / 2 : 0)} ${y(best)}L${x(i) + (i < n - 1 ? cw / 2 : 0)} ${y(best)}`
  })
  sv('path', { d, class: 'pg-step' }, svg)
  const top3 = k => Math.max(1, ...runs.map(r => Number(r[k] ?? 0)))
  const ms = top3('secs'), mc = top3('calls'), mr = top3('old')
  const bar = (v, max, text) => el('td', {}, el('i', { class: 'pg-bar', style: `height:${v ? Math.max(1.5, v / max * 28).toFixed(1) : 0}px` }), el('span', {}, text))
  const short = s => (s >= 60 ? `${Math.round(s / 60)} 分` : `${Math.round(s)} 秒`)
  // 手机上放不下，先露出最近的几次；一屏正好放整数列，最左那列不被切一半
  const wrap = el('div', { class: 'tw late' })
  requestAnimationFrame(() => {
    const room = wrap.clientWidth - 52, each = 54
    if (room > 0 && room < n * each) wrap.style.setProperty('--pg-w', `${room / Math.max(1, Math.floor(room / each)) * n}px`)
    wrap.scrollLeft = wrap.scrollWidth
  })
  wrap.append(el('div', { class: 'pg' },
    el('div', { class: 'pg-y', 'aria-hidden': 'true' }, shown.map(e => el('span', { style: `top:${(y(e) / H * 100).toFixed(1)}%` }, md(e)))),
    el('div', { class: 'pg-plot' }, svg,
      runs.map((r, i) => el('span', { class: `pg-dot ${r.command ?? 'update'}${r.ok === false ? ' bad' : ''}`, style: `left:${(x(i) / W * 100).toFixed(2)}%;top:${(at(r) / H * 100).toFixed(1)}%`,
        title: `${utc(r.utc)}　${tell(r)}` }, r.ok === false ? icon('fail') : null))),
    el('table', { class: 'pg-t' }, el('caption', { class: 'sr' }, '每次更新：时间、结果、截止日、耗时、调用、改了几处旧数'),
      el('colgroup', {}, el('col', { style: 'width:52px' }), runs.map(() => el('col', {}))),
      el('tbody', {},
        el('tr', { class: 'when' }, el('th', { scope: 'row' }, 'UTC'), runs.map((r, i) => el('td', { title: utc(r.utc) }, i === 0 || runs[i - 1].utc.slice(0, 10) !== r.utc.slice(0, 10) ? el('b', {}, r.utc.slice(5, 10)) : null, el('span', {}, r.utc.slice(11, 16))))),
        el('tr', { class: 'sr' }, el('th', { scope: 'row' }, '结果'), runs.map(r => el('td', {}, tell(r)))),
        el('tr', { class: 'bars' }, el('th', { scope: 'row' }, '耗时'), runs.map(r => bar(r.secs, ms, short(r.secs)))),
        el('tr', { class: 'bars' }, el('th', { scope: 'row' }, '调用'), runs.map(r => bar(r.calls, mc, num(r.calls)))),
        el('tr', { class: 'bars' }, el('th', { scope: 'row' }, '改旧数'), runs.map(r => bar(r.old, mr, num(r.old))))))))
  return wrap
}
const tally = runs => Object.entries(JOBS).map(([k, label]) => {
  const list = runs.filter(r => (r.command ?? 'update') === k), bad = list.filter(r => r.ok === false).length
  return list.length ? el('span', { class: `job ${k}` }, el('i', { 'aria-hidden': 'true' }), `${label} ${num(list.length)} 次${bad ? `，没成 ${num(bad)}` : ''}`) : null
})

// ---------------------------------------------------------------- 一张表一行

/** [键, 表头, 窄屏上写在数前面的短名]。宽度在 quality.css 的 --cols，按这个先后。 */
const COLS = [['name', '名字'], ['can', '能不能用'], ['last', '数据到'], ['due', '该到'], ['asked', '最近去取', 'UTC'], ['check', '最近检查', 'UTC'], ['freq', '多久更新一次']]
/** 窄屏没有表头，换成一个下拉。 */
const ORDERS = [['', '', '要小心的在前'], ['last', '', '数据旧的在前'], ['last', '1', '数据新的在前'], ['asked', '', '最久没去取的在前'], ['asked', '1', '刚取过的在前'], ['due', '', '该到的日子早的在前'], ['check', '', '检查查出问题的在前'], ['freq', '', '更新勤的在前'], ['name', '', '按名字']]

const FIRST = 20
const bits = list => list.map((x, i) => el('span', { class: 'dq-bit' }, x, i < list.length - 1 ? '，' : ''))

/** 一行。建一次一直用：排序、筛选只挪位置。 */
function line(t, state, year, checked) {
  const { index, finder } = state, brief = s => (s.startsWith(year) ? s.slice(5) : s), id = `dq-${t.id}`
  const button = el('button', { type: 'button', class: 'dq-open', 'aria-expanded': 'false', 'aria-describedby': `${id}-can ${id}-last ${id}-asked` })
  const via = el('span', { class: 'dq-via', hidden: true })
  const cell = (cls, name, ...kids) => el('td', { class: `dq-${cls}`, role: 'cell', 'data-l': name }, ...kids)
  const when = stamp => [el('time', { datetime: stamp, title: utc(stamp) }, brief(timeText(stamp)), stamp.length > 10 ? el('span', { class: 'dq-z' }, ' UTC') : null)]
  const told = !t.asked ? [t.rows ? '没有记录' : '还没去取过'] : [...(t.via && t.via !== '来源' ? [t.via] : []), ...movedText(t)]
  if (t.skip && t.asked) told.push(skipText(t))
  const v = verdict(t)
  const tr = el('tr', { role: 'row', class: 'dq-row', 'data-id': t.id },
    el('th', { scope: 'row', role: 'rowheader', class: 'dq-name' }, button, el('span', { class: 'dq-sub' }, finder.themesOf(t.id).join('、')), via),
    cell('can', '', el('span', { class: `can ${v.can}`, id: `${id}-can` }, SHORT[v.can])),
    cell('last', '数据到', el('span', { id: `${id}-last` }, el('span', { class: 'sr' }, '数据到 '), !t.rows ? '—' : t.last ? dateText(t.last) : '名单，不分日期')),
    cell('due', '该到', t.due ? dueText(t) : el('span', { class: 'dq-dim' }, t.rows ? '说不准' : '—'), t.late ? el('b', { class: 'dq-late' }, icon('warn'), '还没到') : null),
    cell('asked', '去取', el('span', { id: `${id}-asked` }, el('span', { class: 'sr' }, '最近去取 '), t.asked ? when(t.asked) : null, el('span', { class: 'dq-say' }, bits(told)))),
    cell('check', '检查', t.rows && checked ? when(checked) : null, el('span', { class: 'dq-say' }, bits(checkText(t).split('，')))),
    cell('freq', '', FREQ[t.freq] ?? t.freq ?? '—'))
  const row = { t, tr, button, via, more: null, found: null }
  name(row, null)
  return row
}
/** 名字和搜到的数：搜的字涂上荧光笔。 */
function name(row, found) {
  const words = found?.words ?? [], got = found?.via.get(row.t.id) ?? []
  row.button.replaceChildren(...marked(row.t.name, words))
  row.via.hidden = !got.length
  row.via.replaceChildren(...(got.length ? ['里面有：', ...got.slice(0, 3).flatMap((x, i) => [i ? '、' : '', ...marked(x, words)]), got.length > 3 ? ` 等 ${num(got.length)} 个数` : ''] : []))
}

// ---------------------------------------------------------------- 点开一行

const RESULT = { bad: ['有问题', 'warn'], unsure: ['没法判', 'info'], ok: ['没发现问题', 'ok'], na: ['不适用', 'todo'] }
const RANK = Object.keys(RESULT)

function detail(t, index, d) {
  const track = d.track ?? {}, checks = [...(track.checks ?? [])].sort((a, b) => RANK.indexOf(a.result) - RANK.indexOf(b.result)), visits = track.visits ?? []
  const v = verdict(t), days = lately(t, index), most = Math.max(1, ...days.map(x => x.n)), cell = x => (x === null || x === undefined ? '没记' : num(x))
  const says = v.list.filter(x => x.say)
  return [
    says.length ? el('section', { class: 'dq-care' }, el('h3', {}, t.rows ? '用之前要知道' : '为什么没有数据'), says.map(x => el('dl', {}, el('div', {}, el('dt', {}, t.rows ? '后果' : '原因'), el('dd', {}, x.say)), x.fix ? el('div', {}, el('dt', {}, '怎么办'), el('dd', {}, x.fix)) : null))) : null,
    days.length ? el('section', { class: 'dq-days' }, el('h3', {}, '最近 14 天，每天有多少行'),
      el('ol', {}, days.map(x => el('li', { class: `is-${x.is}` }, el('i', { 'aria-hidden': 'true' }, x.n ? el('b', { style: `height:${Math.max(6, x.n / most * 100).toFixed(1)}%` }) : null), el('time', {}, md(x.d)), el('span', {}, x.n ? [num(x.n), el('span', { class: 'sr' }, ' 行')] : x.say))))) : null,
    checks.length ? el('section', { class: 'dq-checks' }, el('h3', {}, '查了哪几项'),
      el('ul', {}, checks.map(c => { const [word, sign] = RESULT[c.result] ?? RESULT.unsure
        return el('li', { class: `is-${c.result}` }, el('b', {}, icon(sign), word), el('span', {}, c.name, c.say ? el('small', {}, c.say) : null)) }))) : t.rows ? el('section', { class: 'dq-checks' }, el('h3', {}, '查了哪几项'), el('p', { class: 'muted' }, '没有逐项的记录。')) : null,
    el('section', { class: 'dq-visits' }, el('h3', {}, '最近几次去取'),
      visits.length ? el('table', {}, el('caption', { class: 'sr' }, `${t.name}最近几次去取`),
        el('thead', {}, el('tr', {}, ['时间（UTC）', '结果', '加了几行', '改了几处', '撤掉几行'].map((x, i) => el('th', { scope: 'col', class: i > 1 ? 'num' : null }, x)))),
        el('tbody', {}, visits.map(x => el('tr', {}, el('td', {}, timeText(x.utc)), el('td', {}, x.got, x.stored ? el('small', {}, `${timeText(x.stored)} 入库`) : null), [x.add, x.edit, x.drop].map(k => el('td', { class: 'num' }, cell(k))))))) : el('p', { class: 'muted' }, '没有记录。'),
      t.skip ? el('p', {}, `${t.skip}。`) : null,
      t.rows ? el('p', {}, t.changed ? `库里的内容最近一次有变化：${utc(t.changed)}。` : '', t.revised ? `来源改过或撤回的旧数一共 ${num(t.revised)} 处。` : '来源还没有改过旧数。') : null),
    el('p', { class: 'dq-go' }, el('a', { class: 'btn', href: tableHref(t.id) }, t.rows ? '看这张表的数' : '看这张表的说明', icon('right')))]
}

// ---------------------------------------------------------------- 最下面折起来的

function rest(index) {
  const empty = index.tables.filter(t => !t.rows), todo = empty.filter(t => t.availability === '未下载'), blank = empty.filter(t => t.availability !== '未下载')
  const revised = index.tables.filter(t => t.revised).sort((a, b) => b.revised - a.revised), top = revised[0]?.revised ?? 1
  const from = day((index.runs ?? [])[0]?.utc?.slice(0, 10).replace(/-/g, '') ?? '').slice(5)
  const names = list => el('p', { class: 'names' }, list.map((t, i) => [i ? '、' : '', link(index, t.id)]))
  return [
    el('section', { class: 'blk', 'aria-labelledby': 'q-runs' }, el('h2', { id: 'q-runs' }, '每一次更新', el('small', {}, tally(index.runs ?? []))), progress(index)),
    revised.length ? el('section', { class: 'blk', 'aria-labelledby': 'q-rev' }, el('h2', { id: 'q-rev' }, '来源改过旧数的表', el('small', {}, `${num(revised.length)} 张，从 ${from} 开始记`)),
      el('div', { class: 'tw' }, el('table', { class: 'grid revs' }, el('caption', { class: 'sr' }, '来源改过旧数的表，按改过的处数'),
        el('thead', { class: 'sr' }, el('tr', {}, el('th', { scope: 'col' }, '数据表'), el('th', { scope: 'col' }, '改过或撤回的旧数'))),
        el('tbody', {}, revised.map(t => el('tr', {}, el('td', {}, link(index, t.id, 'tname')),
          el('td', { class: 'w-w' }, el('i', { style: `width:calc((100% - 84px) * ${(t.revised / top).toFixed(4)})` }), el('span', {}, `${num(t.revised)} 处`)))))))) : null,
    empty.length ? el('section', { class: 'blk', 'aria-labelledby': 'q-none' }, el('h2', { id: 'q-none' }, '为什么有的表没有数据', el('small', {}, `${num(empty.length)} 张`)),
      el('div', { class: 'cols2' },
        el('div', {}, el('h3', {}, statePill('todo'), ` ${num(todo.length)} 张`), el('p', { class: 'muted' }, STATE_HINTS.todo), names(todo)),
        el('div', {}, el('h3', {}, statePill('void'), ` ${num(blank.length)} 张`), el('p', { class: 'muted' }, STATE_HINTS.void), names(blank)))) : null].filter(Boolean)
}

// ---------------------------------------------------------------- 整页

/** 顶上：最近更新、最近检查、几张能用，一行说完；检查查不到什么收在下面一条里，标题就写着要点。数据到哪天写在右上角，这里不重复。 */
function summary(index) {
  const s = index.summary, u = s.last_update, c = s.last_check, has = index.tables.filter(t => t.rows), good = has.filter(t => t.check === 'OK'), part = good.filter(t => t.unsure?.length).length
  const kind = has.filter(t => t.check !== 'OK').map(t => verdict(t).can), care = kind.filter(x => ['fail', 'ask', 'part'].includes(x)).length, late = kind.filter(x => x === 'late').length, fine = kind.length - care
  return [
    el('h1', { class: 'ttl', tabindex: '-1' }, s.data_end ? '每张表更新到哪天，能不能用' : '还没有数据'),
    el('p', { class: 'say-1 dq-top' }, [
      u?.utc ? `最近更新 ${u.utc.slice(5, 10)}（UTC），${u.ok === false ? '没有成功' : '成功'}` : '还没有更新过',
      c?.utc ? `最近检查 ${c.utc.slice(5, 10)}（UTC）` : '还没有检查过',
      ...(c?.utc ? [el('b', {}, `${num(good.length)} 张没发现问题`), care ? el('b', {}, `${num(care)} 张有几处不能用`) : null, late ? `${num(late)} 张最近几天可能不全，要最新的先点开看` : null, fine - late ? `${num(fine - late)} 张有提醒，不影响用` : null] : [])].filter(Boolean).map(x => el('span', {}, x))),
    el('details', { class: 'disc dq-honest' }, el('summary', {}, `没发现问题，不等于全查过${s.data_end ? '；「该到」怎么算' : ''}`),
      el('p', {}, `检查是程序自动做的，没人逐条看过${part ? `。没发现问题的里面，${num(part)} 张有几项没法判，点开那一行能看到是哪几项` : ''}。${s.data_end ? `「该到」是按 ${md(c?.end ?? s.data_end)} 那天算的，不是按今天。` : ''}`))]
}
/** 整库出了事才有的几条：没更新成、来源混了。 */
function alarms(index) {
  const s = index.summary, p = s.purity ?? {}, fails = (s.last_update?.fails ?? []).map(x => (typeof x === 'string' ? x : x?.api)).filter(Boolean)
  const note = (...x) => el('div', { class: 'note bad', role: 'note' }, icon('fail'), el('span', {}, ...x))
  return [(p.unregistered ?? []).length ? note(`没登记过的来源：${p.unregistered.join('、')}`) : null,
    p.tushare_foreign_rows ? note(`tushare 的表里混进了别家的 ${num(p.tushare_foreign_rows)} 行，这几张表先不要用`) : null,
    fails.length ? note('没更新成的表：', fails.map((id, i) => [i ? '、' : '', link(index, id)])) : null].filter(Boolean)
}

export function renderQuality(main, state, query = '') {
  const { index, finder, db } = state, year = String(index.summary.data_end ?? '').slice(0, 4), checked = index.summary.last_check?.utc
  const lines = new Map()   // 表 → 那一行；没有数据的点开才建
  const lineOf = t => lines.get(t.id) ?? lines.set(t.id, line(t, state, year, checked)).get(t.id)
  let f = read(query), now = null, turn = 0

  // ---- 控件
  const input = el('input', { id: 'dq-q', type: 'text', inputmode: 'search', enterkeyhint: 'search', value: f.q, placeholder: '在这些表里找：表名、数的名字', 'aria-label': '在这些表里找：表名、数的名字', autocomplete: 'off', spellcheck: 'false' })
  let timer = 0
  input.addEventListener('input', e => { if (!e.isComposing) { clearTimeout(timer); timer = setTimeout(() => set({ q: input.value }), 120) } })
  input.addEventListener('compositionend', () => { clearTimeout(timer); set({ q: input.value }) })
  const theme = el('select', { id: 'dq-c', 'aria-label': '分类', onchange: e => set({ c: e.target.value }) }, el('option', { value: '' }, '全部分类'), finder.themes.map(c => el('option', { value: c.name }, c.name)))
  const order = el('select', { id: 'dq-by', class: 'dq-by', 'aria-label': '怎么排', onchange: e => { const [by, desc] = e.target.value.split('|'); set({ by, desc: !!desc }) } }, ORDERS.map(([by, desc, label]) => el('option', { value: `${by}|${desc}` }, label)))
  const picks = [['', '全部'], ...Object.entries(PICKS)].map(([k, label]) => ({ k, n: el('i'), label })).map(x => ({ ...x, b: el('button', { type: 'button', 'aria-pressed': 'false', onclick: () => set({ s: x.k }) }, x.label, x.n) }))
  const count = el('span', { class: 'sr', role: 'status' }), save = el('button', { type: 'button', class: 'btn', onclick: csv }, icon('download'), el('span', { class: 'lbl' }, '下载这张总表'))
  const heads = COLS.map(([k, label, unit]) => ({ k, th: el('th', { scope: 'col', role: 'columnheader', class: `dq-${k}` }, el('button', { type: 'button', onclick: () => set(f.by === k ? { desc: !f.desc } : { by: k, desc: false }) }, label, unit ? el('small', {}, ` ${unit}`) : null, icon('down', 'dq-dir'))) }))

  // ---- 表：有数据的、没有数据的那一行开关、没有数据的
  const body = el('tbody', { role: 'rowgroup', id: 'dq-rows' }), empties = el('tbody', { role: 'rowgroup', id: 'dq-none', class: 'dq-nones' })
  const opener = el('button', { type: 'button', 'aria-controls': 'dq-none', 'aria-expanded': 'false', onclick: () => set({ none: !f.none }) }), gate = el('tbody', { role: 'rowgroup' }, el('tr', { role: 'row' }, el('td', { role: 'cell', class: 'dq-gate' }, opener)))
  // 每行自己是一个网格，看不见的行浏览器先不排版（quality.css）：158 行一起排序、筛选才跟得上手。改了 display 以后表格的含义靠 role 写明
  const table = el('table', { class: 'dq', role: 'table' }, el('caption', { class: 'sr' }, '每张表的数据到哪天、最近去取、最近检查'),
    el('thead', { role: 'rowgroup' }, el('tr', { role: 'row', class: 'dq-head' }, heads.map(h => h.th))), body, gate, empties)
  table.addEventListener('click', e => {
    const tr = e.target.closest('.dq-row')
    if (!tr) return
    if (e.target.closest('.dq-open') || !String(getSelection())) toggle(lines.get(tr.dataset.id))
  })
  const blank = el('div', { class: 'empty', hidden: true }), hint = el('p', { class: 'dq-hint', hidden: true })
  const more = el('details', { class: 'disc dq-rest' }, el('summary', {}, '每一次更新、来源改过的旧数、没有数据的原因'))
  more.addEventListener('toggle', () => { if (more.open && more.childElementCount === 1) more.append(...rest(index)) })   // 图要量宽度，展开了才画

  main.replaceChildren(...summary(index), ...alarms(index),
    el('form', { class: 'dq-bar', role: 'search', onsubmit: e => { e.preventDefault(); clearTimeout(timer); set({ q: input.value }) } },
      el('label', { class: 'search' }, icon('search'), input), theme, order,
      el('div', { class: 'dq-picks', role: 'group', 'aria-label': '只看哪几张' }, picks.map(x => x.b)), el('div', { class: 'dq-end' }, count, save)),
    hint, table, blank, more)
  draw()
  return { filter(q) { f = read(q); draw() } }

  // ---- 动作

  function set(patch) { f = { ...f, ...patch }; keep(); draw(true) }
  function keep() {
    history.replaceState(history.state, '', write(f))
    dispatchEvent(new CustomEvent('eaqs-moved'))
  }

  /** later：人点的，按钮和表头先变，行放到下一帧换。 */
  function draw(later = false) {
    if (document.activeElement !== input) input.value = f.q
    theme.value = finder.themes.some(c => c.name === f.c) ? f.c : ''
    order.value = `${f.by}|${f.desc ? '1' : ''}`
    order.options[0].textContent = f.q ? '最像的在前' : ORDERS[0][2]   // 在搜的时候，默认按像不像排
    if (order.selectedIndex < 0) order.value = `${f.by}|`
    now = choose(index, finder, f)
    const { found } = now, any = choose(index, finder, f, 's', found).rows, shown = f.none ? now.none : []
    for (const x of picks) {
      x.b.setAttribute('aria-pressed', String(f.s === x.k))
      const n = x.k ? choose(index, finder, { ...f, s: x.k }, '', found).rows.length : any.length
      x.n.textContent = num(n)
      x.b.classList.toggle('nil', !n)
    }
    for (const h of heads) { const on = f.by === h.k; if (on) h.th.setAttribute('aria-sort', f.desc ? 'descending' : 'ascending'); else h.th.removeAttribute('aria-sort') }
    // 先放一屏多一点，其余一帧一帧补上
    const jobs = [...now.rows.map(t => [body, t]), ...shown.map(t => [empties, t])], me = ++turn
    const some = n => { for (const [box, t] of jobs.splice(0, n)) {
      const r = lineOf(t)
      if (r.found !== found) name(r, r.found = found)
      if (f.o.includes(t.id) !== !!r.more) (r.more ? shut : open)(r)
      box.append(r.tr, ...(r.more ? [r.more] : []))
    } }
    const step = () => { if (me !== turn || !table.isConnected) return; some(50); if (jobs.length) nextFrame().then(step); else table.removeAttribute('aria-busy') }
    const fill = () => { if (me !== turn) return; body.replaceChildren(); empties.replaceChildren(); some(FIRST); if (jobs.length) nextFrame().then(step); else table.removeAttribute('aria-busy') }
    table.setAttribute('aria-busy', 'true')
    if (later) nextFrame().then(() => { fill(); if (me === turn && document.activeElement !== input) fade(body) })
    else fill()
    gate.hidden = !now.none.length
    opener.setAttribute('aria-expanded', String(f.none))
    opener.textContent = `还没有数据的 ${num(now.none.length)} 张`
    table.hidden = !now.rows.length && !now.none.length
    hint.hidden = !found?.fixed
    if (found?.fixed) hint.textContent = `没有「${found.fixed.from}」，按「${found.fixed.to}」找的。`
    blank.hidden = !!now.rows.length
    if (!now.rows.length) blank.replaceChildren(el('p', {}, nothing()), f.q || f.c || f.s ? el('button', { type: 'button', class: 'btn', onclick: () => { input.value = ''; set({ q: '', c: '', s: '' }); input.focus() } }, '看全部') : '')
    count.textContent = `列出 ${num(now.rows.length + shown.length)} 张`
    save.disabled = !(now.rows.length + shown.length)
  }
  function nothing() {
    if (f.s && !f.q && !f.c) return { part: '没有哪张表有几处不能用。', late: '该到的都到了。', unchecked: '取回来的都检查过了。' }[f.s]
    return now.none.length ? '符合条件的表都还没有数据。' : f.q ? `没有哪张表或哪个数叫「${f.q}」。` : '没有符合条件的表。'
  }

  function toggle(row) {
    if (row.more) { row.more.remove(); shut(row) } else { open(row); row.tr.after(row.more); fade(row.more) }
    f.o = row.more ? [...f.o, row.t.id] : f.o.filter(x => x !== row.t.id)
    keep()
  }
  function shut(row) { row.more = null; row.button.setAttribute('aria-expanded', 'false'); row.button.removeAttribute('aria-controls'); row.tr.classList.remove('on') }
  function open(row) {
    const box = el('div', { class: 'dq-in', 'aria-busy': 'true' }, el('p', { class: 'muted' }, '正在读这张表的记录…')), id = `dq-${row.t.id}-more`
    row.more = el('tr', { role: 'row', class: 'dq-more', id }, el('td', { role: 'cell' }, box))
    row.button.setAttribute('aria-expanded', 'true')
    row.button.setAttribute('aria-controls', id)
    row.tr.classList.add('on')
    // 每次点开有自己的一块地方：收起再点开，上一次的晚到了也写不进来
    const load = () => nextFrame().then(() => db.table(row.t.id)).then(d => { box.replaceChildren(...detail(row.t, index, d).filter(Boolean)); fade(box) }, err => { box.replaceChildren(failure(`这张表的记录没有读到：${err.message}`, load)) }).finally(() => box.removeAttribute('aria-busy'))
    load()
  }

  function csv() {
    const list = [...now.rows, ...(f.none ? now.none : [])], [cols, rows] = sheet(list, index, finder, can)
    download(`数据质量_${dateText(index.summary.data_end)}.csv`, toCSV(cols, rows))
    announce(`已下载 ${num(list.length)} 张表`)
  }
}
