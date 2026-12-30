// 看板网页的公共部件：建节点、图标、标签、提示、复制、格式化、播报。
// 视觉规则见 docs/看板设计.md。

import { STATES, LAYERS, stageText } from './model.js'
import { timeText } from './track.js'

/** 建一个节点。attrs：class、普通属性；on 开头且值是函数的挂事件；值为 false、null、undefined 的不写。 */
export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag)
  for (const [k, v] of Object.entries(attrs ?? {})) {
    if (v === false || v === null || v === undefined) continue
    if (k.startsWith('on') && typeof v === 'function') node.addEventListener(k.slice(2), v)
    else if (k === 'dataset') Object.assign(node.dataset, v)
    else node.setAttribute(k, v === true ? '' : String(v))
  }
  // 代码、字段名、接口名不让浏览器的自动翻译改（翻成别的字就对不上了）
  if (tag === 'code' || tag === 'pre' || /(^|\s)tid(\s|$)/.test(attrs?.class ?? '')) node.setAttribute('translate', 'no')
  append(node, children)
  return node
}

export function append(node, children) {
  for (const c of children.flat(Infinity)) {
    if (c === null || c === undefined || c === false) continue
    node.append(c instanceof Node ? c : document.createTextNode(String(c)))
  }
  return node
}

// 1.5px 描边的内联图标（不用 emoji 和文字符号当图标）
const PATHS = {
  // 状态的形状与全库图右边三道记号相同：勾、实心三角、叉、空心圈、短横
  ok: '<path d="M3 8.6l3.2 3.2L13 4.8"/>',
  warn: '<path d="M8 2.4l6.4 11.2H1.6z" fill="currentColor" stroke="none"/>',
  fail: '<path d="M4 4l8 8M12 4l-8 8"/>',
  void: '<circle cx="8" cy="8" r="4.6"/>',
  todo: '<path d="M3.5 8h9"/>',
  none: '<circle cx="8" cy="8" r="4.6"/>',
  left: '<path d="M10 3.5L5.5 8l4.5 4.5"/>',
  pause: '<circle cx="8" cy="8" r="6.25"/><path d="M6.6 5.6v4.8M9.4 5.6v4.8"/>',
  search: '<circle cx="7" cy="7" r="4.5"/><path d="M10.4 10.4l3.4 3.4"/>',
  copy: '<rect x="5.5" y="5.5" width="8" height="8" rx="1.5"/><path d="M10.5 3.5v-.5a1 1 0 0 0-1-1h-6a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h.5"/>',
  download: '<path d="M8 2.5v7.5M4.8 7l3.2 3.2L11.2 7M3 13.5h10"/>',
  chart: '<path d="M2.5 13.5h11"/><path d="M3.5 11l3-3.5 2.5 2 4-5"/>',
  link: '<path d="M9.5 2.5h4v4M13.5 2.5L7.5 8.5"/><path d="M12 9.5v3a1 1 0 0 1-1 1H3.5a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1h3"/>',
  star: '<path d="M8 2.2l1.8 3.7 4 .6-2.9 2.8.7 4L8 11.4l-3.6 1.9.7-4L2.2 6.5l4-.6z"/>',
  right: '<path d="M6 3.5l4.5 4.5L6 12.5"/>',
  down: '<path d="M3.5 6l4.5 4.5L12.5 6"/>',
  info: '<circle cx="8" cy="8" r="6.25"/><path d="M8 7.2v3.6M8 5.2v.2"/>',
  catalog: '<rect x="2.5" y="2.5" width="11" height="11" rx="1.5"/><path d="M2.5 6.2h11M6.2 6.2v7.3"/>',
  table: '<path d="M3 4.5h10M3 8h10M3 11.5h10"/>',
  quality: '<path d="M8 1.8l5 2v4.1c0 3-2.1 5.2-5 6.3-2.9-1.1-5-3.3-5-6.3V3.8z"/><path d="M5.6 8.1l1.7 1.7 3.2-3.3"/>',
  sources: '<circle cx="4" cy="4" r="1.8"/><circle cx="12" cy="4" r="1.8"/><circle cx="8" cy="12.2" r="1.8"/><path d="M5.2 5.4l2 5M10.8 5.4l-2 5"/>',
  plug: '<path d="M6 2.5v3M10 2.5v3M4 5.5h8v2.2a4 4 0 0 1-8 0z"/><path d="M8 11.7v2"/>',
  play: '<path d="M5 3.2l7.5 4.8L5 12.8z"/>',
  close: '<path d="M4 4l8 8M12 4l-8 8"/>',
  menu: '<path d="M2.5 4.5h11M2.5 8h11M2.5 11.5h11"/>',
  filter: '<path d="M2.5 3.5h11l-4.3 5v4.5l-2.4-1.2V8.5z"/>',
}

/** 建一个 SVG 节点。命名空间从一个现成的 svg 上取，代码里不写网址（网页不连任何外部地址，静态检查按网址查）。 */
let svgNS = null
export function svg(tag, attrs = {}, parent = null, text = null) {
  if (!svgNS) {
    const t = document.createElement('template')
    t.innerHTML = '<svg></svg>'
    svgNS = t.content.firstElementChild.namespaceURI
  }
  const e = document.createElementNS(svgNS, tag)
  for (const k in attrs) if (attrs[k] !== null && attrs[k] !== undefined) e.setAttribute(k, attrs[k])
  if (text != null) e.textContent = text
  parent?.append(e)
  return e
}

const ICONS = new Map()  // 每种图标只解析一次，之后复制（目录一页要画两三百个）

/** 图标（装饰性的，读屏跳过；有意义的地方旁边总有文字）。 */
export function icon(name, cls = '') {
  const key = `${name}|${cls}`
  let svg = ICONS.get(key)
  if (!svg) {
    const t = document.createElement('template')
    t.innerHTML = `<svg class="ic ${cls}" viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor"
    stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">${PATHS[name] ?? ''}</svg>`
    svg = document.importNode(t.content.firstElementChild, true)  // 先导入本页，之后复制出来的不用再跨文档搬
    ICONS.set(key, svg)
  }
  return svg.cloneNode(true)
}

/** 校验结果标签：图标 + 文字，不单靠颜色。 */
export const LEVELS = {
  OK: { label: '通过', icon: 'ok', cls: 'ok' },
  WARN: { label: '提醒', icon: 'warn', cls: 'warn' },
  FAIL: { label: '失败', icon: 'fail', cls: 'fail' },
  未下载: { label: '没有数据', icon: 'void', cls: 'void' },
}

export function levelPill(level, freq) {
  if (level === 'OK' && freq === '停更') return el('span', { class: 'pill stop' }, icon('pause'), '已停更')
  const l = LEVELS[level] ?? { label: level || '—', icon: 'none', cls: 'none' }
  return el('span', { class: `pill ${l.cls}` }, icon(l.icon), l.label)
}

/** 来源标签：主源写 tushare（实线框）；替代源、用户上传、备用源写角色名（虚线框：非 tushare 的数据多看一眼）。 */
export function rolePill(entry) {
  if (entry.source_id === 'tushare') return el('span', { class: 'src' }, 'tushare')
  return el('span', { class: 'src alt', title: entry.source ?? '' }, entry.role || '其他来源')
}

/** 哪一层、做到哪一步。正式的（每天更新、全部历史）实线框；试算、试跑的虚线框，停在上面看是什么意思。 */
export function layerTag(entry, { layer = true } = {}) {
  const done = entry.stage === '正式'
  return el('span', { class: `src lay${done ? ' done' : ' trial'}`, title: `${layer ? `${entry.layer}：${LAYERS[entry.layer] ?? ''}。` : ''}${entry.stage}：${stageText(entry)}` }, layer ? `${entry.layer}，${entry.stage}` : entry.stage)
}

/** 能不能用（model.js 的 STATES），图标 + 文字。 */
export function statePill(state) {
  return el('span', { class: `pill ${state}` }, icon(state), STATES[state])
}

// 数据形态：七种，决定怎么取数、有哪些控件（计划 4.4）
export const SHAPES = { panel: '面板', snapshot: '快照', event: '事件', period: '月度季度', report: '报告期', wide: '宽表', series: '单条序列' }
export const SHAPE_HINTS = { panel: '代码 × 日期，先选代码再选日期', snapshot: '名单，每次更新整表替换，没有历史', event: '按公告日，有就有、没有就空', period: '一个月或一个季度一行',
  report: '按报告期，先选代码', wide: '一天一行、很多列，例如收益率曲线', series: '一天一个数' }
const SHAPE_PATHS = {
  panel: '<path d="M2.5 2.5h11v11h-11zM2.5 6.2h11M2.5 9.8h11M6.2 2.5v11M9.8 2.5v11"/>', snapshot: '<path d="M2.5 2.5h11v11h-11zM5.6 5.6h4.8v4.8H5.6z"/>',
  event: '<path d="M3 11.5h.01M6.3 6h.01M9.6 9h.01M12.8 4h.01M5 13.4h.01" stroke-width="2.6"/>', period: '<path d="M3.5 13.5V10M6.5 13.5V6.5M9.5 13.5V8.5M12.5 13.5V3.5"/>',
  report: '<path d="M4 2.5h5.5L12.5 5.5v8h-8.5zM6.2 7.6h4M6.2 10.4h4"/>', wide: '<path d="M2 5c2.6-3.4 4.2 2.4 6.8 0S12.6 3.4 14 4.2M2 8.6c2.6-3.4 4.2 2.4 6.8 0s3.8-1.6 5.2-.8M2 12.2c2.6-3.4 4.2 2.4 6.8 0s3.8-1.6 5.2-.8"/>',
  series: '<path d="M2 11.8l3.4-4.4 3.4 2.4L14 3.6"/>',
}
for (const [k, d] of Object.entries(SHAPE_PATHS)) PATHS[`shape-${k}`] = d
export const shapeIcon = kind => icon(`shape-${kind}`, 'shape')

let tips = 0
/** ⓘ 提示：原生弹出层（鼠标悬停、键盘回车、触屏点按都能打开）。label 是按钮的可访问名。 */
export function tip(text, label = '说明') {
  const id = `tip-${++tips}`
  const box = el('div', { id, popover: 'auto', class: 'tipbox', role: 'tooltip' }, text)
  // aria-describedby：读屏不用打开也能听到说明（隐藏的说明照样算进描述）
  const button = el('button', { type: 'button', class: 'tip', popovertarget: id, 'aria-label': label, 'aria-describedby': id }, icon('info'))
  box.addEventListener('toggle', e => {
    if (e.newState !== 'open') return
    const r = button.getBoundingClientRect()
    const w = Math.min(320, window.innerWidth - 16)
    box.style.width = `${w}px`
    box.style.left = `${Math.max(8, Math.min(r.left + r.width / 2 - w / 2, window.innerWidth - w - 8))}px`
    const below = r.bottom + 8
    box.style.top = `${below}px`
    const h = box.getBoundingClientRect().height
    if (below + h > window.innerHeight - 8 && r.top - h - 8 > 8) box.style.top = `${r.top - h - 8}px`
  })
  let timer
  button.addEventListener('mouseenter', () => {
    if (!matchMedia('(hover: hover)').matches) return
    clearTimeout(timer)
    timer = setTimeout(() => { if (!box.matches(':popover-open')) box.showPopover() }, 250)
  })
  button.addEventListener('mouseleave', () => {
    clearTimeout(timer)
    timer = setTimeout(() => { if (box.matches(':popover-open') && !box.matches(':hover')) box.hidePopover() }, 200)
  })
  box.addEventListener('mouseleave', () => { if (box.matches(':popover-open')) box.hidePopover() })
  return [button, box]
}

/** 放不下、要在容器里横滑的表格：让键盘也能滑（可聚焦，读屏念得出是哪张表）；放得下的不占 Tab 位。 */
export function scrollables(root = document) {
  // 先把所有容器量完再改属性：读写交替会让浏览器每读一次都重新排版
  const boxes = [...root.querySelectorAll('.tw')]
  const wide = boxes.map(box => box.scrollWidth > box.clientWidth + 1)
  boxes.forEach((box, i) => {
    const scroll = wide[i]
    if (scroll && !box.hasAttribute('tabindex')) {
      const name = box.querySelector('caption')?.textContent || box.closest('section')?.querySelector('h2')?.textContent || '表格'
      box.tabIndex = 0
      box.setAttribute('role', 'region')
      box.setAttribute('aria-label', `${name}（可横向滚动）`)
    } else if (!scroll && box.hasAttribute('tabindex')) {
      for (const a of ['tabindex', 'role', 'aria-label']) box.removeAttribute(a)
    }
  })
}

/**
 * 重画一块内容时保住键盘焦点：重画前记下焦点在哪个控件（id，或 data-focus），重画后放回同一个控件。
 * render 可以是异步的：同步部分画完就放回一次，异步结束后再确认一次。放不回去（控件没了）时焦点给 fallback。
 */
export function keepFocus(box, render, fallback = null) {
  const a = document.activeElement
  const inside = box && a && a !== box && box.contains(a)
  const key = !inside ? null : a.id ? `#${CSS.escape(a.id)}` : a.dataset.focus ? `[data-focus="${CSS.escape(a.dataset.focus)}"]` : null
  const out = render()
  if (inside) {
    const back = () => {
      if (box.contains(document.activeElement) && document.activeElement !== box) return
      const target = (key && box.querySelector(key)) || (fallback && document.querySelector(fallback))
      if (target && !target.disabled) target.focus({ preventScroll: true })
    }
    back()
    if (out && typeof out.then === 'function') out.then(back, err => console.error(err))
  }
  return out
}

/**
 * 等这一帧画出来再往下做。点击后先让看得见的反馈（按下的按钮、「正在读…」）出来，再做几十上百毫秒的活
 * （取数、画图），点击的响应就不被这些活拖住（S5 实测）。
 */
export const nextFrame = () => new Promise(resolve => requestAnimationFrame(() => setTimeout(resolve, 0)))

/** 一长串活儿分几口做：每做够十来毫秒让一次，点击、滚动插得进来。返回的函数在循环里 await 它。 */
export function pace(ms = 12) {
  let since = performance.now()
  return async () => { if (performance.now() - since < ms) return; await new Promise(resolve => setTimeout(resolve, 0)); since = performance.now() }
}

/** 读屏播报（页面上不另显示）。 */
export function announce(message) {
  const live = document.getElementById('live')
  if (!live) return
  live.textContent = ''
  setTimeout(() => { live.textContent = message }, 30)
}

/** 复制到剪贴板；按钮上写「已复制」两秒。 */
export async function copy(text, button) {
  let ok = false
  try {
    await navigator.clipboard.writeText(text)
    ok = true
  } catch {
    const area = el('textarea', { class: 'sr', 'aria-hidden': 'true' })
    area.value = text
    document.body.append(area)
    area.select()
    try { ok = document.execCommand('copy') } catch { ok = false }
    area.remove()
  }
  if (button) {
    // 原来的字存在按钮上：两秒内再点一次，不会把「已复制」当成原来的字
    const label = button.querySelector('.lbl')
    if (label) { button.dataset.label ??= label.textContent; label.textContent = ok ? '已复制' : '复制失败' }
    button.classList.toggle('done', ok)
    clearTimeout(Number(button.dataset.timer))
    button.dataset.timer = String(setTimeout(() => { if (label) label.textContent = button.dataset.label; button.classList.remove('done') }, 2000))
  }
  announce(ok ? '已复制' : '复制失败，请手动选中文字复制')
  return ok
}

/** 下载一段文字（导出 CSV 用）。 */
export function download(name, text, type = 'text/csv;charset=utf-8') {
  const url = URL.createObjectURL(new Blob([text], { type }))
  const a = el('a', { href: url, download: name, class: 'sr' })
  document.body.append(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

// ---- 格式化（数字等宽、右对齐由样式管；这里只管写法） ----

// 格式器建一次反复用：每次调 toLocaleString(…, 选项) 都要新建一个，S5 实测每次约 0.12 毫秒，复用约 0.002 毫秒
const NUM = new Intl.NumberFormat('en-US', { maximumFractionDigits: 6 })
const INT = new Intl.NumberFormat('en-US')

export function num(n) {
  if (n === null || n === undefined || n === '') return '—'
  if (typeof n === 'bigint') return INT.format(n)
  const x = Number(n)
  return Number.isFinite(x) ? NUM.format(x) : '—'
}

/** 字节数：十进制；B 写整数，其余两位小数（同状态页）。 */
export function bytes(b) {
  if (b === null || b === undefined) return '—'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  let x = Number(b)
  let i = 0
  while (x >= 1000 && i < units.length - 1) { x /= 1000; i++ }
  return i === 0 ? `${x}\u00a0B` : `${x.toFixed(2)}\u00a0${units[i]}`   // 数和单位之间不断行
}

/** 时刻一律写北京时间。 */
export function clock(stamp) {
  if (!stamp) return '—'
  const s = timeText(String(stamp))
  return s.length > 10 ? `${s}（北京时间）` : s
}

export function secs(s) {
  if (s === null || s === undefined) return '—'
  const x = Math.round(Number(s))
  if (x < 60) return `${x} 秒`
  return `${Math.floor(x / 60)} 分 ${String(x % 60).padStart(2, '0')} 秒`
}

/** 8 位日期 → 2026-12-07；6 位 → 2026-12；其余原样。 */
export function day(v) {
  if (!v) return '—'
  const s = String(v)
  if (/^\d{8}$/.test(s)) return `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6)}`
  if (/^\d{6}$/.test(s)) return `${s.slice(0, 4)}-${s.slice(4)}`
  return s
}

/** 骨架（与最终内容同尺寸的占位）。 */
export function skeleton(lines = 3, cls = '') {
  return el('div', { class: `skel ${cls}`, 'aria-hidden': 'true' },
    Array.from({ length: lines }, (_, i) => el('span', { style: `width:${[92, 78, 64, 85, 70][i % 5]}%` })))
}

/** 一处读取失败的说明，带重试按钮。 */
export function failure(message, retry) {
  return el('div', { class: 'note bad', role: 'alert' },
    icon('fail'), el('span', {}, message),
    retry ? el('button', { type: 'button', class: 'btn sm', onclick: retry }, '重试') : null)
}
