// 全部数据表：像翻目录一样看有哪些表、每张表一行是什么、有哪几天、能不能用。
// 左边默认是和首页一样的 16 类；熟悉 tushare 文档的人可以换成它的目录（地址里 by=src，旧链接带 g=… 的也是）。
// 条件写在地址里（#/tables?g=…），链接发出去照样打开。
import { el, icon, num, day, rolePill, nextFrame, keepFocus, announce } from '../ui.js'
import { params, toQuery, filtered, bands, verdict, FREQ } from '../model.js'
import { marked, fade } from '../pieces.js'
import { tableHref } from '../state.js'

export function renderTables(main, state, query) {
  const { index, finder } = state, s = index.summary, home = id => finder.themesOf(id)[0]   // 一张表可能在几类里都用得上，列全部时放在头一类
  const src = () => f.by === 'src' || !!f.g, inside = t => src() || !f.c || finder.themesOf(t.id).includes(f.c)
  let f = params(query), gen = 0
  const input = el('input', { id: 'f-q', type: 'text', value: f.q, placeholder: '在这些表里找：表名、列名、接口名', 'aria-label': '在这些表里找', autocomplete: 'off', spellcheck: 'false' })
  const freq = el('select', { id: 'f-freq', 'aria-label': '多久更新', onchange: e => set({ freq: e.target.value }) }, el('option', { value: '' }, '多久更新'), [...new Set(index.tables.map(t => t.freq).filter(Boolean))].map(x => el('option', { value: x }, FREQ[x] ?? x)))
  const data = el('input', { id: 'f-data', type: 'checkbox', onchange: e => set({ data: e.target.checked }) })
  const count = el('span', { class: 'count', role: 'status' }), side = el('nav', { class: 'tree', 'aria-label': '分类' }), body = el('div', { class: 't-body' })
  let timer = 0
  input.addEventListener('input', e => { if (!e.isComposing) { clearTimeout(timer); timer = setTimeout(() => set({ q: input.value }), 120) } })
  input.addEventListener('compositionend', () => set({ q: input.value }))
  main.replaceChildren(el('div', { class: 't-page' }, side, el('div', {},
    el('h1', { class: 'ttl', tabindex: '-1' }, '全部数据表'),
    state.lost ? el('div', { class: 'note bad', role: 'note' }, icon('fail'), el('span', {}, '常用的数没有读到，搜索和首页暂时用不了，现在只能在这里按表找。'), el('button', { type: 'button', class: 'btn', onclick: () => location.reload() }, '再读一次')) : null,
    el('p', { class: 'say-1' }, `${num(s.tables)} 张表，${num(s.with_data)} 张现在有数据。点一张，看它最新一天长什么样，也能在页面上取数、下载。`),
    el('form', { class: 'filter', role: 'search', onsubmit: e => e.preventDefault() }, el('label', { class: 'search' }, icon('search'), input), freq, el('label', { class: 'chk' }, data, '只看有数据的'), count), body)))
  draw()
  return { filter(q) { f = params(q); draw() } }

  function set(patch) {
    f = { ...f, ...patch }
    history.replaceState(history.state, '', toQuery(f))
    dispatchEvent(new CustomEvent('eaqs-moved'))
    draw()
  }

  function draw() {
    if (document.activeElement !== input) input.value = f.q
    freq.value = f.freq
    data.checked = f.data
    keepFocus(side, () => side.replaceChildren(...tree()))
    const list = filtered(index, f).filter(x => inside(x.t)), me = ++gen
    count.textContent = `${num(list.length)} 张`
    if (!list.length) {
      body.replaceChildren(el('div', { class: 'empty' }, el('p', {}, f.q ? `没有哪张表的名字或列名里有「${f.q}」` : '没有符合条件的表'), el('a', { class: 'btn', href: '#/tables' }, '看全部')))
      return
    }
    // 一帧补一类：第一屏先出来，点别的不用等
    const jobs = src() ? bands(index, list) : ours(list), step = () => { if (me !== gen || !body.isConnected) return; if (!jobs.length) return body.removeAttribute('aria-busy'); body.append(band(jobs.shift())); nextFrame().then(step) }
    body.setAttribute('aria-busy', 'true')
    body.replaceChildren(band(jobs.shift()))
    if (document.activeElement !== input) fade(body)
    nextFrame().then(step)
    announce(`${num(list.length)} 张表`)
  }

  /** 照首页的 16 类排；有数据的在前。 */
  function ours(list) {
    return finder.themes.map(t => ({ head: true, group: t.name, rows: list.filter(x => (f.c ? f.c === t.name : home(x.t.id) === t.name)).sort((a, b) => !!b.t.rows - !!a.t.rows) })).filter(b => b.rows.length)
  }

  /** 左边的目录：大类，选中的大类下面展开小类。数字是符合别的条件的有几张。 */
  function tree() {
    const way = (on, label, to) => el('a', { href: toQuery({ ...f, c: '', g: '', by: to }), 'data-focus': `by-${to}`, 'aria-current': on ? 'true' : null }, label)
    const top = el('p', { class: 'by' }, way(!src(), '按用途', ''), way(src(), '按 tushare 目录', 'src'))
    if (!src()) {
      const pool = filtered(index, f), item = (name, label, n) => el('li', {}, el('a', { href: toQuery({ ...f, c: name }), 'data-focus': `c-${name}`, 'aria-current': f.c === name ? 'true' : null, class: n ? null : 'dim' }, el('span', {}, label), el('i', {}, num(n))))
      return [top, el('ul', {}, item('', '全部', pool.length), finder.themes.map(t => item(t.name, t.name, pool.filter(x => finder.themesOf(x.t.id).includes(t.name)).length)))]
    }
    const pool = filtered(index, f, 'g'), many = path => pool.filter(({ t }) => { const p = t.group.join('/'); return p === path || p.startsWith(`${path}/`) }).length
    const item = (path, label, n) => el('a', { href: toQuery({ ...f, by: 'src', g: path }), 'data-focus': `g-${path}`, 'aria-current': f.g === path ? 'true' : null, class: n ? null : 'dim' }, el('span', {}, label), el('i', {}, num(n)))
    const branch = (node, path, deep) => el('li', {}, item(path, node.name, many(path)), node.children.length > 1 && (f.g === path || f.g.startsWith(`${path}/`)) ? el('ul', {}, node.children.map(c => branch(c, `${path}/${c.name}`, deep + 1))) : null)
    return [top, el('ul', {}, el('li', {}, item('', '全部', pool.length)), index.tree.map(n => branch(n, n.name, 0)))]
  }

  function band(b) {
    const words = f.q.trim().toLowerCase().split(/\s+/).filter(Boolean)
    return el('section', { class: 't-band' }, b.head || b.sub ? el('h2', {}, b.sub ? `${b.group} / ${b.name}` : b.group) : null,
      el('div', { class: 'tw' }, el('table', { class: 't-list' }, el('thead', {}, el('tr', {}, ['名字', '多久更新', '库里有', '条数', '能不能用'].map((x, i) => el('th', { scope: 'col', class: i === 3 ? 'num' : null }, x)))),
        el('tbody', {}, b.rows.map(({ t, via }) => {
          const v = verdict(t)
          return el('tr', { 'data-id': t.id, onclick: e => { if (!e.target.closest('a') && !String(getSelection())) location.hash = tableHref(t.id) } },
            el('td', {}, el('a', { class: 'tname', href: tableHref(t.id) }, marked(t.name, words)), t.source_id === 'tushare' ? null : rolePill(t), el('span', { class: 'sub-1' }, t.row || ''),
              via.length ? el('span', { class: 'sub-1 via' }, '有这几列：', via.slice(0, 4).map((x, i) => [i ? '、' : '', marked(x[1] || x[0], words), x[2] ? `（${x[2]}）` : ''])) : null),
            el('td', {}, FREQ[t.freq] ?? t.freq ?? '—'),
            el('td', { class: 'days' }, !t.rows ? '—' : t.first ? [day(t.first), el('span', {}, ' 到 '), day(t.last)] : '现有名单'),
            el('td', { class: 'num' }, t.rows ? num(t.rows) : '—'),
            el('td', {}, el('span', { class: `can ${v.can}`, title: v.list.map(x => x.say).join('\n') }, SHORT[v.can])))
        })))))
  }
}
export const SHORT = { ok: '能用', late: '能用，可能晚几天', part: '有几处不能用', ask: '先看原因', fail: '没通过检查', none: '还没有数据' }
