// EAQS-db 数据库看板：纯静态网页，读网页旁边 data/ 里的站点数据和 Parquet。
// 页面地址：#/ 首页 · #/?q=… 搜索 · #/c/<分类> · #/i/<表.字段>/<代码> 一个数 · #/i/<表.字段>/all 全部股票（/list 我的名单）· #/t/<表>?f=<字段> 一张表 · #/tables 全部数据表 · #/quality · #/sources。
import { Database } from './eaqs-data.js'
import { el, failure, scrollables, day } from './ui.js'
import { sweep } from './chart.js'
import { model } from './model.js'
import { createState, isStock, itemHref, manyHref, itemOf } from './state.js'
import { createShell } from './shell.js'
import { createHints } from './hint.js'
import { perStock } from './finder.js'
import { createFresh, stampOf, EVERY } from './fresh.js'
import { renderHome } from './views/home.js'
import { renderFind } from './views/find.js'
import { renderTheme } from './views/theme.js'
import { renderItem } from './views/item.js'
import { renderMany } from './views/many.js'
import { renderTables } from './views/tables.js'
import { renderDetail } from './views/detail.js'
import { renderQuality } from './views/quality.js'
import { renderSources } from './views/sources.js'

const db = new Database('data/')
const main = document.getElementById('main')
const still = matchMedia('(prefers-reduced-motion: reduce)')
let index = null, state = null, shell = null, page = null

// 内容变了（换页、试运行出结果、展开折叠）或窗口变了，重新看哪些表格要横滑
let frame = 0
const refit = () => { cancelAnimationFrame(frame); frame = requestAnimationFrame(() => scrollables(main)) }
// 图表区里的变化（ECharts 的提示框随鼠标改写）不算：否则鼠标在图上每动一下都要把所有表格量一遍
new MutationObserver(list => { if (list.some(m => !m.target.closest?.('.chart, .plot, .long'))) refit() })
  .observe(main, { childList: true, subtree: true, attributes: true, attributeFilter: ['open'] })
let resized = 0
window.addEventListener('resize', () => { refit(); clearTimeout(resized); resized = setTimeout(() => page?.resize?.(), 120) })

const dec = s => { try { return decodeURIComponent(s) } catch { return s } }
export function parse(hash) {
  const h = (hash ?? '').replace(/^#/, ''), [path, query = ''] = h.split(/\?(.*)/s), part = path.split('/').slice(1).map(dec), p = new URLSearchParams(query)
  if (part[0] === 'c' && part[1]) return { view: 'theme', name: part[1] }
  if (part[0] === 'i' && part[1] && (part[2] === 'all' || part[2] === 'list')) return { view: 'many', key: part[1], scope: part[2], at: Object.fromEntries(p) }
  if (part[0] === 'i' && part[1]) return { view: 'item', key: part[1], code: part[2] || null }
  if (part[0] === 't' && part[1]) return { view: 'table', id: part[1], field: p.get('f'), at: { k: p.get('k'), d: p.get('d'), q: p.get('q'), n: p.get('n'), v: p.get('v') } }
  if (['tables', 'quality', 'sources'].includes(part[0])) return { view: part[0], query }
  // 旧版的链接：首页带分类、频率这些条件的，都是在挑表
  if (['g', 'role', 'freq', 'level', 'kind', 'data'].some(k => p.has(k))) return { view: 'tables', query }
  if (p.get('q')?.trim()) return { view: 'find', q: p.get('q') }
  return part[0] ? { view: 'lost', path } : { view: 'home' }
}

const NAMES = { home: '找一个数', tables: '全部数据表', quality: '数据质量', sources: '数据来源' }
const ABOVE = { find: 'home', theme: 'home', item: 'home', many: 'home', table: 'tables' }   // 不在导航里的页，亮它的上一级

// 换页编号：读得慢的页面读完以后先看自己还是不是当前页，已经换走就不再写页面（否则晚到的内容会盖掉新页）
let turn = 0, shown = null

async function route({ typing = false } = {}) {
  if (!shell) return   // 目录、搜索框还没备好就换了地址：备好以后会自己走一遍
  const me = ++turn, alive = () => me === turn, r = parse(location.hash), view = r.view === 'home' && !state.items.length ? 'tables' : r.view
  for (const a of document.querySelectorAll('[data-nav]')) {
    if (a.dataset.nav === view) a.setAttribute('aria-current', 'page')
    else if (a.dataset.nav === ABOVE[view]) a.setAttribute('aria-current', 'true')
    else a.removeAttribute('aria-current')
  }
  document.body.dataset.view = view
  page = null
  // 链接里带着股票代码、名单还没读来（别人发来的链接）：先把名单读来，免得标题里只有一串代码
  if (view === 'item' && r.code && state.nameOf(r.code) === r.code && /^\d{6}\.(SH|SZ|BJ)$/.test(r.code)) { await state.people(); if (!alive()) return }
  if (view === 'item' && !r.code) {   // 没说看谁：说的是一种数的，直接去全部的那一页
    const c = itemOf(state, r.key, null)
    if (c?.every && c.all) return location.replace(manyHref(c))
  }
  if (view === 'item' && r.code) {
    // 600519、600519.sh、sh600519、后缀写错的：六位数对得上哪只就是哪只
    const six = /^(?:[a-z]{2}\.?)?(\d{6})(?:\.[a-z]{2})?$/i.exec(r.code)?.[1], c = itemOf(state, r.key, null)
    if (six && c && perStock(c) && !isStock(r.code) || six && c && perStock(c) && state.nameOf(r.code) === r.code) {
      await state.people()
      if (!alive()) return
      const real = state.finder.stocks(six)[0]?.code
      if (real && real !== r.code) return location.replace(itemHref(c, real))
    }
  }
  sync(r, view)
  const draw = { home: () => renderHome(main, state), find: () => renderFind(main, state, r.q, shell.follow), theme: () => renderTheme(main, state, r.name), item: () => renderItem(main, state, r.key, r.code, alive), many: () => renderMany(main, state, r.key, r.scope, r.at, alive),
    tables: () => renderTables(main, state, r.query ?? ''), table: () => renderDetail(main, state, r.id, r.field, alive, r.at), quality: () => renderQuality(main, state, r.query ?? ''), sources: () => renderSources(main, state, r.query ?? ''),
    lost: () => { main.replaceChildren(el('div', { class: 'void' }, el('h1', { class: 'none', tabindex: '-1' }, '没找到'), el('p', { class: 'why-1' }, `地址里的「${dec(r.path)}」对不上任何一页，可能写错了，或者少了一截。`), el('p', { class: 'acts' }, el('a', { class: 'btn primary', href: '#/' }, '回首页')))) } }[view]
  const soon = Promise.resolve(draw())
  title(view, r)
  if (!typing) appear()
  shown = { hash: location.hash, view }
  const got = await soon
  if (!alive()) return
  page = got ?? null
  title(view, r)
  sweep()   // 换页后释放不在页面上的图
}
/** 标签页的名字：页面标题里的字，不算标题旁边的按钮。 */
const heading = h1 => [...(h1?.childNodes ?? [])].filter(n => n.nodeName !== 'BUTTON' && !n.classList?.contains('lay')).map(n => n.textContent.trim()).filter(Boolean).join(' ')
const title = (view, r) => { document.title = `${view === 'find' ? `搜「${r.q.trim()}」` : NAMES[view] ?? heading(main.querySelector('h1'))} · EAQS-db 数据库看板` }   // 搜索页先画一遍、名单读来再画一遍，标题跟着搜的字走，不看画到哪一步

/** 顶上的搜索框、分类跟着这一页走。 */
function sync(r, view) {
  const c = view === 'item' ? itemOf(state, r.key, r.code) : view === 'many' ? itemOf(state, r.key, null) : null
  shell.sync({ q: r.q ?? '', theme: view === 'theme' ? [r.name] : c ? [c.theme] : view === 'table' ? state.finder.themesOf(r.id) : [], quiet: ['tables', 'quality', 'sources'].includes(view) })
}

// ---------------------------------------------------------------- 换页时的动静：新的一页淡入；点的那个数从原来的位置长大，眼睛不用重新找

let from = null
function appear() {
  if (still.matches) { from = null; return }
  const big = main.querySelector('.hold .big b')
  if (shown && shown.view !== 'home' || big) main.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 180, easing: 'ease-out' })
  if (from && big) {
    const to = big.getBoundingClientRect(), k = from.height / to.height
    big.animate([{ transform: `translate(${from.left - to.left}px, ${from.top - to.top}px) scale(${k})` }, { transform: 'none' }], { duration: 340, easing: 'cubic-bezier(.2,.8,.2,1)' })
  }
  from = null
}
main.addEventListener('click', e => {
  const a = e.target.closest('a.row, a.hit')
  if (!a || e.metaKey || e.ctrlKey || e.shiftKey) return
  from = a.querySelector('.v b, .big b')?.getBoundingClientRect() ?? null
})

// ---------------------------------------------------------------- 「跳到正文」、下拉

document.addEventListener('keydown', e => {
  if (e.key !== 'Escape' || e.defaultPrevented) return
  const on = document.activeElement, open = on?.closest?.('details.menu[open]')
  if (open) { open.open = false; open.querySelector('summary')?.focus(); return }
  // 点开看完，按 Esc 退回刚才那一页。有弹层开着、正在框里打字时，Esc 归它们用
  if (document.querySelector('[aria-expanded="true"][aria-controls$="-pop"]') || /^(INPUT|SELECT|TEXTAREA)$/.test(on?.tagName ?? '')) return
  const { view } = shown ?? {}
  if (!['item', 'many', 'theme', 'table', 'find'].includes(view)) return
  if (seen.has(entry - 1)) history.back()
  else location.hash = view === 'table' ? '#/tables' : '#/'
})
document.addEventListener('click', e => { for (const d of document.querySelectorAll('details.menu[open]')) if (!d.contains(e.target)) d.open = false })
// 「跳到正文」不改地址（改了地址就成了另一个页面），焦点进本页标题
document.querySelector('.skip')?.addEventListener('click', e => { e.preventDefault(); (main.querySelector('h1') ?? main).focus() })

// ---------------------------------------------------------------- 后退、前进时回到离开时的位置

// 浏览器自己的还原要等高度够，长清单是一段一段补出来的，所以自己管：每个历史记录编一个号，离开时按号记住滚到哪；
// 回来时等页面长到够高再滚过去，这期间人一动就不抢了
history.scrollRestoration = 'manual'
const seen = new Map()
let entry = 0, serial = Date.now()
function enter() {   // 返回 true：这个历史记录来过（后退、前进、刷新）
  const known = history.state?.eaqs
  if (!known) history.replaceState({ ...history.state, eaqs: ++serial }, '')
  entry = history.state.eaqs
  return !!known
}
const revisit = enter()
window.addEventListener('pagehide', () => { try { sessionStorage.setItem('eaqs-at', JSON.stringify([entry, scrollY])) } catch { /* 存不了就从头看 */ } })   // 刷新、去了别的网站再回来
async function comeBack(y) {
  let stop = false
  const quit = () => { stop = true }, kinds = ['wheel', 'pointerdown', 'keydown', 'touchstart']
  for (const k of kinds) window.addEventListener(k, quit, { once: true, passive: true })
  const me = turn, until = performance.now() + 3000
  while (!stop && me === turn && performance.now() < until && (document.documentElement.scrollHeight < y + innerHeight || main.querySelector('[aria-busy="true"]'))) await new Promise(requestAnimationFrame)
  for (const k of kinds) window.removeEventListener(k, quit)
  if (!stop && me === turn) window.scrollTo(0, y)
}
/** 回来以后，刚才点开的那一行亮一下，焦点也放回去。 */
function mark(was) {
  const a = [...main.querySelectorAll('a.row, a.tname, .tabsl a, a.hit, .ans .btn')].find(x => x.getAttribute('href') === was)
  if (!a) return
  a.focus({ preventScroll: true })
  a.classList.add('was')
  setTimeout(() => a.classList.remove('was'), 1400)
}

/** 搜索框打字时换地址：push 占一条历史，否则只改地址。 */
function go(href, push) {
  if (push) { seen.set(entry, scrollY); history.pushState({}, '', href); enter() } else history.replaceState(history.state, '', href)
  last = location.hash
  route({ typing: !push })
  window.scrollTo(0, 0)
}

let last = location.hash
window.addEventListener('hashchange', async () => {
  // 只认 #/ 开头的页面地址；别的锚点（如 #main）不换页
  if (location.hash && location.hash !== '#' && !location.hash.startsWith('#/')) return
  if (location.hash === last) return
  const was = last
  last = location.hash
  seen.set(entry, scrollY)
  const back = enter(), y = back ? seen.get(entry) ?? 0 : 0
  // 全部数据表、数据质量里只改筛选条件：不回到顶部、不抢焦点
  if (['tables', 'quality', 'sources'].includes(parse(last).view) && parse(was).view === parse(last).view && page?.filter) { page.filter(parse(last).query ?? ''); return }
  const done = route()
  window.scrollTo(0, 0)
  if (document.activeElement === document.body || !document.activeElement?.closest('.ask')) main.querySelector('h1')?.focus({ preventScroll: true })
  await done
  if (back) { if (y > 0) await comeBack(y); mark(was) }
})
window.addEventListener('eaqs-again', () => { route(); window.scrollTo(0, 0) })   // 地址没变、内容要重来：名单贴好了
window.addEventListener('eaqs-moved', () => { last = location.hash })   // 全部数据表、数据质量里打字、勾选时只改了地址
window.addEventListener('popstate', () => {
  // 搜索框里打字用 pushState 换的地址，退回来时浏览器不发 hashchange 的那几种情况在这里补
  setTimeout(() => { if (location.hash !== last && (!location.hash || location.hash.startsWith('#/'))) window.dispatchEvent(new HashChangeEvent('hashchange')) }, 0)
})

/** 数据库更新以后，开着的页面自己换上：没人在用就直接刷新（地址不变，回到原来的位置），有人在用就在顶上放一行，点了再换。 */
function keepFresh() {
  const bar = document.getElementById('fresh')
  const fresh = createFresh({
    was: stampOf(index),
    look: () => db.latest(),
    swap: () => location.reload(),
    offer: next => {
      if (!bar.hidden) return
      bar.replaceChildren(el('span', {}, '数据库刚更新过，数据到 ', el('b', {}, day(next.summary?.data_end))), el('button', { type: 'button', class: 'btn sm', onclick: () => location.reload() }, '换上新的数'))
      bar.hidden = false
    },
  })
  for (const k of ['pointerdown', 'keydown', 'wheel', 'touchstart']) window.addEventListener(k, fresh.touch, { passive: true })
  setInterval(() => fresh.look(true), EVERY)
  document.addEventListener('visibilitychange', () => { if (!document.hidden) fresh.look() })
}

async function boot() {
  if (parse(location.hash).view === 'table') db.warm()   // 直接打开一张表的：读数的线程先起来，不等目录
  try {
    index = await db.index()
    state = await createState(db, index)
  } catch (err) {
    index = null
    main.replaceChildren(el('h1', { class: 'ttl' }, 'EAQS-db 数据库看板'), failure(`读不到站点数据（data/_site/index.json）：${err.message}`, () => location.reload()))
    return
  }
  shell = createShell(state, go)
  createHints()
  keepFresh()
  if (!model(index).pilot) for (const slot of document.querySelectorAll('[data-pilot]')) slot.hidden = true   // 历史补全以后自己消失
  await route()
  if (revisit) try { const [id, y] = JSON.parse(sessionStorage.getItem('eaqs-at')) ?? []; if (id === entry && y > 0) comeBack(y) } catch { /* 没有记录就从头看 */ }
}

boot()
