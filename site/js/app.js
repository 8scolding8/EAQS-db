// EAQS-db 数据库看板（第二版计划第四节）：纯静态网页，读网页旁边 data/ 里的站点数据和 Parquet。
// 页面地址：#/（数据目录，可带 ?q= 等筛选）· #/t/<编号>（数据集详情）· #/quality · #/sources · #/mcp。
import { Database } from './eaqs-data.js'
import { el, icon, failure, day, scrollables, keepFocus } from './ui.js'
import { sweep } from './chart.js'
import { renderCatalog } from './views/catalog.js'
import { renderDetail } from './views/detail.js'
import { renderQuality } from './views/quality.js'
import { renderSources } from './views/sources.js'
import { renderMcp } from './views/mcp.js'

const db = new Database('data/')
const main = document.getElementById('main')
let index = null
let first = true

for (const slot of document.querySelectorAll('[data-icon]')) slot.replaceWith(icon(slot.dataset.icon, 'ni'))

// 内容变了（换页、试运行出结果、展开折叠）或窗口变了，重新看哪些表格要横滑
let frame = 0
const refit = () => { cancelAnimationFrame(frame); frame = requestAnimationFrame(() => scrollables(main)) }
// 图表区里的变化（ECharts 的提示框随鼠标改写）不算：否则鼠标在图上每动一下都要把所有表格量一遍
new MutationObserver(list => { if (list.some(m => !m.target.closest?.('.chart'))) refit() })
  .observe(main, { childList: true, subtree: true, attributes: true, attributeFilter: ['open'] })
window.addEventListener('resize', refit)

export function parse(hash) {
  const h = (hash ?? '').replace(/^#/, '')
  if (!h || h === '/' || h.startsWith('/?')) return { view: 'catalog', query: h.startsWith('/?') ? h.slice(2) : '' }
  const m = /^\/t\/([^?#]+)/.exec(h)
  if (m) return { view: 'detail', id: decodeURIComponent(m[1]) }
  if (h === '/quality') return { view: 'quality' }
  if (h === '/sources') return { view: 'sources' }
  if (h === '/mcp') return { view: 'mcp' }
  return { view: 'catalog', query: '' }
}

const TITLES = { catalog: '数据目录', quality: '更新与质量', sources: '来源一览', mcp: 'MCP 配置指南' }

// 当前页 aria-current="page"；详情页时「数据目录」是它的上一级，标 aria-current="true"（窄屏底栏没有「当前表」那一格，就亮「目录」）
function mark(route, name) {
  for (const a of document.querySelectorAll('[data-nav]')) {
    const nav = a.dataset.nav
    const page = route.view === 'detail' ? nav === 'table' : nav === route.view
    const parent = route.view === 'detail' && nav === 'catalog'
    if (page) a.setAttribute('aria-current', 'page')
    else if (parent) a.setAttribute('aria-current', 'true')
    else a.removeAttribute('aria-current')
  }
  const sub = document.querySelector('[data-nav="table"]')
  if (sub) {
    sub.hidden = route.view !== 'detail'
    if (route.view === 'detail') {
      sub.href = `#/t/${encodeURIComponent(route.id)}`
      sub.querySelector('.cur').textContent = name ?? route.id
    }
  }
}

async function route() {
  if (!index) return
  const r = parse(location.hash)
  const name = r.view === 'detail' ? index.tables.find(t => t.id === r.id)?.name : null
  mark(r, name)
  document.title = `${r.view === 'detail' ? (name ?? r.id) : TITLES[r.view]} · EAQS-db 数据库看板`
  if (r.view === 'catalog') renderCatalog(main, index, r.query)
  else if (r.view === 'detail') await renderDetail(main, db, index, r.id)
  else if (r.view === 'quality') renderQuality(main, index)
  else if (r.view === 'sources') await renderSources(main, db, index)
  else await renderMcp(main)
  sweep()   // 换页后释放不在页面上的图
  if (!first) {
    window.scrollTo(0, 0)
    main.querySelector('h1')?.focus({ preventScroll: true })
  }
  first = false
}

// 「下载原文件」这类下拉（details.menu）：Esc 收起并把焦点还给按钮；点到别处也收起
document.addEventListener('keydown', e => {
  if (e.key !== 'Escape') return
  const open = document.activeElement?.closest?.('details.menu[open]')
  if (open) { open.open = false; open.querySelector('summary')?.focus() }
})
document.addEventListener('click', e => {
  for (const d of document.querySelectorAll('details.menu[open]')) if (!d.contains(e.target)) d.open = false
})

// 「跳到正文」不改地址（改了地址就成了另一个页面），焦点进本页标题
document.querySelector('.skip')?.addEventListener('click', e => {
  e.preventDefault()
  ;(main.querySelector('h1') ?? main).focus()
})

let last = location.hash
window.addEventListener('hashchange', () => {
  // 只认 #/ 开头的页面地址；别的锚点（如 #main）不换页
  if (location.hash && location.hash !== '#' && !location.hash.startsWith('#/')) return
  // 同一页里只改筛选条件（目录页的 ?q= 等）时不回到顶部、不抢焦点
  const before = parse(last), now = parse(location.hash)
  last = location.hash
  if (before.view === 'catalog' && now.view === 'catalog') {
    // 点分类、校验格这类链接后整页重画：焦点放回同一个链接；链接没了（如「清除条件」）就给搜索框
    keepFocus(main, () => renderCatalog(main, index, now.query), '#q')
    return
  }
  route()
})

async function boot() {
  try {
    index = await db.index()
  } catch (err) {
    main.replaceChildren(el('header', { class: 'vh' }, el('h1', {}, 'EAQS-db 数据库看板')),
      failure(`读不到站点数据（data/_site/index.json）：${err.message}`, () => location.reload()))
    return
  }
  for (const slot of document.querySelectorAll('[data-fill="end"]')) slot.textContent = day(index.summary.data_end)
  await route()
}

boot()
