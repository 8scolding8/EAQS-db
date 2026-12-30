// 每一页顶上都在的几样：搜索框、16 个分类、数据到哪天、深浅色。
import { el, icon, num, day } from './ui.js'
import { verdict } from './model.js'
import { timeText, lastUpdate, checkedSay } from './track.js'
import { EXAMPLES } from './views/find.js'
import { tableHref, themeHref } from './state.js'

const $ = id => document.getElementById(id)

/** go(地址, 要不要占一条历史)：换页由 app.js 管。 */
/** 页脚那句：规范层里几张是全部历史、每天更新，几张补过历史，其余只有最近一小段。照目录数，不写死。 */
export function reach(tables) {
  const n = f => tables.filter(f).length, done = n(t => t.stage === '正式'), more = n(t => t.stage !== '正式' && t.long === true), rest = tables.length - done - more
  return tables.length ? `规范层里${[done ? ` ${num(done)} 张表是全部历史、每天更新` : '', more ? `${done ? '' : ' '}${num(more)} 张补过历史，还没有每天更新` : '', rest ? `${done || more ? '其余' : ''}只有最近一小段日子的数` : ''].filter(Boolean).join('，')}。` : ''
}

export function createShell(state, go) {
  const input = $('q'), clear = $('x'), eg = $('eg'), cats = $('cats')
  search()
  freshness()
  theme()
  cats.replaceChildren(...state.finder.themes.map(t => el('a', { href: themeHref(t.name), 'data-theme-name': t.name }, el('span', {}, t.name))))
  popovers()
  const s = state.index.summary
  if (s.demo) {   // 公开的演示版：第一眼就说清是样例
    $('demo').hidden = false
    $('demo').textContent = `演示版：每张表只放最近一小段，数据到 ${day(s.data_end)}，不再更新。`
    document.querySelector('.foot').textContent = '演示用的样例，数据来自 tushare，版权归来源方。'
  } else $('foot').textContent = reach(state.index.tables.filter(t => t.layer === '规范层' && t.rows))

  return {
    /** 换页后：搜索框里的字、亮哪个分类。 */
    sync({ q = '', theme: on = [], quiet = false }) {
      if (document.activeElement !== input) input.value = q
      typed()
      for (const a of cats.children) on.includes(a.dataset.themeName) ? a.setAttribute('aria-current', 'true') : a.removeAttribute('aria-current')
      cats.hidden = quiet
    },
    /** 搜索的答案在哪一类，哪一类亮。 */
    follow({ theme }) {
      for (const a of cats.children) a.dataset.themeName === theme ? a.setAttribute('aria-current', 'true') : a.removeAttribute('aria-current')
    },
  }

  // ---------------------------------------------------------------- 搜索

  function typed() { clear.hidden = !input.value; eg.hidden = !!input.value }
  function search() {
    let timer = 0
    const now = () => {
      clearTimeout(timer)
      typed()
      const q = input.value.trim(), to = q ? `#/?q=${encodeURIComponent(q)}` : '#/'
      // 开始打字时占一条历史（后退回到打字之前的页），接着打只改地址
      if (to !== location.hash && !(to === '#/' && !location.hash)) go(to, !/^#\/\?q=/.test(location.hash))
    }
    // 中文输入法组字时（打到一半的拼音）不搜，选完字再搜
    input.addEventListener('input', e => { typed(); if (!e.isComposing) { clearTimeout(timer); timer = setTimeout(now, 80) } })
    input.addEventListener('compositionend', () => { clearTimeout(timer); timer = setTimeout(now, 20) })
    input.addEventListener('focus', () => state.people(), { once: true })
    clear.addEventListener('click', () => { input.value = ''; now(); input.focus() })
    $('find').addEventListener('submit', e => { e.preventDefault(); now(); const a = document.querySelector('.ans a.hit, .ans .btn.primary, .wall.by-one .row'); if (a) { input.blur(); a.click() } })
    eg.replaceChildren(...EXAMPLES.slice(0, 4).map(x => el('button', { type: 'button', onclick: () => { input.value = x; input.focus(); now() } }, x)))
    document.addEventListener('keydown', e => {
      if (e.ctrlKey || e.metaKey || e.altKey) return
      const typing = /^(INPUT|SELECT|TEXTAREA)$/.test(document.activeElement?.tagName ?? '')
      if (e.key === '/' && !typing) { e.preventDefault(); input.focus(); input.select() }
      if (e.key === 'Escape' && document.activeElement === input && input.value) { input.value = ''; now() }
      // 上下键从搜索框走进结果，一行一行往下
      if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && (document.activeElement === input || document.activeElement?.matches?.('main a.row, main a.hit, main .tabsl a'))) {
        const all = [input, ...document.querySelectorAll('main a.hit, main a.row, main .tabsl a')], i = all.indexOf(document.activeElement) + (e.key === 'ArrowDown' ? 1 : -1)
        e.preventDefault()
        all[Math.max(0, Math.min(all.length - 1, i))].focus()
      }
    })
  }

  // ---------------------------------------------------------------- 数据到哪天、最近更新、最近检查

  function freshness() {
    const { summary: s, tables } = state.index, u = lastUpdate(state.index), idle = u ? Math.floor((Date.now() - Date.parse(u.utc)) / 864e5) : 0
    const care = tables.map(t => ({ t, v: verdict(t) })).filter(x => ['part', 'ask', 'fail'].includes(x.v.can))
    const pop = el('div', { class: 'pop', id: 'now-pop', hidden: true },
      u ? el('p', {}, el('b', {}, `最近一次更新：${timeText(u.utc)}（北京时间），${u.ok === false ? '没有成功' : '成功'}`), idle >= 3 ? `之后 ${num(idle)} 天没有更新` : '', u.fails?.length ? `有 ${u.fails.length} 张表没更新成` : '') : null,
      s.last_check?.utc ? el('p', {}, el('b', {}, `最近一次检查：${timeText(s.last_check.utc)}（北京时间）`), checkedSay(state.index)) : null,
      care.length ? el('p', {}, el('b', {}, `${care.length} 张表有几处不能用，用之前看一眼`), care.map((x, i) => [i ? '、' : '', el('a', { href: tableHref(x.t.id) }, x.t.name)])) : null,
      (s.failover ?? []).map(n => el('p', { class: 'hot' }, icon('warn'), n)),
      el('p', {}, el('a', { href: '#/quality' }, '看每张表的数据质量')))
    const button = el('button', { type: 'button', 'aria-expanded': 'false', 'aria-controls': 'now-pop', onclick: () => toggle(button) }, el('span', {}, '数据到 ', el('b', {}, day(s.data_end))),
      u ? el('span', { class: u.ok === false ? 'bad' : 'good' }, el('span', { class: idle >= 3 ? 'w1' : null }, `${timeText(u.utc).slice(5, 10)} 更新${u.ok === false ? '没有成功' : '成功'}${idle >= 3 ? '，' : ''}`), idle >= 3 ? [el('span', { class: 'w1' }, '之后 '), `${num(idle)} 天没更新`] : null) : null)
    $('now').replaceChildren(button, pop)
  }

  // ---------------------------------------------------------------- 弹层：点别处、按 Esc、换页就收起

  function toggle(button, on = button.getAttribute('aria-expanded') !== 'true') {
    for (const b of document.querySelectorAll('[aria-expanded="true"][aria-controls$="-pop"]')) if (b !== button) shut(b)
    button.setAttribute('aria-expanded', String(on))
    $(button.getAttribute('aria-controls')).hidden = !on
  }
  function shut(b) { b.setAttribute('aria-expanded', 'false'); $(b.getAttribute('aria-controls')).hidden = true }
  function popovers() {
    const open = () => document.querySelector('[aria-expanded="true"][aria-controls$="-pop"]')
    document.addEventListener('pointerdown', e => { const b = open(); if (b && !e.target.closest('.pop') && !b.contains(e.target)) shut(b) })
    document.addEventListener('keydown', e => { const b = e.key === 'Escape' && open(); if (b) { shut(b); b.focus() } })
    addEventListener('hashchange', () => { const b = open(); if (b) shut(b) })
  }
}

// 深色 / 浅色：按钮上写按了会变成什么。图表的颜色画在画布上，换了要重画（单张表页自己听 themechange）
function theme() {
  const button = $('theme')
  const set = v => {
    document.documentElement.dataset.theme = v
    button.textContent = v === 'day' ? '深色' : '浅色'
    document.querySelector('meta[name="theme-color"]').content = v === 'day' ? '#f7faf9' : '#06121f'
  }
  set(document.documentElement.dataset.theme === 'day' ? 'day' : 'night')
  button.addEventListener('click', () => {
    const v = document.documentElement.dataset.theme === 'day' ? 'night' : 'day'
    set(v)
    try { localStorage.setItem('eaqs-theme', v) } catch { /* 存不了就只管这一次 */ }
    document.dispatchEvent(new CustomEvent('themechange'))
  })
}
