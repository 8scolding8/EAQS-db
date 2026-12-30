// 全部数据表：像翻目录一样看有哪些表、每张表一行是什么、有哪几天、能不能用。
// 数据库分三层，先看规范层：照万得的 11 大类排。应用层、贴源层（tushare 的目录）另有入口；还能按用途看（和首页一样的 16 类，三层混在一起）。
// 条件写在地址里（#/tables?by=…&g=…），链接发出去照样打开。
import { el, icon, num, day, layerTag, nextFrame, keepFocus, announce } from '../ui.js'
import { params, toQuery, filtered, bands, verdict, FREQ, LAYERS } from '../model.js'
import { marked, fade } from '../pieces.js'
import { tableHref } from '../state.js'

/** 从哪个入口看：[地址里的 by, 入口的名字, 哪一层]。 */
const WAYS = [['', '规范层', '规范层'], ['app', '应用层', '应用层'], ['src', '贴源层', '贴源层'], ['use', '按用途', null]]

export function renderTables(main, state, query) {
  const { index, finder } = state, s = index.summary, home = id => finder.themesOf(id)[0]   // 一张表可能在几类里都用得上，列全部时放在头一类
  const from = q => { const p = params(q); return { ...p, by: WAYS.some(w => w[0] === p.by) ? p.by : p.c ? 'use' : '' } }   // 旧链接只写了 c=… 的说的是用途
  let f = from(query), gen = 0
  const layer = () => WAYS.find(w => w[0] === f.by)[2]
  const within = t => (layer() ? t.layer === layer() : !f.c || finder.themesOf(t.id).includes(f.c))
  const input = el('input', { id: 'f-q', type: 'text', value: f.q, placeholder: '在这些表里找：表名、列名、接口名', 'aria-label': '在这些表里找', autocomplete: 'off', spellcheck: 'false' })
  const freq = el('select', { id: 'f-freq', 'aria-label': '多久更新', onchange: e => set({ freq: e.target.value }) }, el('option', { value: '' }, '多久更新'), [...new Set(index.tables.map(t => t.freq).filter(Boolean))].map(x => el('option', { value: x }, FREQ[x] ?? x)))
  const data = el('input', { id: 'f-data', type: 'checkbox', onchange: e => set({ data: e.target.checked }) })
  const count = el('span', { class: 'count', role: 'status' }), side = el('nav', { class: 'tree', 'aria-label': '分类' }), say = el('p', { class: 'say-1' }), body = el('div', { class: 't-body' })
  let timer = 0
  input.addEventListener('input', e => { if (!e.isComposing) { clearTimeout(timer); timer = setTimeout(() => set({ q: input.value }), 120) } })
  input.addEventListener('compositionend', () => set({ q: input.value }))
  main.replaceChildren(el('div', { class: 't-page' }, side, el('div', {},
    el('h1', { class: 'ttl', tabindex: '-1' }, '全部数据表'),
    state.lost ? el('div', { class: 'note bad', role: 'note' }, icon('fail'), el('span', {}, '常用的数没有读到，搜索和首页暂时用不了，现在只能在这里按表找。'), el('button', { type: 'button', class: 'btn', onclick: () => location.reload() }, '再读一次')) : null,
    say, el('form', { class: 'filter', role: 'search', onsubmit: e => e.preventDefault() }, el('label', { class: 'search' }, icon('search'), input), freq, el('label', { class: 'chk' }, data, '只看有数据的'), count), body)))
  draw()
  return { filter(q) { f = from(q); draw() } }

  function set(patch) {
    f = { ...f, ...patch }
    history.replaceState(history.state, '', toQuery(f))
    dispatchEvent(new CustomEvent('eaqs-moved'))
    draw()
  }

  /** 这一层是什么、有几张、做到哪一步了。 */
  function intro() {
    const l = layer(), x = s.layers?.[l]
    if (!x) return `三层的表放在一起，按用途分。点一张，看它最新一天长什么样，也能在页面上取数、下载。`
    if (s.demo) return `${l}：${LAYERS[l]}。${num(x.tables)} 张，演示版每张只放最近一小段。`
    const done = x.stage.正式 ?? 0, rest = x.tables - done, more = Math.min(x.long ?? 0, rest)   // more：补过历史的
    const far = !more ? '现在只有最近一小段，还没有开始每天更新' : more === rest ? '都补过历史，还没有每天更新' : `其中 ${num(more)} 张已经补过历史，其余只有最近一小段，都还没有每天更新`
    return `${l}：${LAYERS[l]}。${num(x.tables)} 张${done && rest ? `，${num(done)} 张是正式的：全部历史都在，每天更新；${num(rest)} 张是${l === '贴源层' ? '试跑' : '试算'}的${more ? '，' : '：'}${far}` : ''}。`
  }

  function draw() {
    if (document.activeElement !== input) input.value = f.q
    freq.value = f.freq
    data.checked = f.data
    say.textContent = intro()
    keepFocus(side, () => side.replaceChildren(...tree()))
    const list = filtered(index, f).filter(x => within(x.t)), me = ++gen
    count.textContent = `${num(list.length)} 张`
    const else1 = f.q && layer() ? others() : null
    if (!list.length) {
      body.replaceChildren(el('div', { class: 'empty' }, el('p', {}, f.q ? `${layer() ?? '这里'}没有哪张表的名字或列名里有「${f.q}」` : '没有符合条件的表'), else1, el('a', { class: 'btn', href: toQuery({ by: f.by }) }, '看全部')))
      return
    }
    // 一帧补一类：第一屏先出来，点别的不用等
    const jobs = groups(list), step = () => { if (me !== gen || !body.isConnected) return; if (!jobs.length) return body.removeAttribute('aria-busy'); body.append(band(jobs.shift())); nextFrame().then(step) }
    body.setAttribute('aria-busy', 'true')
    body.replaceChildren(...(else1 ? [else1] : []), band(jobs.shift()))
    if (document.activeElement !== input) fade(body)
    nextFrame().then(step)
    announce(`${num(list.length)} 张表`)
  }
  /** 在一层里找的时候，别的层里也有的写一句，点了过去。 */
  function others() {
    const all = filtered(index, { ...f, g: '' }), got = WAYS.filter(w => w[2] && w[0] !== f.by).map(w => [w, all.filter(x => x.t.layer === w[2]).length]).filter(x => x[1])
    return got.length ? el('p', { class: 'alt' }, '别的层里也有：', got.map(([w, n]) => el('a', { href: toQuery({ ...f, by: w[0], g: '' }) }, `${w[1]} ${num(n)} 张`))) : null
  }

  function mine() { return f.by === '' ? index.big ?? [] : [] }
  function full(a, b) { return !!b.t.rows - !!a.t.rows }
  function groups(list) {
    if (f.by === 'src') return bands(index, list)
    if (f.by === 'app') return [{ group: '应用层', rows: list }]
    if (f.by === 'use') return finder.themes.map(t => ({ head: true, group: t.name, rows: list.filter(x => (f.c ? f.c === t.name : home(x.t.id) === t.name)).sort((a, b) => (a.t.layer === '贴源层') - (b.t.layer === '贴源层') || full(a, b)) })).filter(b => b.rows.length)
    const at = new Map(list.map(x => [x.t.id, x]))
    return mine().flatMap(b => b.small.map((c, i) => ({ head: i === 0, sub: b.small.length > 1, group: b.name, name: c.name, rows: c.tables.map(id => at.get(id)).filter(Boolean) }))).filter(b => b.rows.length)
  }

  /** 左边的目录：大类，选中的大类下面展开小类。数字是符合别的条件的有几张。 */
  function tree() {
    const top = el('p', { class: 'by' }, WAYS.map(([to, label]) => el('a', { href: toQuery({ ...f, c: '', g: '', by: to }), 'data-focus': `by-${to}`, 'aria-current': f.by === to ? 'true' : null }, label)))
    if (f.by === 'app') return [top]
    if (f.by === 'use') {
      const pool = filtered(index, f), item = (name, label, n) => el('li', {}, el('a', { href: toQuery({ ...f, c: name }), 'data-focus': `c-${name}`, 'aria-current': f.c === name ? 'true' : null, class: n ? null : 'dim' }, el('span', {}, label), el('i', {}, num(n))))
      return [top, el('ul', {}, item('', '全部', pool.length), finder.themes.map(t => item(t.name, t.name, pool.filter(x => finder.themesOf(x.t.id).includes(t.name)).length)))]
    }
    const pool = filtered(index, f, 'g').filter(x => within(x.t)), many = path => pool.filter(({ t }) => { const p = t.group.join('/'); return p === path || p.startsWith(`${path}/`) }).length
    const item = (path, label, n) => el('a', { href: toQuery({ ...f, g: path }), 'data-focus': `g-${path}`, 'aria-current': f.g === path ? 'true' : null, class: n ? null : 'dim' }, el('span', {}, label), el('i', {}, num(n)))
    const branch = (node, path) => el('li', {}, item(path, node.name, many(path)), node.children.length > 1 && (f.g === path || f.g.startsWith(`${path}/`)) ? el('ul', {}, node.children.map(c => branch(c, `${path}/${c.name}`))) : null)
    const roots = f.by === 'src' ? index.tree : mine().map(b => ({ name: b.name, children: b.small.map(c => ({ name: c.name, children: [] })) }))
    return [top, el('ul', {}, el('li', {}, item('', '全部', pool.length)), roots.map(n => branch(n, n.name)))]
  }

  function band(b) {
    const words = f.q.trim().toLowerCase().split(/\s+/).filter(Boolean), l = layer()
    return el('section', { class: 't-band' }, b.head || b.sub ? el('h2', {}, b.sub ? `${b.group} / ${b.name}` : b.group) : null,
      el('div', { class: 'tw' }, el('table', { class: 't-list' }, el('thead', {}, el('tr', {}, ['名字', '多久更新', '库里有', '条数', '能不能用'].map((x, i) => el('th', { scope: 'col', class: i === 3 ? 'num' : null }, x)))),
        el('tbody', {}, b.rows.map(({ t, via }) => {
          const v = verdict(t), made = words.filter(w => (t.from ?? []).some(x => x.toLowerCase().includes(w)) && !t.name.toLowerCase().includes(w) && !t.id.toLowerCase().includes(w))
          return el('tr', { 'data-id': t.id, onclick: e => { if (!e.target.closest('a') && !String(getSelection())) location.hash = tableHref(t.id) } },
            el('td', {}, el('a', { class: 'tname', href: tableHref(t.id) }, marked(t.name, words)), t.rows ? layerTag(t, { layer: !l }) : null, el('span', { class: 'sub-1' }, el('code', {}, marked(t.id, words)), t.row ? `　${t.row}` : ''),
              made.length ? el('span', { class: 'sub-1 via' }, `用到来源表：${t.from.filter(x => made.some(w => x.toLowerCase().includes(w))).join('、')}`) : null,
              via.length ? el('span', { class: 'sub-1 via' }, '有这几列：', via.slice(0, 4).map((x, i) => [i ? '、' : '', marked(x[1] || x[0], words), x[2] ? `（${x[2]}）` : ''])) : null),
            el('td', {}, FREQ[t.freq] ?? t.freq ?? '—'),
            el('td', { class: 'days' }, !t.rows ? '—' : t.first ? [day(t.first), el('span', {}, ' 到 '), day(t.last)] : '现有名单'),
            el('td', { class: 'num' }, t.rows ? num(t.rows) : '—'),
            el('td', {}, el('span', { class: `can ${v.can}`, title: v.list.map(x => x.say).join('\n') }, SHORT[v.can])))
        })))))
  }
}
export const SHORT = { ok: '能用', late: '能用，可能晚几天', part: '有几处不能用', ask: '先看原因', fail: '没通过检查', none: '还没有数据' }
