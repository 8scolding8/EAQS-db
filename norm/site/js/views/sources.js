// 数据来源：每张规范表是从哪几张来源表做出来的（反过来也能查），来源里有、规范层里没放的是哪些。
// 规则：tushare 为准，可替换，不可混用。
import { el, icon, num, day, keepFocus, announce, nextFrame, layerTag } from '../ui.js'
import { marked, fade } from '../pieces.js'
import { tableHref } from '../state.js'
import { timeText, fetchedOf } from '../track.js'

/** 「腾讯财经 TX-1（daily） / 腾讯财经 TX-2（…）」→ [[机构, 编号, 接口], …] */
export function backups(text) {
  return (text ?? '').split(' / ').map(s => /^(\S+)\s+([^（(]+)[（(]?(.*?)[）)]?$/.exec(s.trim())).filter(Boolean).map(m => [m[1], m[2].trim(), m[3]])
}

/** 这家对这张表能顶哪一部分：「margin（上交所部分）」→「上交所部分」；没写范围（或只写「当日一行」）就是整张，返回空。 */
export function partOf(api, id) {
  for (const m of (api ?? '').matchAll(/([\w.]+)(?:（([^）]*)）)?/g)) if (m[1] === id) return m[2] && !m[2].includes('当日') ? m[2] : ''
  return ''
}

/** 一家机构可能有两个备用源对着同一张表（如腾讯的两个接口）：范围合起来说一次。 */
const parts = hit => [...new Set(hit.map(h => h.part || '整张'))].join('、')

/** 三种看法：[地址里的 v, 名字]。 */
const VIEWS = [['', '规范表从哪来'], ['src', '来源表去了哪'], ['left', '没进规范层的']]
const MANY = 6   // 一格里先列几张，多的点开再看
const DENY = '没有权限'
/** 没进规范层的，再分三种看：[地址里的 p, 名字, 哪些算]。 */
const PARTS = [['', '全部', () => true], ['whole', '整张没放', x => x.part === '整张表'], ['some', '一部分没放', x => x.part !== '整张表' && x.part !== DENY], ['deny', '没有权限，没取', x => x.part === DENY]]

export function sourcesQuery(query) {
  const p = new URLSearchParams(query ?? ''), v = p.get('v') ?? ''
  return { v: VIEWS.some(x => x[0] === v) ? v : '', p: v === 'left' && PARTS.some(x => x[0] === p.get('p')) ? p.get('p') : '', q: p.get('q') ?? '' }
}
export const sourcesHref = f => { const p = new URLSearchParams(Object.entries(f).filter(x => x[1])).toString(); return `#/sources${p ? `?${p}` : ''}` }

/**
 * 照看法和搜的字挑出要列的：'' 规范表和应用表，src 来源表，left 没进规范层的那些。
 * 搜的字可以是中文名，也可以是接口名、表名；写了来源的名字，用到它的规范表都算。
 */
export function lineage(index, f) {
  const byId = new Map(index.tables.map(t => [t.id, t])), ws = f.q.trim().toLowerCase().split(/\s+/).filter(Boolean)
  const said = ids => (ids ?? []).map(id => `${id} ${byId.get(id)?.name ?? ''}`).join(' '), hit = text => { const s = text.toLowerCase(); return ws.every(w => s.includes(w)) }
  if (f.v === 'left') { const of = (PARTS.find(x => x[0] === f.p) ?? PARTS[0])[2]; return (index.left ?? []).filter(x => of(x) && hit(`${x.api} ${x.name} ${x.big} ${x.small} ${x.what} ${x.part}`)) }
  const own = f.v === 'src' ? t => t.layer === '贴源层' : t => t.layer !== '贴源层'
  return index.tables.filter(t => own(t) && hit(`${t.id} ${t.name} ${said(t.from)} ${f.v === 'src' ? said(t.into) : ''}`))
}

export function renderSources(main, state, query = '') {
  const { index } = state, byId = new Map(index.tables.map(t => [t.id, t]))
  const front = index.tables.filter(t => t.layer === '规范层'), raw = index.tables.filter(t => t.layer === '贴源层'), used = raw.filter(t => t.into?.length), left = index.left ?? [], whole = left.filter(PARTS[1][2]), deny = left.filter(PARTS[3][2]), kinds = PARTS.map(([p, label, of]) => [p, label, left.filter(of).length]).filter(x => x[2])
  let f = sourcesQuery(query), gen = 0
  const input = el('input', { id: 'src-q', type: 'text', value: f.q, placeholder: '表名、接口名，比如 融资融券、daily', 'aria-label': '在这里面找', autocomplete: 'off', spellcheck: 'false' })
  let timer = 0
  input.addEventListener('input', e => { if (!e.isComposing) { clearTimeout(timer); timer = setTimeout(() => set({ q: input.value }), 120) } })
  input.addEventListener('compositionend', () => set({ q: input.value }))
  const tabs = el('div', { class: 'tabs', role: 'group', 'aria-label': '怎么看' }), count = el('span', { class: 'count', role: 'status' }), say = el('p', { class: 'say-1' }), some = el('div', { class: 'seg lin-p', role: 'group', 'aria-label': '只看哪一种' }), body = el('div', { class: 'lin' })
  main.replaceChildren(
    el('h1', { class: 'ttl', tabindex: '-1' }, `${num(front.length)} 张规范表，都从 tushare 的 ${num(used.length)} 张来源表做出来`),
    el('ol', { class: 'flow', 'aria-label': '数据怎么走' },
      step('贴源层', raw.length, '来源给什么存什么，一个字不改', '#/tables?by=src'), step('规范层', front.length, '改成万得的表名、列名和单位', '#/tables'), step('应用层', index.tables.filter(t => t.layer === '应用层').length, '看板要用、规范层没有现成的再算一步', '#/tables?by=app')),
    tabs, say, el('form', { class: 'filter', role: 'search', onsubmit: e => e.preventDefault() }, el('label', { class: 'search' }, icon('search'), input), count), some, body, ...rules(index), spare(index))
  draw()
  return { filter(q) { f = sourcesQuery(q); draw() } }

  function step(name, n, what, href) { return el('li', {}, el('a', { href }, el('b', {}, name), el('i', {}, `${num(n)} 张`), el('span', {}, what))) }

  function set(patch) {
    f = { ...f, ...patch }
    history.replaceState(history.state, '', sourcesHref(f))
    dispatchEvent(new CustomEvent('eaqs-moved'))
    draw()
  }

  function draw() {
    if (document.activeElement !== input) input.value = f.q
    keepFocus(tabs, () => tabs.replaceChildren(...VIEWS.map(([v, label]) => el('button', { type: 'button', 'data-focus': `v-${v}`, 'aria-pressed': String(f.v === v), onclick: () => set({ v, p: '' }) }, label))))
    some.hidden = f.v !== 'left' || kinds.length < 3
    if (!some.hidden) keepFocus(some, () => some.replaceChildren(...kinds.map(([p, label, n]) => el('button', { type: 'button', 'data-focus': `p-${p}`, 'aria-pressed': String(f.p === p), onclick: () => set({ p }) }, label, el('small', {}, num(n))))))
    say.textContent = { '': '一行一张表，右边是它用到的来源表。点来源表能看原始数据。', src: '一行一张来源表，右边是用它做出来的规范表。标「没用上」的只留在贴源层。',
      left: `来源里有、规范层里没放的：${num(whole.length)} 张整张没放，${num(left.length - whole.length - deny.length)} 处只有一部分没放${deny.length ? `，另外 ${num(deny.length)} 个接口没有权限，没取` : ''}。名字能点的，点进去看来源的原始数据；标「还没有数据」的，库里还没有。` }[f.v]
    const list = lineage(index, f), words = f.q.trim().toLowerCase().split(/\s+/).filter(Boolean), me = ++gen
    count.textContent = `${num(list.length)} ${f.v === 'left' ? '条' : '张'}`
    if (!list.length) return void body.replaceChildren(el('div', { class: 'empty' }, el('p', {}, `没有名字里有「${f.q}」的`), el('button', { type: 'button', class: 'btn', onclick: () => { input.value = ''; set({ q: '', p: '' }) } }, '看全部')))
    const heads = { '': ['规范表', '从哪几张来源表来', '来源抓取，转进规范层（北京时间）'], src: ['来源表', '做成了哪几张表', '来源抓取（北京时间）'], left: ['来源表', '没放的是什么', '为什么没放，有没有别的能用'] }[f.v], line = { '': made, src: went, left: out }[f.v]
    const tbody = el('tbody'), jobs = [...list], fill = n => tbody.append(...jobs.splice(0, n).map(x => line(x, words)))
    fill(40)
    body.replaceChildren(el('table', { class: `t-lin v-${f.v || 'norm'}` }, el('caption', { class: 'sr' }, VIEWS.find(x => x[0] === f.v)[1]), el('thead', {}, el('tr', {}, heads.map(h => el('th', { scope: 'col' }, h)))), tbody))
    if (document.activeElement !== input) fade(body)
    const step = () => { if (me !== gen || !body.isConnected || !jobs.length) return; fill(60); nextFrame().then(step) }
    nextFrame().then(step)
    announce(`${num(list.length)} 条`)
  }

  /** 一串表的名字，点了进那张表。多的先收着。 */
  function names(ids, words) {
    const one = id => el('li', {}, el('a', { href: tableHref(id) }, marked(byId.get(id)?.name ?? id, words)), el('code', {}, marked(id, words)))
    const all = ids ?? [], hit = words.length ? [...all].sort((a, b) => match(b, words) - match(a, words)) : all
    const ul = el('ul', { class: 'chain' }, hit.slice(0, MANY).map(one))
    return all.length > MANY + 1 ? [ul, el('button', { type: 'button', class: 'lk', onclick: e => { ul.append(...hit.slice(MANY).map(one)); e.currentTarget.remove() } }, `还有 ${num(all.length - MANY)} 张`)] : [el('ul', { class: 'chain' }, hit.map(one))]
  }
  function match(id, words) { const s = `${id} ${byId.get(id)?.name ?? ''}`.toLowerCase(); return words.filter(w => s.includes(w)).length }
  function head(t, words) { return el('th', { scope: 'row' }, el('a', { class: 'tname', href: tableHref(t.id) }, marked(t.name, words)), el('span', { class: 'sub-1' }, el('code', {}, marked(t.id, words))), t.layer === '贴源层' ? null : layerTag(t)) }

  function made(t, words) {
    const got = fetchedOf(t)
    return el('tr', {}, head(t, words), el('td', {}, names(t.from, words)), el('td', { class: 'at' }, got ? el('span', {}, `抓 ${timeText(got)}`) : null, t.loaded ? el('span', {}, `转 ${timeText(t.loaded)}`) : null, got ? null : el('small', {}, t.layer === '应用层' ? '从规范表算，不抓来源' : '试算的，没记抓取时间')))
  }
  function went(t, words) {
    const rest = left.filter(x => x.api === t.id)
    return el('tr', {}, head(t, words), el('td', {}, t.into?.length ? names(t.into, words) : el('b', { class: 'off' }, '没用上'), rest.length ? el('p', { class: 'muted' }, rest.map(x => (x.part === '整张表' ? `${x.why}。` : `${x.part.replace('部分', '有些')}没放：${x.what}。`)).join('')) : null),
      el('td', { class: 'at' }, t.asked ? el('span', {}, timeText(t.asked)) : el('small', {}, t.rows ? '没有记录' : '还没有下载'), t.last ? el('small', {}, `数据到 ${day(t.last)}`) : null))
  }
  function out(x, words) {
    const t = byId.get(x.api)
    return el('tr', {}, el('th', { scope: 'row' }, t ? el('a', { class: 'tname', href: tableHref(x.api) }, marked(x.name, words)) : el('span', { class: 'tname' }, marked(x.name, words)), el('span', { class: 'sub-1' }, el('code', {}, marked(x.api, words))), el('span', { class: 'src lay trial' }, x.part), t && !t.rows ? el('span', { class: 'src lay trial' }, '还没有数据') : null),
      el('td', {}, el('p', { class: 'clip', title: x.what }, marked(x.what, words))), el('td', {}, el('p', {}, `${x.why}。`), x.use ? el('p', { class: 'muted' }, `能用的：${x.use}。`) : el('p', { class: 'muted' }, x.have === '没有' ? '规范层里没有别的能代替。' : x.part === DENY ? `${x.have}。` : `规范层里${x.have}。`)))
  }
}

/** 不是 tushare 的那几张、来源规则。 */
function rules(index) {
  const others = index.tables.filter(t => t.layer === '贴源层' && t.source_id !== 'tushare'), fo = index.summary.failover ?? []
  return [el('section', { class: 'blk', 'aria-labelledby': 'src-alt' }, el('h2', { id: 'src-alt' }, '不是 tushare 的'),
    others.length ? el('ul', { class: 'plain' }, others.map(t => el('li', {}, el('a', { class: 'tname', href: tableHref(t.id) }, t.name), `　${t.source}。只留在贴源层，没有放进规范层${t.last ? `，数据到 ${day(t.last)}` : ''}。`))) : el('p', { class: 'muted' }, '没有。')),
  el('section', { class: 'blk', 'aria-labelledby': 'src-rule' }, el('h2', { id: 'src-rule' }, '来源规则：tushare 为准，可替换，不可混用'),
    el('ul', { class: 'plain dots' }, el('li', {}, 'tushare 能取的数，只用 tushare 的；两家的数不放进同一张表。'),
      el('li', {}, '要换来源时，换的是贴源层那张表和它的转换方法，规范层的表名、列名、单位都不动，看板和取数代码不用改。'),
      el('li', {}, '取数失败不等于换来源：重试、晚些再取、第二天补，不会自己拿别家的数填上。'),
      el('li', {}, fo.length ? `现在临时换了来源的：${fo.join('；')}` : '现在没有哪张表临时换了来源。')))]
}

/** 哪家机构有哪张来源表的数据：都还只是候选，收起来。 */
function spare(index) {
  const list = index.tables.filter(t => t.backup).map(t => ({ t, list: backups(t.backup) })), makers = new Map()
  if (!list.length) return ''
  for (const { t, list: l } of list) for (const [org, code, api] of l) {
    const at = makers.get(org) ?? makers.set(org, new Map()).get(org)
    at.set(t.id, [...(at.get(t.id) ?? []), { code, api, part: partOf(api, t.id) }])
  }
  return el('details', { class: 'disc blk' }, el('summary', {}, `tushare 取不到时，别家有没有：${num(list.length)} 张来源表找到了候选（都还没有建）`),
    el('ul', { class: 'spare-l plain' }, list.map(({ t, list: l }) => el('li', {}, el('a', { href: tableHref(t.id), class: 'tname' }, t.name),
      el('span', { class: 'muted' }, ` ${[...new Set(l.map(x => x[0]))].map(org => { const hit = makers.get(org).get(t.id); return `${org}${hit.every(h => h.part) ? `（${parts(hit)}）` : ''}` }).join('、')}`)))))
}
