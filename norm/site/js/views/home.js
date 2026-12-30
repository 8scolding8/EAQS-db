// 首页：最上面是全市场和数据库现在怎样（overview.js），下面常用的数按 16 类摊开，名字后面直接是最新的数。
// 一只股票一个数的写全部股票的中位数或合计，不替人挑一只。
import { el, copy, icon, day, num } from '../ui.js'
import { verdict } from '../model.js'
import { row, nameOnly, commonDate, fade } from '../pieces.js'
import { scale, when, written, sumUp } from '../figures.js'
import { perStock } from '../finder.js'
import { itemHref, themeHref, manyHref } from '../state.js'
import { overview } from './overview.js'

const columnsFor = w => (w >= 1720 ? 5 : w >= 1340 ? 4 : w >= 860 ? 3 : w >= 600 ? 2 : 1)
let first = true   // 打开网站第一次看到首页时各列依次淡入；从别的页回来不再演

/** 这一类的几个数，全部股票放在一张表里：领头的是主角，后面跟这一类里最前面的几个（同是每天的，或者同是财报的）。 */
export function everyHref(theme) {
  const l = theme.items.filter(c => perStock(c) && c.all), a = l[0]
  return manyHref(a, 'all', { w: l.slice(1).filter(c => (c.t.kind === 'report') === (a.t.kind === 'report')).slice(0, 4).map(c => `${c.table}.${c.field}`).join(',') })
}

/** 这一类有几张整表、能不能用：点进全部数据表里的这一类。 */
function tablesOf(theme) {
  const l = theme.tables.filter(t => t.rows && t.layer !== '贴源层'), bad = l.filter(t => ['part', 'ask', 'fail'].includes(verdict(t).can)).length, late = l.filter(t => t.late).length
  return l.length ? el('a', { class: 'more', href: `#/tables?by=use&c=${encodeURIComponent(theme.name)}` }, `${num(l.length)} 张整理好的表${bad ? `，${bad} 张有几处不能用` : ''}${late ? `，${late} 张该到没到` : ''}${bad || late ? '' : '，都能用'}`) : null
}

/** 一类：组名、这组大多数数的日期、领头的大数、其余一行一个。 */
export function group(state, theme, { few = false } = {}) {
  const live = theme.items.filter(c => c.has || c.stand), many = live.filter(c => perStock(c) && c.all).length > live.length / 2
  const lead = live[0]?.series ? live[0] : null, rest = live.filter(c => c !== lead), date = commonDate(rest.length ? rest : live)
  const some = few && rest.length > 7 ? rest.slice(0, 6) : rest, none = theme.items.filter(c => !c.has && !c.stand)
  return el('section', { class: 'grp', 'aria-label': theme.name },
    el('h2', {}, el('a', { href: themeHref(theme.name) }, theme.name), date ? el('time', {}, date) : null, many ? el('a', { class: 'every', href: everyHref(theme), title: `${theme.name}：全部股票放在一张表里，可以整张下载` }, '全部股票') : null),
    lead ? row(state, lead, { lead: true, date }) : null,
    some.map(c => row(state, c, { date })),
    some.length < rest.length ? el('a', { class: 'more', href: themeHref(theme.name) }, `这一类还有 ${rest.length - some.length} 个`) : null,
    // 还没有数据的也把名字写出来：来找 CPI 的人一眼知道这里管，只是现在取不到
    none.length ? el('p', { class: 'later' }, '还没有数据：', none.map((c, i) => [i ? '、' : '', el('a', { href: itemHref(c) }, c.name)])) : null,
    tablesOf(theme))
}

const KEY = 'eaqs-home'
const read = () => { try { return localStorage.getItem(KEY) === 'names' } catch { return false } }

/** 我常看的：在一个数的页上点了星的。可以一次复制走，粘进表格是四列。 */
function mine(state) {
  const list = state.favs, date = day(state.index.summary.data_end).slice(5)
  if (!list.length) return null
  const text = async () => ['名称\t数\t单位\t日期', ...await Promise.all(list.map(async ({ c, code }) => {
    const s = await Promise.resolve(state.series.recent(c, code)).catch(() => []), who = state.who(c, code), z = s.at(-1), k = z && scale(c, z[1], s.map(x => x[1]))
    return [`${who ? `${who} ` : c.every ? `${c.all.whole ?? '全部股票'} ` : ''}${c.name}${c.every && !code ? sumUp(c) : ''}`, z ? written(c, k, z[1]).replace(/,/g, '') : '', z ? k.u : '', z ? when(c, z[0]) : '没有'].join('\t')
  }))].join('\n')
  return el('section', { class: 'grp favs', 'aria-label': '我常看的' },
    el('h2', {}, icon('star'), '我常看的', el('time', {}, date), el('button', { type: 'button', class: 'lk', onclick: async e => { const b = e.currentTarget; copy(await text(), b) } }, el('span', { class: 'lbl' }, '复制这几个数'))),
    el('div', { class: 'rows' }, list.map(({ c, code }) => row(state, c, { code, date, whose: true }))))
}

/** 只看名字：16 类一类一行，一屏看完有哪些。 */
const names = (state) => el('div', { class: 'roll' }, state.finder.themes.filter(t => t.items.length).map(t => el('section', { 'aria-label': t.name }, el('h2', {}, el('a', { href: themeHref(t.name) }, t.name)), el('p', {}, t.items.map(c => nameOnly(state, c))))))

export function renderHome(main, state) {
  const wall = el('div', { class: 'wall' }), all = state.items.length
  let n = 0, brief = read()
  const pick = (on, label) => el('button', { type: 'button', 'aria-pressed': String(brief === on), onclick: e => {
    if (brief === on) return
    brief = on
    try { localStorage.setItem(KEY, on ? 'names' : 'numbers') } catch { /* 存不了就只管这一次 */ }
    for (const b of e.currentTarget.parentNode.children) b.setAttribute('aria-pressed', String(b === e.currentTarget))
    draw()
    fade(wall)
  } }, label)
  const bar = el('div', { class: 'hbar' }, el('p', {}), el('div', { class: 'tabs', role: 'group', 'aria-label': '怎么看' }, pick(false, '带数看'), pick(true, '只看名字')))
  const draw = () => {
    n = columnsFor(innerWidth)
    bar.firstChild.replaceChildren(...(brief ? [`${all} 个常用的数，停在名字上看最新的一个`] : [`${all} 个常用的数，名字后面是最新的一个；一只股票一个数的，写的是全部股票的中位数或合计。小图最后一点：`, el('i', { class: 'k up' }), '比上一次高，', el('i', { class: 'k down' }), '比上一次低']))
    const own = mine(state)
    wall.classList.toggle('brief', brief)
    if (brief) { wall.replaceChildren(...[own, names(state)].filter(Boolean)); return [wall] }
    // 各组按先后放进当前最短的一列，几列的底边差不多齐；阅读顺序和放进去的顺序一样
    const cols = Array.from({ length: n }, () => ({ h: 0, box: el('div', { class: 'col' }) }))
    if (own) { cols[0].box.append(own); cols[0].h += 78 + own.querySelectorAll('.row').length * 30 }
    for (const t of state.finder.themes) {
      if (!t.items.length) continue
      const g = group(state, t, { few: n === 1 }), c = cols.reduce((a, b) => (b.h < a.h - 40 ? b : a))
      c.box.append(g)
      c.h += 78 + g.querySelectorAll('.row').length * 30 + (g.querySelector('.lead') ? 52 : 0) + g.querySelectorAll('.more').length * 34 + Math.ceil((g.querySelector('.later')?.textContent.length ?? 0) / 21) * 24
    }
    wall.style.setProperty('--c', n)
    wall.replaceChildren(...cols.map(c => c.box))
    return cols.map(c => c.box)
  }
  main.replaceChildren(el('h1', { class: 'sr', tabindex: '-1' }, '全市场和数据库现在怎样，常用的数按分类排好'), overview(state), bar, wall)
  draw()
  if (first) fade(wall)
  first = false
  return {
    resize() { if (!brief && columnsFor(innerWidth) !== n) draw() },
  }
}
