// tests/site/test_sheet.py 调用：在 Node 里跑「一张表」那一页的几条规矩（site/js/sheet.js、eaqs-data.js），结果打成一行 JSON。
// 用法：node sheet.mjs <数据根目录>。直接读本机文件，不起服务。
import { readFile } from 'node:fs/promises'
import { pathToFileURL, fileURLToPath } from 'node:url'
import { Database, asNumbers, plainly, normalizeDate, OFFLINE } from '../../site/js/eaqs-data.js'
import { cell, choose, labelOf, tidyRows } from '../../site/js/sheet.js'

const fetch = async (url, { headers = {} } = {}) => {
  let body
  try { body = await readFile(fileURLToPath(url)) } catch { return new Response(null, { status: 404 }) }
  const m = /bytes=(\d+)-(\d+)/.exec(headers.Range ?? '')
  return m ? new Response(body.subarray(+m[1], +m[2] + 1), { status: 206 }) : new Response(body)
}
const base = pathToFileURL(`${process.argv[2]}/`).href
const db = new Database(base, { fetch }), cut = new Database(base, { fetch: () => Promise.reject(new TypeError('Failed to fetch')) })
const fields = [{ field: 'nums', unit: '次' }, { field: 'day', unit: '—' }, { field: 'part', unit: '元' }, { field: 'code', unit: '次', values: { 1: '一' } }, { field: 'hole', unit: '%' }]
const raw = [['4', '20261217', '1.5', '1', ''], ['10', '20261216', '没给', '1', '-2.50'], [null, '20261215', '2', '1', '1e3']]
const got = asNumbers(fields.map(f => f.field), raw, fields)
const holding = { shape: { code: 'ts_code', date: 'end_date', key: ['ts_code', 'end_date', 'symbol', 'ann_date'] } }
const nh = [['000300.SH', '20261217', -1.5], ['ZN.NH', '20261217', 0.0249], ['CU.NH', '20261217', null]], index = { id: 'index_daily', fields: [{ field: 'pct_chg', unit: '%' }] }
const nhGot = tidyRows(index, ['ts_code', 'trade_date', 'pct_chg'], nh), hot = tidyRows({ id: 'ths_hot', fields: [] }, ['data_type', 'rank'], [['热股', 3], ['ETF', 88123]])
const why = async job => { try { await job(); return null } catch (e) { return e.message } }

console.log(JSON.stringify({
  numbers: got.rows, kept: got.rows.map(got.was).every((r, i) => r === raw[i]), untouched: raw[0][0],
  time: [cell({ field: 'first_time' }, '94439'), cell({ field: 'last_time' }, '145130'), cell({ field: 'qt_time' }, '08:54:55')],
  tags: [cell({ field: 'concept' }, '["\\u4e91\\u529e\\u516c", "Web3.0"]'), cell({ field: 'concept' }, '["坏的')],
  units: [cell({ field: 'vol', unit: '随行单位' }, 300, '', '', '万份'), cell({ field: 'vol', unit: '随行单位' }, 300)],
  label: [labelOf({ code: 'ts_code', key: ['ts_code', 'name'] }, ['ts_code', 'name']), labelOf({ code: 'ts_code', key: ['ts_code'] }, ['ts_code', 'name']), labelOf({ code: 'name', key: ['name'] }, ['name'])],
  holding: choose(holding, [['a.OF', '20260930', '600519.SH', 5], ['a.OF', '20260930', '300750.SZ', 4]], ['ts_code', 'end_date', 'symbol', 'mkv'], 'mkv', 5),
  nanhua: nhGot.rows.map(x => x[2]), nanhuaKept: nhGot.rows.map(nhGot.was).every((r, i) => r === nh[i]), hot: hot.rows.map(x => x[1]),
  beside: choose({ id: 'forecast_vip', shape: { code: 'ts_code', date: 'end_date', key: ['ts_code', 'end_date'] } }, [['a', '20261231', '扭亏', 5, 1], ['b', '20261231', '预增', 4, 2]], ['ts_code', 'end_date', 'type', 'p_change_min', 'p_change_max'], 'p_change_max', 5),
  dates: [['day', '2026-12-8'], ['day', '2026/12/08'], ['day', '2026年12月8日'], ['day', '20261208'], ['day', '2026-12'], ['day', '12-8'], ['month', '2026-9'], ['month', '2026-09-30'], ['quarter', '2026q3']].map(x => normalizeDate(...x)),
  offline: [OFFLINE, plainly(new TypeError('Failed to fetch dynamically imported module: x')).message, plainly(new Error('读不到 a：HTTP 404')).message,
    await why(() => cut.index()), await why(() => cut.query('daily'))],
  names: await db.names('fund').then(m => [m.size > 30000, m.get('511990.SH') ?? null], e => e.message),
}))
