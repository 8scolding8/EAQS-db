// tests/site/test_finder.py 调用：在 Node 里跑看板的搜索（site/js/finder.js），把结果打成一行 JSON。用法：node finder.mjs <_site 目录> <问法 JSON>
import { readFileSync } from 'node:fs'
import { createFinder, spans } from '../../site/js/finder.js'
import { asked, askedOnce, askedSay, notAlone } from '../../site/js/asked.js'

const read = n => JSON.parse(readFileSync(`${process.argv[2]}/${n}.json`, 'utf8'))
const f = createFinder(read('index'), read('finder').items, read('words').stocks, read('words').sw)
const ask = q => { const r = f.find(q); return r && { who: r.stock?.name ?? null, first: r.items[0]?.name ?? null, items: r.items.length, fields: r.fields.length, field: r.fields[0] ? `${r.fields[0].table?.id ?? r.fields[0].table}.${r.fields[0].field}` : null, table: r.tables[0]?.id ?? null,
  names: r.items.map(c => c.name), fixed: r.fixed?.to ?? null, maybe: r.maybe ?? null, wide: r.wide ?? null, sector: r.sector?.to ?? null, known: r.known ?? [], time: r.time ?? [], near: (r.near ?? []).map(s => s.name) } }
console.log(JSON.stringify({
  asked: Object.fromEntries(JSON.parse(process.argv[3]).map(q => [q, ask(q)])),
  nothing: f.find('   '),
  // 说了时间的：[时间词, 哪种数, 手上有哪几期, 库里最早到哪] → 给那一期，或者那一句话；今天固定当成 2026-12-23
  when: (process.argv[4] ? JSON.parse(process.argv[4]) : []).map(([w, kind, days, first]) => { const c = { name: kind === 'report' ? '归母净利润' : '收盘价', t: { kind } }, a = asked(w, c, days, '20261223'); return a && (a.at ?? askedSay(a, c, days.at(-1), { big: true, first })) }),
  // 手上只有十一月这一期的（12-09 公布）；财报按季度问的
  once: (process.argv[5] ? JSON.parse(process.argv[5]) : []).map(w => askedOnce(w, { name: 'CPI 同比' }, '十一月', '20261209', '20261223')),
  alone: [['二季度'], ['三季报'], ['上季度']].map(w => !!notAlone(w, { name: '归母净利润', table: 'income_vip', field: 'n_income_attr_p', t: { kind: 'report' } }))
    .concat(!!notAlone(['二季度'], { name: '总资产', table: 'balancesheet_vip', field: 'total_assets', t: { kind: 'report' } })),
  themes: f.themes.map(t => [t.name, t.items.length, t.tables.length]), homeless: read('index').tables.filter(t => !f.themesOf(t.id).length).map(t => t.id),
  people: ['宁德', '300750', 'ndsd', ''].map(q => f.stocks(q)[0]?.name ?? null),
  spans: [spans('市盈率（近12个月）', ['市盈率']), spans('中国10年期国债收益率', ['10年国债']), spans('ETF 收盘价', ['etf']), spans('收盘价', ['成交'])],
}))
