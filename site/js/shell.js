// 每一页顶上都在的几样：搜索框、现在看的是哪只股票、16 个分类、数据到哪天、深浅色。
import { el, icon, num, day, announce } from './ui.js'
import { verdict } from './model.js'
import { timeText } from './track.js'
import { EXAMPLES } from './views/find.js'
import { tableHref, themeHref, manyHref } from './state.js'

const $ = id => document.getElementById(id)

/** go(地址, 要不要占一条历史)：换页由 app.js 管。 */
export function createShell(state, go) {
  const input = $('q'), clear = $('x'), eg = $('eg'), who = $('who'), cats = $('cats')
  search()
  freshness()
  theme()
  cats.replaceChildren(...state.finder.themes.map(t => el('a', { href: themeHref(t.name), 'data-theme-name': t.name }, el('span', {}, t.name))))
  if (state.me) { picker(); document.addEventListener('stockchange', () => { name(true); announce(`现在看的是${state.nameOf(state.me)}`) }) }
  popovers()

  return {
    /** 换页后：搜索框里的字、亮哪个分类、要不要显示股票。stock 是这一页在看的股票代码；没有按股票看的数就收起。 */
    sync({ q = '', theme: on = [], stock = null, quiet = false }) {
      if (document.activeElement !== input) input.value = q
      typed()
      for (const a of cats.children) on.includes(a.dataset.themeName) ? a.setAttribute('aria-current', 'true') : a.removeAttribute('aria-current')
      cats.hidden = quiet
      who.classList.toggle('rest', !stock)
      if (stock) name(false, stock)
    },
    /** 搜索词里写了股票名：上面跟着写这只；没写就写回自己选的那只。答案在哪一类，哪一类亮。 */
    follow({ code, theme }) {
      for (const a of cats.children) a.dataset.themeName === theme ? a.setAttribute('aria-current', 'true') : a.removeAttribute('aria-current')
      const to = code ?? state.me; if (to && who.querySelector('button small').textContent !== to) name(!!code, to)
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

  // ---------------------------------------------------------------- 换股票

  function name(swept, code = state.me) {
    const b = who.querySelector('button b')
    b.textContent = state.nameOf(code)
    who.querySelector('button small').textContent = code
    if (swept) { b.classList.remove('swept'); void b.offsetWidth; b.classList.add('swept') }
  }
  function picker() {
    const box = el('input', { type: 'text', autocomplete: 'off', spellcheck: 'false', 'aria-label': '换一只股票：名字、代码或拼音首字母', placeholder: '名字、代码或拼音首字母' }), list = el('ul')
    const pop = el('div', { class: 'pop', id: 'who-pop', hidden: true }, box, list)
    const button = el('button', { type: 'button', 'aria-expanded': 'false', 'aria-controls': 'who-pop' }, el('span', {}, '股票看的是'), el('b'), el('small'), el('i', {}, '换一只'))
    let named = null   // 股票名单读到没有：null 还在读
    const load = async () => { named = await state.people(); if (!pop.hidden) fill() }
    const fill = () => {
      if (named === false) return void list.replaceChildren(el('li', { class: 'no' }, '股票名单没有读到。', el('button', { type: 'button', class: 'again', onclick: load }, '再读一次')))
      const got = box.value.trim() ? state.finder.stocks(box.value) : HOT.map(code => ({ code, name: state.nameOf(code) })).filter(s => s.name !== s.code)
      list.replaceChildren(...(got.length ? got.map(s => el('li', {}, el('button', { type: 'button', onclick: () => { toggle(button, false); button.focus(); state.choose(s.code) } }, s.name, el('small', {}, s.code)))) : [el('li', { class: 'no' }, '没有这只股票')]))
    }
    button.addEventListener('click', async () => {
      toggle(button)
      if (pop.hidden) return
      box.value = ''
      box.focus()
      named = null
      fill()
      load()
    })
    box.addEventListener('input', () => { fill(); if (named === false) load() })
    pop.addEventListener('keydown', e => {
      const all = [box, ...list.querySelectorAll('button')], i = all.indexOf(document.activeElement), step = { ArrowDown: 1, ArrowUp: -1 }[e.key]
      if (step) { e.preventDefault(); all[Math.max(0, Math.min(all.length - 1, i + step))].focus() }
      if (e.key === 'Enter' && document.activeElement === box && !e.isComposing) { e.preventDefault(); all[1]?.click() }
    })
    // 不想只看一只：直接去全部股票那张表，最常放在一起看的五个数
    const all = state.items.find(c => c.all && c.stock && c.field === 'close'), more = ['daily.pct_chg', 'daily_basic.pe_ttm', 'daily_basic.pb', 'daily_basic.total_mv']
    who.replaceChildren(button, all ? el('a', { class: 'whole', href: manyHref(all, 'all', { w: more.join(',') }) }, '全部股票') : '', pop)
    who.hidden = false
    name()
  }

  // ---------------------------------------------------------------- 数据到哪天、最近更新、最近检查

  function freshness() {
    const { summary: s, tables } = state.index, u = s.last_update, idle = u?.utc ? Math.floor((Date.now() - Date.parse(u.utc)) / 864e5) : 0
    const care = tables.map(t => ({ t, v: verdict(t) })).filter(x => ['part', 'ask', 'fail'].includes(x.v.can))
    const pop = el('div', { class: 'pop', id: 'now-pop', hidden: true },
      u ? el('p', {}, el('b', {}, `最近一次更新：${timeText(u.utc)}（UTC），${u.ok === false ? '没有成功' : '成功'}`), idle >= 3 ? `之后 ${num(idle)} 天没有更新` : '', u.fails?.length ? `有 ${u.fails.length} 张表没更新成` : '') : null,
      s.last_check ? el('p', {}, el('b', {}, `最近一次检查：${timeText(s.last_check.utc)}（UTC）`), `${num(s.with_data)} 张有数据的表都查过`) : null,
      care.length ? el('p', {}, el('b', {}, `${care.length} 张表有几处不能用，用之前看一眼`), care.map((x, i) => [i ? '、' : '', el('a', { href: tableHref(x.t.id) }, x.t.name)])) : null,
      (s.failover ?? []).map(n => el('p', { class: 'hot' }, icon('warn'), n)),
      el('p', {}, el('a', { href: '#/quality' }, '看每张表的数据质量')))
    const button = el('button', { type: 'button', 'aria-expanded': 'false', 'aria-controls': 'now-pop', onclick: () => toggle(button) }, el('span', {}, '数据到 ', el('b', {}, day(s.data_end))),
      u ? el('span', { class: u.ok === false ? 'bad' : 'good' }, el('span', { class: idle >= 3 ? 'w1' : null }, `${u.utc.slice(5, 10)} 更新${u.ok === false ? '没有成功' : '成功'}${idle >= 3 ? '，' : ''}`), idle >= 3 ? [el('span', { class: 'w1' }, '之后 '), `${num(idle)} 天没更新`] : null) : null)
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

const HOT = ['600519.SH', '300750.SZ', '002594.SZ', '600036.SH', '601318.SH', '000333.SZ', '600030.SH', '601899.SH']   // 换股票的框还没打字时先列这几只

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
