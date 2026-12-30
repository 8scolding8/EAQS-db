// 数据质量：一张表一行，数据到哪天、来源什么时候抓的、什么时候转进规范层、来源撤掉几行、最近一次检查结果怎样。
// 点开一行看查了哪几项、有问题的后果和办法、最近几次去取。每一次更新的图、来源改过的旧数、没有数据的原因收在最下面。
import { el, icon, statePill, num, clock, secs, day, failure, download, announce, nextFrame } from '../ui.js'
import { verdict, STATE_HINTS, FREQ } from '../model.js'
import { toCSV } from '../eaqs-data.js'
import { marked, fade } from '../pieces.js'
import { tableHref } from '../state.js'
import { SHORT } from './tables.js'
import { PICKS, LAYER, inLayer, read, write, choose, lately, sheet, dateText, dueText, timeText, skipText, movedText, checkText, fetchedOf } from '../track.js'

const link = (index, id, cls) => el('a', { href: tableHref(id), class: cls }, index.tables.find(t => t.id === id)?.name ?? id)
const md = d => day(d).slice(5)
const can = t => SHORT[verdict(t).can]

const JOBS = { full: '整张重转', update: '每日更新' }

/** 规范层每转一次一列：什么时候、用了多久、多出几行、改了几行旧的。记录只有这几样，别的不写。 */
function progress(index) {
  const runs = index.runs ?? []
  if (!runs.length) return el('p', { class: 'muted' }, '还没有更新记录。')
  const most = k => Math.max(1, ...runs.map(r => Number(r[k] ?? 0)))
  const line = (name, k, text) => { const max = most(k); return el('tr', { class: 'bars' }, el('th', { scope: 'row' }, name), runs.map(r => el('td', {}, el('i', { class: 'pg-bar', style: `height:${r[k] ? Math.max(1.5, r[k] / max * 28).toFixed(1) : 0}px` }), el('span', {}, text(r[k]))))) }
  // 手机上放不下，先露出最近的几次；一屏正好放整数列，最左那列不被切一半
  const wrap = el('div', { class: 'tw late' }), n = runs.length
  requestAnimationFrame(() => {
    const room = wrap.clientWidth - 64, each = 84
    if (room > 0 && room < n * each) wrap.style.setProperty('--pg-w', `${room / Math.max(1, Math.floor(room / each)) * n}px`)
    wrap.scrollLeft = wrap.scrollWidth
  })
  wrap.append(el('table', { class: 'pg-t', style: `max-width:${64 + n * 180}px` }, el('caption', { class: 'sr' }, '规范层每次更新：时间、做了什么、耗时、多出几行、改了几行旧的'),
    el('colgroup', {}, el('col', { style: 'width:64px' }), runs.map(() => el('col', {}))),
    el('tbody', {},
      el('tr', { class: 'when' }, el('th', { scope: 'row' }, '北京时间'), runs.map((r, i) => { const t = timeText(r.utc); return el('td', { title: clock(r.utc) }, i === 0 || timeText(runs[i - 1].utc).slice(0, 10) !== t.slice(0, 10) ? el('b', {}, t.slice(5, 10)) : null, el('span', {}, t.slice(11))) })),
      el('tr', { class: 'what' }, el('th', { scope: 'row' }, '做了什么'), runs.map(r => el('td', {}, `${JOBS[r.command] ?? '更新'}${r.ok === false ? '，没成' : ''}`))),
      line('耗时', 'secs', v => (v >= 60 ? `${Math.round(v / 60)} 分` : `${Math.round(v)} 秒`)), line('新增行', 'added', num), line('改旧行', 'old', num))))
  return wrap
}
const tally = runs => Object.entries(JOBS).map(([k, label]) => { const n = runs.filter(r => r.command === k).length; return n ? `${label} ${num(n)} 次` : null }).filter(Boolean).join('，')

// ---------------------------------------------------------------- 一张表一行

/** [键, 表头, 窄屏上写在数前面的短名]。宽度在 quality.css 的 --cols，按这个先后。 */
const COLS = [['name', '名字'], ['can', '能不能用'], ['last', '数据到'], ['due', '该到'], ['fetched', '来源抓取', '北京时间'], ['loaded', '转进规范层', '北京时间'], ['gone', '来源撤掉'], ['check', '最近检查', '北京时间'], ['freq', '多久更新一次']]
/** 窄屏没有表头，换成一个下拉。 */
const ORDERS = [['', '', '要小心的在前'], ['last', '', '数据旧的在前'], ['last', '1', '数据新的在前'], ['fetched', '', '最久没抓的在前'], ['fetched', '1', '刚抓过的在前'], ['loaded', '1', '刚转过的在前'], ['gone', '1', '来源撤掉行数多的在前'], ['due', '', '该到的日子早的在前'], ['check', '', '检查查出问题的在前'], ['freq', '', '更新勤的在前'], ['name', '', '按名字']]

const FIRST = 20
const bits = list => list.map((x, i) => el('span', { class: 'dq-bit' }, x, i < list.length - 1 ? '，' : ''))

/** 一行。建一次一直用：排序、筛选只挪位置。 */
function line(t, state, year, checked) {
  const { index, finder } = state, brief = s => (s.startsWith(year) ? s.slice(5) : s), id = `dq-${t.id}`
  const button = el('button', { type: 'button', class: 'dq-open', 'aria-expanded': 'false', 'aria-describedby': `${id}-can ${id}-last ${id}-fetched` })
  const via = el('span', { class: 'dq-via', hidden: true })
  const cell = (cls, name, ...kids) => el('td', { class: `dq-${cls}`, role: 'cell', 'data-l': name }, ...kids)
  const when = stamp => [el('time', { datetime: stamp, title: clock(stamp) }, brief(timeText(stamp)), stamp.length > 10 ? el('span', { class: 'dq-z' }, ' 北京时间') : null)]
  // 贴源层：抓了一次来源，带来什么；规范层：用到的来源最近哪一次抓的，再什么时候转进来的
  const raw = t.layer === '贴源层', got = fetchedOf(t)
  const told = raw ? (!t.asked ? [t.rows ? '没有记录' : '还没去取过'] : [...(t.via && t.via !== '来源' ? [t.via] : []), ...movedText(t)]) : got ? [] : [t.layer === '应用层' ? '从规范层算的，不抓来源' : '试算没记抓取时间']
  if (raw && t.skip && t.asked) told.push(skipText(t))
  const put = raw ? [el('span', { class: 'dq-dim' }, '不用转')] : [t.loaded ? when(t.loaded) : null, el('span', { class: 'dq-say' }, bits(t.stage === '正式' ? movedText(t) : ['试算，只转过一次']))]
  const v = verdict(t)
  const tr = el('tr', { role: 'row', class: 'dq-row', 'data-id': t.id },
    el('th', { scope: 'row', role: 'rowheader', class: 'dq-name' }, button, el('span', { class: 'dq-sub' }, `${t.layer}${t.stage === '正式' || t.layer === '贴源层' ? '' : `（${t.stage}）`}，${t.layer === '规范层' ? t.big : finder.themesOf(t.id).join('、')}`), via),
    cell('can', '', el('span', { class: `can ${v.can}`, id: `${id}-can` }, SHORT[v.can])),
    cell('last', '数据到', el('span', { id: `${id}-last` }, el('span', { class: 'sr' }, '数据到 '), !t.rows ? '—' : t.last ? dateText(t.last) : '名单，不分日期')),
    cell('due', '该到', t.due ? dueText(t) : el('span', { class: 'dq-dim' }, !t.rows ? '—' : t.stage === '试算' ? '还没每天更新' : '说不准'), t.late ? el('b', { class: 'dq-late' }, icon('warn'), '还没到') : null),
    cell('fetched', '来源抓取', el('span', { id: `${id}-fetched` }, el('span', { class: 'sr' }, '来源抓取 '), got ? when(got) : null, told.length ? el('span', { class: 'dq-say' }, bits(told)) : null)),
    cell('loaded', '转进规范层', ...put),
    cell('gone', '来源撤掉', t.gone === null || t.gone === undefined ? el('span', { class: 'dq-dim' }, '—') : `${num(t.gone)} 行`),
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
    t.from?.length ? el('section', { class: 'dq-from' }, el('h3', {}, t.layer === '应用层' ? '从哪几张规范表算来' : '从哪几张来源表转来'), el('ul', {}, t.from.map(x => { const s = index.tables.find(y => y.id === x); return el('li', {}, link(index, x), el('code', {}, x), s ? el('small', {}, `${s.last ? `数据到 ${dateText(s.last)}` : '名单'}${fetchedOf(s) ? `，${timeText(fetchedOf(s))} 抓的` : ''}`) : null) }))) : null,
    el('section', { class: 'dq-visits' }, el('h3', {}, t.layer === '贴源层' ? '最近几次去取' : '最近几次转进来'),
      visits.length ? el('table', {}, el('caption', { class: 'sr' }, `${t.name}最近几次${t.layer === '贴源层' ? '去取' : '转进来'}`),
        el('thead', {}, el('tr', {}, ['时间（北京时间）', '结果', '加了几行', '改了几处', '撤掉几行'].map((x, i) => el('th', { scope: 'col', class: i > 1 ? 'num' : null }, x)))),
        el('tbody', {}, visits.map(x => el('tr', {}, el('td', {}, timeText(x.utc)), el('td', {}, x.got, x.stored ? el('small', {}, `${timeText(x.stored)} 入库`) : null), [x.add, x.edit, x.drop].map(k => el('td', { class: 'num' }, cell(k))))))) : el('p', { class: 'muted' }, t.layer === '贴源层' ? '没有记录。' : t.loaded ? `只转过一次：${clock(t.loaded)}。` : '没有记录。'),
      t.skip ? el('p', {}, `${t.skip}。`) : null,
      t.rows ? el('p', {}, t.changed ? `库里的内容最近一次有变化：${clock(t.changed)}。` : '', t.layer === '贴源层' ? (t.revised ? `来源改过或撤回的旧数一共 ${num(t.revised)} 处。` : '来源还没有改过旧数。') : t.gone ? `来源撤掉的 ${num(t.gone)} 行还留在表里、做了标记，看数和取数都不算它们。` : t.gone === 0 ? '没有来源撤掉的行。' : '') : null),
    el('p', { class: 'dq-go' }, el('a', { class: 'btn', href: tableHref(t.id) }, t.rows ? '看这张表的数' : '看这张表的说明', icon('right')))]
}

// ---------------------------------------------------------------- 最下面折起来的

function rest(index) {
  const empty = index.tables.filter(t => !t.rows), todo = empty.filter(t => t.availability === '未下载'), blank = empty.filter(t => t.availability !== '未下载')
  const revised = index.tables.filter(t => t.revised).sort((a, b) => b.revised - a.revised), top = revised[0]?.revised ?? 1
  const since = index.summary.revised_since
  const names = list => el('p', { class: 'names' }, list.map((t, i) => [i ? '、' : '', link(index, t.id)]))
  return [
    el('section', { class: 'blk', 'aria-labelledby': 'q-runs' }, el('h2', { id: 'q-runs' }, '规范层每一次更新', el('small', {}, tally(index.runs ?? []))), progress(index)),
    revised.length ? el('section', { class: 'blk', 'aria-labelledby': 'q-rev' }, el('h2', { id: 'q-rev' }, '来源改过旧数的表', el('small', {}, `${num(revised.length)} 张${since ? `，从 ${timeText(since).slice(5, 10)} 开始记` : ''}`)),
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
  const s = index.summary, u = s.last_update, c = s.last_check, has = index.tables.filter(t => t.rows && t.layer !== '贴源层'), good = has.filter(t => t.check === 'OK'), part = good.filter(t => t.unsure?.length).length
  const kind = has.filter(t => t.check !== 'OK').map(t => verdict(t).can), care = kind.filter(x => ['fail', 'ask', 'part'].includes(x)).length, late = kind.filter(x => x === 'late').length, fine = kind.length - care
  return [
    el('h1', { class: 'ttl', tabindex: '-1' }, s.data_end ? '每张表更新到哪天，能不能用' : '还没有数据'),
    el('p', { class: 'say-1 dq-top' }, [
      u?.utc ? `最近更新 ${timeText(u.utc).slice(5)}（北京时间），${u.ok === false ? '没有成功' : '成功'}` : '还没有更新过',
      c?.utc ? `最近检查 ${timeText(c.utc).slice(5)}（北京时间）` : '还没有检查过',
      ...(c?.utc ? [`规范层和应用层有数据的 ${num(has.length)} 张`, el('b', {}, `${num(good.length)} 张没发现问题`), care ? el('b', {}, `${num(care)} 张有几处不能用`) : null, late ? `${num(late)} 张最近几天可能不全，要最新的先点开看` : null, fine - late ? `${num(fine - late)} 张有提醒，不影响用` : null] : [])].filter(Boolean).map(x => el('span', {}, x))),
    el('details', { class: 'disc dq-honest' }, el('summary', {}, `没发现问题，不等于全查过${s.data_end ? '；「该到」怎么算' : ''}`),
      el('p', {}, `检查是程序自动做的，没人逐条看过${part ? `。没发现问题的里面，${num(part)} 张有几项没法判，点开那一行能看到是哪几项` : ''}。${s.data_end ? `「该到」是按 ${md(c?.end ?? s.data_end)} 那天算的，不是按今天。还没转正的表不是每天取，「该到」停在上一次取的时候；它们不算没到，单独放在「停在试跑那次」。` : ''}`))]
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
  const layer = el('select', { id: 'dq-l', 'aria-label': '哪一层', onchange: e => set({ l: e.target.value }) }, Object.entries(LAYER).map(([k, label]) => el('option', { value: k }, `${label} ${num(index.tables.filter(t => inLayer(t, k)).length)}`)))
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
      el('label', { class: 'search' }, icon('search'), input), layer, theme, order,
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
    layer.value = f.l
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
    if (!now.rows.length) blank.replaceChildren(el('p', {}, nothing()), f.q || f.c || f.s || f.l !== 'all' ? el('button', { type: 'button', class: 'btn', onclick: () => { input.value = ''; set({ q: '', c: '', s: '', l: 'all' }); input.focus() } }, '三层的表都看') : '')
    count.textContent = `列出 ${num(now.rows.length + shown.length)} 张`
    save.disabled = !(now.rows.length + shown.length)
  }
  function nothing() {
    if (f.s && !f.q && !f.c) return { part: '没有哪张表有几处不能用。', late: '该到的都到了。', stop: '按天更新的表都接着更新了。', unchecked: '取回来的都检查过了。' }[f.s]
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
