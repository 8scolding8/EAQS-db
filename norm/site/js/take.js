// 「拿去用」：起止日期、Python 代码、SQL、复制、在页面上试运行、下载 CSV。
// 代码和页面用同一组条件；财务表同一报告期有好几行时，代码里带着挑行的那一句，取到的和页面上的一样。
import { el, icon, copy, download, num, day, announce } from './ui.js'
import { normalizeDate, toCSV } from './eaqs-data.js'
import * as snip from './snippets.js'
import { pick } from './series.js'
import { scale, when } from './figures.js'
import { tableHref } from './state.js'

/** 财经日历里公布这个数的那一条：打开那一天，直接找到它。 */
export const eventHref = stand => tableHref('eco_cal', 'value', { d: stand.day, q: stand.event.replace(/[（(].*$/, '') })

/** 同一报告期留最后公告的那一行：和页面、finder.py 同一条规矩，写成 pandas。没填的公告日排最前。 */
export const latest = (date, newest) => `# 同一报告期会有好几行（重述过、更新过），留最后公告的那一行\ndf = df.sort_values(${JSON.stringify([date, ...newest])}, na_position="first").drop_duplicates(${JSON.stringify(date)}, keep="last")\nprint(df)\n`

/** 一个指标的取数条件 → 两种写法。财报的表在贴源层里同一期有好几版，SQL 里挑不出最后一版，只给 Python。 */
export function codes(meta, item, code, start, end) {
  const { date, code: id } = meta.shape, newest = item.newest ?? []
  const columns = [...new Set([date, id, item.field, ...newest].filter(Boolean))].filter(c => meta.fields.some(f => f.field === c))
  const req = snip.request(meta, { start, end, codes: code ? [code] : [], columns })
  const python = snip.python(req)
  return { python: newest.length ? python.replace(/print\(df\)\n$/, latest(date, newest)) : python, sql: newest.length ? null : snip.sql(req) }
}

/** 起止日期：说的是一只、一个指标的，先空着（代码不写日期就是取它的全部），等 own 告诉它自己的第一天和最后一天；不拿整张表的顶上。 */
export function createTake(state, meta, item, code, who) {
  // 没有数的不放代码：放了，照着复制的人只会取回一张空表
  if (!item.has) return { set() {}, own() {}, latest() {}, root: el('section', { class: 'take', 'aria-labelledby': 'take-h' }, el('h2', { id: 'take-h' }, '拿去用'),
    el('p', { class: 'why-1' }, '代码现在也取不到，所以这里先不放。数据下载好以后，这里会有 Python 代码、SQL 和 CSV。'),
    item.stand ? el('p', { class: 'acts' }, el('a', { class: 'btn', href: eventHref(item.stand) }, '去财经日历取这一期')) : null) }
  const kind = meta.shape.date_kind, files = meta.files.filter(f => f.rows && f.last)
  const first = files.map(f => f.first).sort()[0] ?? null, last = files.map(f => f.last).sort().at(-1) ?? null
  let start = code ? null : first, end = code ? null : last, tab = 'python', text = {}, known = [], turn = 0
  const from = field('从', () => start, v => { start = v }), to = field('到', () => end, v => { end = v })
  const pre = el('pre', { tabindex: '0', 'aria-label': '代码' }, el('code', {})), said = el('p', { class: 'ran', role: 'status', 'aria-live': 'polite' })
  const tabs = el('div', { class: 'tabs', role: 'group', 'aria-label': '哪种写法' }, [['python', 'Python 代码'], ...(item.newest?.length ? [] : [['sql', 'SQL']])].map(([k, label]) =>
    el('button', { type: 'button', 'data-tab': k, onclick: () => { tab = k; draw() } }, label)))
  const run = el('button', { type: 'button', class: 'btn', onclick: () => trial() }, icon('play'), el('span', { class: 'lbl' }, '试运行'))
  const save = el('button', { type: 'button', class: 'btn', onclick: () => csv() }, icon('download'), el('span', { class: 'lbl' }, '下载 CSV'))
  const same = el('p', { class: 'same-as' })
  const root = el('section', { class: 'take', 'aria-labelledby': 'take-h' }, el('h2', { id: 'take-h' }, '拿去用'), tabs,
    first ? el('div', { class: 'range' }, from, to) : null, pre, same,
    el('div', { class: 'acts' }, el('button', { type: 'button', class: 'btn primary', 'data-focus': 'copy', onclick: e => copy(text[tab], e.currentTarget) }, icon('copy'), el('span', { class: 'lbl' }, '复制')), first && !meta.failover ? [run, save] : null), said)

  function field(label, get, set) {
    const input = el('input', { type: 'text', inputmode: kind === 'quarter' ? 'text' : 'numeric', value: snip.showDate(kind, get()), autocomplete: 'off', spellcheck: 'false' })
    input.addEventListener('change', () => {
      const raw = input.value.trim(), v = raw ? snip.real(kind, normalizeDate(kind, raw)) : ''
      // 填错了不留着：框里换回原来的，框里写的和代码里写的始终是同一天
      if (v !== null) { set(v); turn++ }
      input.value = snip.showDate(kind, get())
      said.textContent = v === null ? `「${raw}」不是一个日期，还按 ${input.value || '全部'} 取。写成 ${snip.showDate(kind, last)} 这样` : start && end && start > end ? '「从」比「到」晚，取不到数' : ''
      draw()
    })
    const box = el('label', {}, label, input)
    box.input = input
    return box
  }

  function draw() {
    text = codes(meta, item, code, start, end)
    pre.firstChild.textContent = text[tab]
    for (const b of tabs.children) b.setAttribute('aria-pressed', String(b.dataset.tab === tab))
    tail()
  }

  /** 页面把数换成了亿、万，代码取回来的是库里的原数：写明选的这一段最后一个长什么样，免得以为取错了。 */
  function tail() {
    const [t, v] = known.filter(x => (!start || x[0] >= start) && (!end || x[0] <= end)).at(-1) ?? []
    if (v === undefined) { same.textContent = known.length && ((start && end && start > end) || (start && start > known.at(-1)[0])) ? '这一段没有数。' : ''; return }
    const k = scale(item, v, known.slice(-12).map(x => x[1])), u = item.unit && !/^(—|无量纲)$/.test(item.unit) && !/^随/.test(item.unit) ? ` ${item.unit}` : ''
    same.textContent = `代码取回来的最后一个是 ${when(item, t)} 的 ${num(v)}${u}${k.k !== 1 ? `，页面上写成 ${k.f(v)} ${k.u}` : ''}。`
  }

  /** 照代码里的条件在页面上真取一遍。 */
  async function fetch() {
    const r = await state.db.query(meta.id, { start: start || undefined, end: end || undefined, codes: code ? [code] : [], fields: [item.field, ...(item.newest ?? [])], limit: Infinity })
    if (r.tooBig) throw new Error('要读的文件太大，浏览器里读不下。把日期改短，或者用代码取')
    return { rows: pick(r, meta.shape.date, item.field, item.newest), ms: r.ms }
  }
  async function busy(button, word, job) {
    if (button.getAttribute('aria-busy') === 'true') return
    const label = button.querySelector('.lbl'), old = label.textContent
    button.setAttribute('aria-busy', 'true')
    label.textContent = word
    try { await job() } catch (err) { said.textContent = `没取到：${err.message}` }
    button.removeAttribute('aria-busy')
    label.textContent = old
  }
  const trial = () => busy(run, '正在取…', async () => {
    const me = turn, { rows, ms } = await fetch()
    if (me !== turn) { if (!said.textContent) said.textContent = '日期改了，再点一次「试运行」'; return }   // 取的时候日期又改了：取回来的是旧日期的，不写
    const z = rows.at(-1)
    said.replaceChildren(...(z ? [icon('ok'), `取到 ${num(rows.length)} 个数，用了 ${(ms / 1000).toFixed(1)} 秒。最后一个是 ${when(item, z[0])} 的 `, el('b', {}, num(z[1])), item.unit && !/^(—|无量纲)$/.test(item.unit) ? ` ${item.unit}` : ''] : ['这一段没有数，换个日期试试']))
  })
  const csv = () => busy(save, '正在下载…', async () => {
    const { rows } = await fetch()
    if (!rows.length) { said.textContent = '这一段没有数，没有下载'; return }
    const unit = item.unit && item.unit !== '—' ? `（${item.unit}）` : ''
    const file = `${who ? `${who}_` : ''}${item.name}_${rows[0][0]}_${rows.at(-1)[0]}.csv`.replace(/[\\/:*?"<>|\s]+/g, '')
    download(file, toCSV(['日期', `${item.name}${unit}`], rows.map(([t, v]) => [day(t), v])))
    announce(`已下载 ${file}`)
    said.textContent = `已下载 ${num(rows.length)} 行，数字和库里一样，没有换算`
  })

  draw()
  return { root, set(a, b) { turn++; start = a; end = b; if (first) { from.input.value = snip.showDate(kind, a); to.input.value = snip.showDate(kind, b) } said.textContent = ''; draw() },
    /** 这个代码自己的第一天和最后一天。改过日期、图上选过一段的不动。 */
    own(a, b) { if (!turn && start === null && end === null) this.set(a, b) },
    /** 页面上现在读到的这些数。 */
    latest(series) { known = series; tail() } }
}
