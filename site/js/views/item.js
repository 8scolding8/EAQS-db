// 一个数的页：是什么、现在多少、最近怎么走、怎么拿走。左边看，右边拿。
import { el, num, day, failure, copy, icon, announce } from '../ui.js'
import { model, verdict as usable, FREQ } from '../model.js'
import { timeText, movedText, checkText } from '../track.js'
import { row, big, verdict, sentence, standIn, ledger, long, commonDate, fade } from '../pieces.js'
import { createTake } from '../take.js'
import { perStock } from '../finder.js'
import { themeHref, tableHref, manyHref } from '../state.js'
import { which, titled } from './many.js'
import { ROWS } from '../market.js'

const AUTO = 20 * 1000 * 1000   // 全部历史要打开的文件不超过这么多就自动读，再大等人点

/** 地址里的「表.字段」和代码 → 指标。清单里没有的，按那张表那一列现做一个（从单张表点图标过来）。 */
export function itemOf(state, key, code) {
  const cut = key.lastIndexOf('.'), table = key.slice(0, cut), field = key.slice(cut + 1)
  const same = state.items.filter(c => c.table === table && c.field === field)
  const own = same.find(c => c.code === (code ?? '')) ?? same.find(perStock)
  if (own || !code) return own ?? same[0] ?? null
  // 从「全部指数」「全部期货合约」点进来的别的一个：照这一列自己的叫法和单位
  const kin = same.find(c => c.all)
  return kin ? { ...titled(kin), code, object: state.nameOf(code), series: null, other: true, alias: [] } : null
}

export async function renderItem(main, state, key, code, alive) {
  let c = itemOf(state, key, code)
  if (c?.other && state.nameOf(code) === code) {   // 链接直接打开的：先把它的名字读来
    const m = await state.market.latest(c).catch(() => null)
    if (!alive()) return null
    state.call(code, m?.names[m.at.get(code)])
    c = itemOf(state, key, code)
  }
  if (!c) {
    const cut = key.lastIndexOf('.')
    if (state.finder.byId.has(key.slice(0, cut))) { location.replace(tableHref(key.slice(0, cut), key.slice(cut + 1), { q: code })); return null }
    main.replaceChildren(el('div', { class: 'void' }, el('h1', { class: 'none', tabindex: '-1' }, '没找到'), el('p', { class: 'why-1' }, `常用的数里没有「${key}」。`), el('p', { class: 'acts' }, el('a', { class: 'btn', href: '#/' }, '回到全部'))))
    return null
  }
  const at = code && perStock(c) ? code : state.codeFor(c), who = state.who(c, at), end = state.index.summary.data_end
  const hold = el('div', { class: 'hold' }), side = el('div', { class: 'r' }, el('div', { class: 'skel', 'aria-hidden': 'true' }, el('span'), el('span'), el('span')))
  main.replaceChildren(el('article', { class: 'one' },
    el('div', { class: 'l' },
      el('nav', { class: 'crumb', 'aria-label': '位置' }, el('a', { class: 'up1', href: '#/', title: '按 Esc 也能退回去' }, icon('right'), '全部的数'), el('a', { href: themeHref(c.theme) }, c.theme)),
      el('h1', { class: 'ttl', tabindex: '-1' }, who ? el('span', { class: perStock(c) ? 'mine' : 'whose' }, who) : null, c.name, (perStock(c) ? /^\d{6}\.[A-Z]{2}$/.test(at ?? '') : c.series) ? star(state, c, at) : null),
      el('p', { class: 'say-1' }, c.plain), which(state, c, 'one', at), hold),
    side, alike(state, c, at)))
  let take = null, chart = null, said = null, bare = false

  const fill = s => {
    bare = !s.length
    if (take) take.root.hidden = bare   // 一个数也没有的：代码、下载取回来也是空的，不放
    if (!s.length) {
      hold.replaceChildren(el('p', { class: 'none' }, '没有这个数'), el('p', { class: 'why-1' }, ROWS[c.table]?.[2] ?? `${who || '它'}在库里没有「${c.name}」。`, c.all ? el('a', { class: 'lk', href: manyHref(c) }, `看有这个数的 ${num(c.all.have)} ${perStock(c) ? '只' : c.all.each.slice(0, 1)}`) : ''))
      return
    }
    const wide = s.length > 12
    chart = wide ? long(c, s, (a, b) => take?.set(a, b)) : null
    said = s
    take?.latest(s)
    hold.replaceChildren(big(c, s), verdict(c, s, end, el('button', { type: 'button', class: 'lk', title: sentence(c, who, s), onclick: ev => copy(sentence(c, who, s), ev.currentTarget) }, el('span', { class: 'lbl' }, '复制这句话'))), chart ?? '', ...ledger(c, s, { max: wide ? 8 : 12 }))
  }
  const lack = () => hold.replaceChildren(el('p', { class: 'none' }, '现在取不到'), el('p', { class: 'why-1' }, `「${c.name}」已经登记在库里，数据还没有下载，所以没有最新的数，复制代码也取不到。`))
  if (c.stand) hold.replaceChildren(...standIn(c))
  else if (!c.has) lack()
  else {
    const got = state.series.recent(c, at)
    if (Array.isArray(got)) fill(got)
    else {
      hold.append(el('p', { class: 'big busy' }, el('b', {}, '····')))
      got.then(s => { if (alive()) { fill(s); fade(hold) } }, err => { if (alive()) hold.replaceChildren(failure(`没读到：${err.message}`, () => renderItem(main, state, key, code, alive))) })
    }
  }

  let meta
  try { meta = await state.db.table(c.table) } catch (err) {
    if (alive()) side.replaceChildren(failure(`这张表的说明没有读到：${err.message}`, () => renderItem(main, state, key, code, alive)))
    return null
  }
  if (!alive()) return null
  take = createTake(state, meta, c, at, who)
  take.root.hidden = bare
  side.replaceChildren(take.root, about(state, c, meta))
  fade(side)
  if (chart) take.set(...edges(chart))
  if (said) take.latest(said)
  if (c.has) more()
  return { stock() { if (perStock(c)) location.replace(`#/i/${encodeURIComponent(key)}/${encodeURIComponent(state.me)}`) } }

  /** 库里还有更早的：文件不大就接着读全，大了放一个按钮，写明要下载多少。 */
  async function more() {
    const s = await state.series.recent(c, at)
    if (!s.length || !meta.entry.first || meta.entry.first >= s[0][0]) return
    const load = async () => { const rate = new Map(s.map(x => [x[0], x[2]])), all = (await state.series.all(c, at)).map(x => (rate.get(x[0]) === undefined ? x : [...x.slice(0, 2), rate.get(x[0])])); if (alive() && all.length > s.length) fill(all) }
    const bytes = await state.series.cost(c)
    if (bytes <= AUTO) return load().catch(() => {})   // 没读到也不打扰：最近的已经在页面上
    const b = el('button', { type: 'button', class: 'btn', onclick: async () => { b.disabled = true; b.textContent = '正在读…'; try { await load() } catch (err) { b.disabled = false; b.textContent = `没读到，再试一次（${err.message}）` } } }, `看 ${day(meta.entry.first)} 以来的（要下载约 ${Math.round(bytes / 1e6)} MB）`)
    hold.append(el('p', { class: 'acts' }, b))
  }
}

/** 标题后面的星：点一下放进首页的「我常看的」，再点拿出来。 */
function star(state, c, code) {
  const b = el('button', { type: 'button', class: 'star', 'aria-pressed': String(state.isFav(c, code)), onclick: () => {
    const on = state.toggleFav(c, code)
    if (on === null) { announce('最多放 12 个，先拿掉一个'); b.querySelector('span').textContent = '最多放 12 个，先拿掉一个'; return }
    b.setAttribute('aria-pressed', String(on))
    say()
  } }, icon('star'), el('span', {}))
  const say = () => { b.querySelector('span').textContent = !state.isFav(c, code) ? '放进我常看的' : state.kept ? '在「我常看的」里' : '在「我常看的」里，但浏览器不让存，刷新后会没有' }
  say()
  return b
}

const edges = chart => { const p = chart.querySelector('.plot'); return [p.dataset.from, p.dataset.to] }

/** 「这个数怎么来的」：看之前想知道的几样，一样一行。 */
function about(state, c, meta) {
  const e = meta.entry, f = meta.fields.find(x => x.field === c.field), can = usable(e), m = model(state.index)
  const line = (k, ...v) => el('div', {}, el('dt', {}, k), el('dd', {}, ...v))
  const older = e.start && e.first && e.start < e.first
  const checked = e.rows ? state.index.summary.last_check?.utc : null, still = e.asked && e.changed && e.changed < e.asked   // 全库检查一次查所有有数据的表
  return el('section', { class: 'facts-box', 'aria-labelledby': 'about-h' }, el('h2', { id: 'about-h' }, '这个数怎么来的'), el('dl', { class: 'facts' },
    line('能不能用', el('span', { class: `can ${can.can}` }, can.title), can.list.map(x => el('span', { class: 'sub-1' }, x.say, x.fix ? ` ${x.fix}` : ''))),
    c.unit && c.unit !== '—' ? line('单位', /^随/.test(c.unit) ? '每行不同，要看同一行的单位列' : c.unit === '小数比例' ? '小数（0.05 就是 5%）' : c.unit) : null,
    c.know !== '-' && (c.know || f?.note) ? line('要知道', c.know || f.note) : null,
    e.rows ? line('库里有', e.first ? `${day(e.first)} 到 ${day(e.last)}` : '现有名单，没有历史', older && m.pilot ? el('span', { class: 'sub-1' }, `来源最早到 ${day(e.start)}，更早的还没有下载`) : null) : null,
    e.freq ? line('多久更新', FREQ[e.freq] ?? e.freq) : null,
    e.rows && e.asked ? line('最近更新', `${timeText(e.asked)}，${movedText(e).join('，')}`, still ? el('span', { class: 'sub-1' }, `上一次有变化是 ${timeText(e.changed)}`) : null, e.skip ? el('span', { class: 'sub-1' }, e.skip) : null) : null,
    checked ? line('最近检查', `${timeText(checked)}，${checkText(e)}`, el('span', { class: 'sub-1' }, '时刻都是 UTC。', el('a', { href: `#/quality?q=${encodeURIComponent(c.table)}&o=${encodeURIComponent(c.table)}` }, '每一次更新和检查'))) : null,
    line('在哪张表', el('a', { href: tableHref(c.table, c.field) }, e.name), el('span', { class: 'sub-1' }, e.row ?? '')),
    line('来源', e.source_id === 'tushare' ? 'tushare' : `${e.source}（${e.role}）`, el('code', {}, `${c.table}.${c.field}`))))
}

/** 同一类里别的数：接着看，不用退回去。 */
function alike(state, c, at) {
  const list = state.finder.themes.find(t => t.name === c.theme)?.items.filter(x => x !== c && x.has) ?? []
  if (!list.length) return null
  const mine = perStock(c) ? at : null, date = commonDate(list), codeOf = x => (mine && perStock(x) ? mine : state.codeFor(x))
  return el('section', { class: 'same', 'aria-labelledby': 'same-h' }, el('h2', { id: 'same-h' }, el('a', { href: themeHref(c.theme) }, c.theme), date ? el('time', {}, date) : null),
    el('div', { class: 'rows' }, list.map(x => row(state, x, { code: codeOf(x), own: mine ? state.nameOf(mine) : '', date }))))
}
