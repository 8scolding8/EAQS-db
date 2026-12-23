// tests/site/test_market.py 调用：在 Node 里跑「全部股票」的算法（site/js/market.js）。用法：node market.mjs <站点数据目录>
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { createMarket, gist, edgesFor, splitter, readList, steady, ROWS } from '../../site/js/market.js'

const get = f => JSON.parse(readFileSync(join(process.argv[2], f), 'utf8')), words = get('words.json')
// 换到别的日子要读数据文件，这里给几行假的：同一家有两版的留后公告的，没有行的算停牌
const fake = { columns: ['trade_date', 'ts_code', 'pe_ttm', 'ann_date'], rows: [['20261201', words.stocks[0][0], 5, '20261101'], ['20261201', words.stocks[0][0], 7, '20261103'], ['20261201', words.stocks[0][0], 6, '20261102'], ['20261201', words.stocks[1][0], null, '20261101'], ['20261201', '000000.XX', 9, '20261101']] }
const asked = [], db = { json: async p => get(p.replace('_site/', '')), table: async () => ({ shape: { date: 'trade_date', code: 'ts_code' } }), query: async (id, q) => { asked.push({ ...q, limit: String(q.limit) }); return fake } }
const market = createMarket({ db }), pe = { table: 'daily_basic', field: 'pe_ttm', newest: ['ann_date'] }
const roster = await market.roster(), last = await market.sheet(pe), old = await market.sheet(pe, '20261201'), chg = await market.column({ table: 'daily', field: 'pct_chg' }, null, last.codes)
// 指数那天有、今天没有的：名字和类别去名单里查，名单里也没有的空着
const index = get('market/index_daily.json').codes[0], lists = { index_daily: { columns: ['trade_date', 'ts_code', 'close'], rows: [['20261201', index, 1], ['20261201', 'AAA.CSI', 2], ['20261201', 'BBB.CSI', 3]] }, names: { columns: ['ts_code', 'name'], rows: [['AAA.CSI', '退下来的指数']] }, tags: { columns: ['ts_code', 'category'], rows: [['AAA.CSI', '行业指数']] } }
const group = await createMarket({ db: { ...db, query: async (id, q) => lists[id] ?? lists[q.fields.includes('name') ? 'names' : 'tags'] } }).sheet({ table: 'index_daily', field: 'close' }, '20261201')
const cut = (edges, values, both) => { const s = splitter(edges, values, both); return { n: s.bands.length, at: values.map(s.of), side: s.bands.map(b => b.side ?? null) } }
const names = ['贵州茅台', '宁德时代'].map(n => roster.codes[roster.names.indexOf(n)])
console.log(JSON.stringify({
  last: { day: last.day, codes: last.codes.length, gone: last.gone.size, rows: last.rows, gist: gist(last.cols.pe_ttm), chg: gist(chg).n },
  old: { rows: old.rows, first: old.cols.pe_ttm.slice(0, 2), gone: old.gone.has(0) || old.gone.has(1), away: old.gone.size, outsiders: old.codes.length === last.codes.length, asked },
  group: ['AAA.CSI', 'BBB.CSI'].map(x => group.codes.indexOf(x)).map(i => [group.names[i], group.tags[i], group.cols.close[i]]), known: group.names[group.codes.indexOf(index)],
  cut: [cut([10, 20], [9.9, 10, 19.9, 20, -3], false), cut([-3, 0, 3], [-5, -3, -1, 0, 1, 3, 5], true), cut([-3, 0, 3], [-1, 1], true)],
  rows: Object.keys(ROWS),
  steady: JSON.parse(readFileSync(0, 'utf8') || '[]').map(([days, total, report]) => steady(days.map(d => new Map(Object.entries(d))), { total, report })),
  edges: edgesFor(Array.from({ length: 101 }, (_, i) => i)), few: edgesFor([1, 2, 3]),
  even: gist([4, 1, null, 3, 2]),
  list: [readList('贵州茅台\n宁德时代', roster), readList('600519, sz300750；某某公司', roster), readList('600519.SH 300750.sz 600519', roster), readList('sz600519', roster), readList('万 科A', roster), readList('', roster)],
  names,
}))
