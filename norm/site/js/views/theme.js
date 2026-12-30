// 一类的页：这一类全部常用的数，每个配一句说明；右边是归在这一类的整张表。
import { el, icon, num } from '../ui.js'
import { row, commonDate } from '../pieces.js'
import { perStock } from '../finder.js'
import { itemHref, tableHref } from '../state.js'
import { everyHref } from './home.js'

export function renderTheme(main, state, name) {
  const theme = state.finder.themes.find(t => t.name === name)
  if (!theme) {
    main.replaceChildren(el('h1', { class: 'ttl', tabindex: '-1' }, `没有「${name}」这一类`), el('p', { class: 'say-1' }, el('a', { class: 'btn', href: '#/' }, '回到全部分类')))
    return null
  }
  const draw = () => {
    const live = theme.items.filter(c => c.has), none = theme.items.filter(c => !c.has), many = live.filter(c => perStock(c) && c.all).length > live.length / 2, date = commonDate(live)
    const full = theme.tables.filter(t => t.rows && t.layer !== '贴源层'), raw = theme.tables.filter(t => t.rows && t.layer === '贴源层'), empty = theme.tables.filter(t => !t.rows)
    main.replaceChildren(el('nav', { class: 'crumb', 'aria-label': '位置' }, el('a', { class: 'up1', href: '#/', title: '按 Esc 也能退回去' }, icon('right'), '全部的数')), el('h1', { class: 'ttl', tabindex: '-1' }, name),
      el('div', { class: 'th' },
        el('section', { 'aria-label': '常用的数' },
          live.length ? el('p', { class: 'cap' }, el('span', {}, `${live.length} 个常用的数`, many ? el('a', { class: 'every', href: everyHref(theme) }, '全部股票放在一张表里') : null), date ? el('span', {}, `没写日期的都是 ${date}`) : null) : null,
          el('div', { class: 'wide' }, live.map(c => row(state, c, { date, note: true }))),
          none.length ? el('p', { class: 'later' }, '还没有数据的：', none.map((c, i) => [i ? '、' : '', el('a', { href: itemHref(c) }, c.name)])) : null),
        el('section', { 'aria-label': '整张表' },
          el('p', { class: 'cap' }, el('span', {}, `${full.length} 张整理好的表`), el('span', {}, '名字下面是「一行是什么」')),
          tableList(full),
          raw.length ? el('details', { class: 'disc rawlist' }, el('summary', {}, `贴源层还有 ${raw.length} 张（tushare 的原样）`), tableList(raw)) : null,
          empty.length ? el('p', { class: 'later' }, '还没有数据的表：', empty.map((t, i) => [i ? '、' : '', el('a', { href: tableHref(t.id) }, t.name)])) : null)))
  }
  draw()
  return null
}

/** 整张表的清单：名字、多少条、一行是什么。 */
export const tableList = (tables, mark = x => x) => el('ul', { class: 'tabsl' }, tables.map(t => el('li', {}, el('a', { href: tableHref(t.id) },
  el('b', {}, mark(t.name)), el('em', {}, t.rows ? `${num(t.rows)} 条${t.layer !== '贴源层' && t.stage !== '正式' ? '，试算' : ''}` : '还没有数据'), el('span', {}, t.row || t.id)))))
