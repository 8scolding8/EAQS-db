// tests/site/test_model.py 调用：在 Node 里跑看板的换算模块（site/js/model.js），把结果打成一行 JSON。用法：node model.mjs <index.json>
import { readFileSync } from 'node:fs'
import { model, params, filtered, reasons, zeroNote, verdict, isThin, stateOf, sameNumber, unitText } from '../../site/js/model.js'
import { backups, partOf } from '../../site/js/views/sources.js'

const index = JSON.parse(readFileSync(process.argv[2], 'utf8'))
const m = model(index), q = s => filtered(index, params(s))
const copy = change => { const d = JSON.parse(JSON.stringify(index)); change(d); return model(d) }
// 假的「历史补全」：有起点的表按年补满
const fill = share => copy(d => d.tables.forEach((t, i) => {
  if (!t.start || !t.rows || i % 100 >= share * 100) return
  t.first = t.start
  t.years = Array.from({ length: 2027 - +t.start.slice(0, 4) }, (_, k) => [+t.start.slice(0, 4) + k, 1000 * (k + 1)])
}))
const table = x => ({ kind: 'panel', rows: 1, ...x })
const issue = (kind, x) => ({ kind, level: 'WARN', fields: [], n: 0, k: 1, days: [], ...x })
const say = (i, t = {}) => reasons({ last: '20261217', issues: [i], ...t })[0]
console.log(JSON.stringify({
  title: [m.years, m.held, m.heldText, m.pilot, m.sessions],
  states: index.tables.reduce((a, t) => ({ ...a, [stateOf(t)]: (a[stateOf(t)] ?? 0) + 1 }), {}),
  thin: index.tables.filter(isThin).map(t => t.id),
  // 事件类的表某一年忽然多起来是真事（2006 年股改加 G，曾用名多了 5 倍），面板表也只看最后两年
  notThin: [isThin(table({ kind: 'event', years: [[2004, 400], [2005, 447], [2006, 2416]] })), isThin(table({ years: [[2005, 447], [2006, 2416], [2007, 2500]] })), isThin(table({ years: [[2025, 832], [2026, 6348]] }))],
  // 中间缺很多年：断开成两段
  gap: copy(d => { const t = d.tables.find(x => x.id === 'daily'); t.first = '19990104'; t.years = [[1999, 9], [2000, 9], [2025, 9], [2026, 9]] }).byId.get('daily').blocks.map(b => [new Date(b.a).getUTCFullYear(), new Date(b.b - 1).getUTCFullYear()]),
  grow: [0, .3, .6, 1].map(s => fill(s).held), full: [fill(1).pilot, fill(1).heldText.endsWith('年')],
  listOnly: (() => { const x = copy(d => { d.tables = d.tables.filter(t => !t.start); d.summary.window = [] }); return [x.years, Number.isFinite(x.from), x.held] })(),
  search: [q('q=市盈率').length, q('q=zzzz').length, q('level=WARN').length, q('kind=event').length, q('q=<b>&g=股票数据').length],
  say: [say(issue('零价', { n: 3892, k: 9 }), { zeros: 118287 }), say(issue('没到最后一天')), say(issue('没到最后一天', { n: 58, expired: 58 })), say(issue('没到最后一天', { n: 30, expired: 28 })),
    say(issue('缺交易日', { days: [['20261210', 0]] })), say(issue('缺交易日', { k: 3 })), say(issue('没见过的规则', { n: 2 })), say(issue('没披露', { n: 234, k: 9 }))].map(x => [x.text, x.note ?? null]),
  zero: zeroNote({ zeros: 5 }),
  can: [verdict({ rows: 1, check: 'OK' }), verdict({ rows: 0, availability: '未下载' }), verdict({ rows: 1, check: 'WARN', issues: [issue('零价', { n: 2, can: 'part', say: '甲。', fix: '乙。' }), issue('没到最后一天', { can: 'ok', say: '丙。', fix: '' })] }),
    verdict({ rows: 1, check: 'WARN', issues: [issue('没见过的规则', { n: 2 })] }), verdict({ rows: 1, check: 'FAIL', issues: [issue('缺期数', { level: 'FAIL', k: 2 })] })].map(x => [x.can, x.list.map(y => y.say)]),
  unsaid: index.tables.filter(t => (t.issues ?? []).some(i => i.level === 'WARN' && !i.say)).map(t => t.id),
  unitText: ['手', '—', '', '未注明', '无量纲', '随品种报价单位'].map(unitText),
  // 考题判分：换算万和亿、整句贴进来、四舍五入都算对；差得远的、没有数字的不算
  same: [['10512.94 亿元', 1051293728498, '元'], ['成交量约 3.58 万手', 35752.02, '手'], ['2026-12-17 是 1.255 %', 1.255, '%'], ['000001.SZ 在 20261217 收 11.78 元', 11.78, '元'], ['１，３８４，５９９.５４', 1384599.54, '手'], ['1629890869 元', 1629890.86939, '千元'], ['−0.07', -0.07, '元']].map(x => sameNumber(...x)),
  differ: [['11.87', 11.78, '元'], ['2026-12-17 的数我不知道', 5, '元'], ['3.6 万手', 35752.02, '手'], ['1.05 亿元', 1051293728498, '元']].map(x => sameNumber(...x)),
  part: [partOf('margin（上交所部分）', 'margin'), partOf('daily（当日一行）、stk_limit、fund_daily（当日一行）', 'stk_limit'), partOf('fut_daily（中金所部分）、opt_daily（股指期权部分）', 'opt_daily'), partOf('trade_cal', 'trade_cal')],
  backups: backups('腾讯财经 TX-1（daily） / 中证指数 CSI-1（index_daily（中证系列指数））'),
}))
