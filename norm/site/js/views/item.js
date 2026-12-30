// 单独一个对象的页（上证指数、螺纹钢；从全部股票里点进来的那一只）：是什么、现在多少、最近怎么走、怎么拿走。左边看，右边拿。
// 市盈率、成交额这种一只股票一个数的，点进去先到「全部股票」（many.js），不到这一页。
import { el, num, day, failure, copy, icon } from '../ui.js'
import { verdict as usable, FREQ, sourceOf, howOf, stageText, span } from '../model.js'
import { AUTO } from '../eaqs-data.js'
import { timeText, movedText, checkText } from '../track.js'
import { row, big, verdict, sentence, standIn, ledger, long, commonDate, fade, star, rawTag } from '../pieces.js'
import { createTake } from '../take.js'
import { perStock } from '../finder.js'
import { themeHref, tableHref, manyHref, itemOf } from '../state.js'
import { which } from './many.js'
import { ROWS } from '../market.js'
import { rhythm, isReport } from '../figures.js'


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
  const at = code && perStock(c) ? code : c.code, who = state.who(c, at), end = state.index.summary.data_end
  const hold = el('div', { class: 'hold' }), side = el('div', { class: 'r' }, el('div', { class: 'skel', 'aria-hidden': 'true' }, el('span'), el('span'), el('span')))
  main.replaceChildren(el('article', { class: 'one' },
    el('div', { class: 'l' },
      el('nav', { class: 'crumb', 'aria-label': '位置' }, el('a', { class: 'up1', href: '#/', title: '按 Esc 也能退回去' }, icon('right'), '全部的数'), el('a', { href: themeHref(c.theme) }, c.theme)),
      el('h1', { class: 'ttl', tabindex: '-1' }, who ? el('span', { class: 'whose' }, who) : null, c.name, rawTag(c), (perStock(c) ? /^\d{6}\.[A-Z]{2}$/.test(at ?? '') : c.series || c.other) ? star(state, c, at) : null),
      c.plain ? el('p', { class: 'say-1' }, c.plain) : null, which(state, c, 'one', at), hold),
    side, alike(state, c, at)))
  let take = null, chart = null, said = null, bare = false, facts = null, range = null   // range：这个数自己的第一天和最后一天，没读完之前是空的
  const candle = el('a', { class: 'lk', hidden: true, href: tableHref(c.table, c.field, { k: at, v: 'k' }) }, '看 K 线')   // 这张表里开高低收都有的才露出来（下面读到表的说明以后）

  const fill = s => {
    bare = !s.length
    if (take) take.root.hidden = bare   // 一个数也没有的：代码、下载取回来也是空的，不放
    if (!s.length) {
      facts?.often(s)
      hold.replaceChildren(el('p', { class: 'none' }, '没有这个数'), el('p', { class: 'why-1' }, ROWS[c.table]?.[2] ?? `${who || '它'}在库里没有「${c.name}」。`, c.all ? el('a', { class: 'lk', href: manyHref(c) }, `看有这个数的 ${num(c.all.have)} ${perStock(c) ? '只' : c.all.each.slice(0, 1)}`) : ''))
      return
    }
    const wide = s.length > 12
    chart = wide ? long(c, s, (a, b) => take?.set(a, b)) : null
    said = s
    take?.latest(s)
    facts?.often(s)
    hold.replaceChildren(big(c, s), verdict(c, s, end, [candle, el('button', { type: 'button', class: 'lk', title: sentence(c, who, s), onclick: ev => copy(sentence(c, who, s), ev.currentTarget) }, el('span', { class: 'lbl' }, '复制这句话'))]), chart ?? '', ...ledger(c, s, { max: wide ? 8 : 12 }))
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
  candle.hidden = !at || !meta.shape.chart?.ohlc?.includes(c.field)
  take = createTake(state, meta, c, at, who)
  take.root.hidden = bare
  facts = about(state, c, meta, at)
  side.replaceChildren(take.root, facts.root)
  fade(side)
  if (chart) take.set(...edges(chart))
  if (said) take.latest(said)
  if (said || bare) facts.often(said ?? [])
  if (c.has) more().catch(() => {})
  return null

  /** 这个数自己从哪天到哪天，知道了才写：一张表里放着好多只、好多个指标，不能拿整张表的起止顶上。 */
  function known(a, b) { if (!alive() || !a || range) return; range = [a, b]; facts.have(a, b); if (at) take.own(a, b) }

  /** 库里还有更早的：文件不大就接着读全，大了放一个按钮，写明要下载多少。 */
  async function more() {
    const s = await state.series.recent(c, at), ends = all => known(all[0][0], all.at(-1)[0])
    if (!at) known(meta.entry.first, meta.entry.last)
    if (!s.length || !meta.entry.first) return
    if (meta.entry.first >= s[0][0]) return ends(s)
    const rate = new Map(s.map(x => [x[0], x[2]])), put = all => { if (alive() && all.length > s.length) fill(all.map(x => (rate.get(x[0]) === undefined ? x : [...x.slice(0, 2), rate.get(x[0])]))) }
    const load = async () => { const all = await state.series.all(c, at); put(all); if (all.length) ends(all) }
    const bytes = await state.series.cost(c, at)
    if (bytes <= AUTO / 2) return load().catch(() => {})   // 没读到也不打扰：最近的已经在页面上
    // 全部历史很大的（个股日线三十多年）：先自动读近一年，更早的等人点
    const last = s.at(-1)[0], start = `${last.slice(0, 4) - 1}${last.slice(4)}`
    if (/^\d{8}$/.test(last) && await state.series.cost(c, at, start) <= AUTO) await state.series.year(c, at, start).then(put, () => {})
    const own = at && await state.series.boundsCost(c, at) <= AUTO / 2 ? await state.series.bounds(c, at).catch(() => null) : null
    if (!alive()) return
    if (own) known(...own)
    if (own && said && said[0][0] <= own[0]) return   // 上市不到一年的：已经读全了
    const b = el('button', { type: 'button', class: 'btn', onclick: async () => { b.disabled = true; b.textContent = '正在读…'; try { await load() } catch (err) { b.disabled = false; b.textContent = `没读到，再试一次（${err.message}）` } } }, `看${range ? ` ${day(range[0])} 以来的` : '更早的'}（要读约 ${Math.round(bytes / 1e6)} MB）`)
    hold.append(el('p', { class: 'acts' }, b))
  }
}

const edges = chart => { const p = chart.querySelector('.plot'); return [p.dataset.from, p.dataset.to] }

/** 「这个数怎么来的」：看之前想知道的几样，一样一行。 */
function about(state, c, meta, at) {
  const e = meta.entry, listed = state.index.tables.find(t => t.id === e.id) ?? e, f = meta.fields.find(x => x.field === c.field), can = usable({ ...e, issues: e.issues?.filter(i => !i.only || !at || i.only.includes(at)) })   // 只说别的品种的提醒不挂到这一个上
  const line = (k, ...v) => el('div', {}, el('dt', {}, k), el('dd', {}, ...v))
  const slot = k => { const dd = el('dd'), n = el('div', { hidden: true }, el('dt', {}, k), dd); return [n, (...v) => { dd.replaceChildren(...v.filter(Boolean)); n.hidden = false }] }   // 读到了才写的那几行
  const [haveLine, putHave] = slot('库里有'), [oftenLine, putOften] = slot('多久更新'), [fromLine, putFrom] = slot('怎么来的')
  const many = meta.fields.some(x => x.field === 'SRC_TABLE') && at   // 好多张来源表拼起来的：每一行写着自己是哪张来的，只说这个数自己那一张
  const cameFrom = (list, how) => putFrom(how, list.length ? el('span', { class: 'sub-1' }, '来自 tushare 的 ', list.flatMap((x, i) => [i ? '、' : '', state.index.tables.some(t => t.id === x) ? el('a', { href: tableHref(x) }, x) : x])) : '')
  if (e.rows && !e.first) putHave('现有名单，没有历史')
  if (e.freq === '停更' || !c.series && !perStock(c)) putOften(FREQ[e.freq] ?? e.freq ?? '—')
  if (many) state.db.query(c.table, { codes: [at], fields: ['SRC_TABLE'], limit: Infinity }).then(r => { const i = r.columns.indexOf('SRC_TABLE'); cameFrom([...new Set(r.rows.map(x => x[i]).filter(Boolean))], f?.how || '来源原样') }).catch(() => {})
  else cameFrom([].concat(f?.api ?? []), howOf(f))
  const checked = e.rows ? state.index.summary.last_check?.utc : null, still = e.asked && e.changed && e.changed < e.asked   // 全库检查一次查所有有数据的表
  const root = el('section', { class: 'facts-box', 'aria-labelledby': 'about-h' }, el('h2', { id: 'about-h' }, '这个数怎么来的'), el('dl', { class: 'facts' },
    line('能不能用', el('span', { class: `can ${can.can}` }, can.title), can.list.map(x => el('span', { class: 'sub-1' }, x.say, x.fix ? ` ${x.fix}` : ''))),
    c.unit && c.unit !== '—' ? line('单位', /^随/.test(c.unit) ? '每行不同，要看同一行的单位列' : c.unit === '小数比例' ? '小数（0.05 就是 5%）' : c.unit) : null,
    c.know !== '-' && (c.know || f?.note) ? line('要知道', c.know || f.note) : null,
    haveLine, oftenLine,
    e.rows && e.asked ? line('最近更新', `${timeText(e.asked)}，${movedText(e).join('，')}`, still ? el('span', { class: 'sub-1' }, `上一次有变化是 ${timeText(e.changed)}`) : null, e.skip ? el('span', { class: 'sub-1' }, e.skip) : null) : null,
    checked ? line('最近检查', `${timeText(checked)}，${checkText(e)}`, el('span', { class: 'sub-1' }, '时刻都是北京时间。', el('a', { href: `#/quality?q=${encodeURIComponent(c.table)}&o=${encodeURIComponent(c.table)}` }, '每一次更新和检查'))) : null,
    line('在哪张表', el('a', { href: tableHref(c.table, c.field, { k: at }) }, e.name), el('span', { class: 'sub-1' }, e.row ?? '')),
    fromLine,
    line('来源', sourceOf(e), el('code', {}, `${c.table}.${c.field}`), el('span', { class: 'sub-1' }, `${e.layer}，${stageText(listed)}。`))))
  return { root,
    /** 这个数自己的第一天和最后一天。只有最近一小段、来源还有更早的，写明。 */
    have(a, b) { const short = e.stage !== '正式' && e.start && e.start < a && span(b)?.[1] - span(a)?.[0] < 60 * 864e5; putHave(`${day(a)} 到 ${day(b)}`, short ? el('span', { class: 'sub-1' }, `来源最早到 ${day(e.start)}，更早的还没有下载`) : '') },
    /** 多久一期：看这个数自己最近几期隔多久，和「比上个月」同一个算法。 */
    often(s) { const x = isReport(c) ? '' : rhythm(s); if (e.freq !== '停更') putOften(x === '年' ? '每年' : FREQ[x] ?? FREQ[e.freq] ?? e.freq ?? '—') } }
}

/** 同一类里别的数：接着看，不用退回去。 */
function alike(state, c, at) {
  const list = state.finder.themes.find(t => t.name === c.theme)?.items.filter(x => x !== c && x.has) ?? []
  if (!list.length) return null
  const mine = perStock(c) ? at : null, date = commonDate(list), codeOf = x => (mine && perStock(x) ? mine : x.code)
  return el('section', { class: 'same', 'aria-labelledby': 'same-h' }, el('h2', { id: 'same-h' }, el('a', { href: themeHref(c.theme) }, c.theme), date ? el('time', {}, date) : null),
    el('div', { class: 'rows' }, list.map(x => row(state, x, { code: codeOf(x), own: mine ? state.nameOf(mine) : '', date }))))
}
