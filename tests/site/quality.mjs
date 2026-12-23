// tests/site/test_quality.py 调用：在 Node 里跑「数据质量」总表的排、筛、搜、下载（site/js/track.js）。用法：node quality.mjs <站点数据目录>
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { createFinder } from '../../site/js/finder.js'
import { choose, read, write, sorted, picked, lately, sheet, movedText, skipText, dueText, timeText, checkText } from '../../site/js/track.js'

const get = f => JSON.parse(readFileSync(join(process.argv[2], f), 'utf8'))
const index = get('index.json'), finder = createFinder(index, get('finder.json').items)
const ids = q => choose(index, finder, read(q)).rows.map(t => t.id)
const T = x => ({ id: 'x', name: '甲', rows: 1, check: 'OK', freq: '日', ...x })
const win = ['20261209', '20261210', '20261211', '20261212', '20261213', '20261214', '20261215']
const fake = { summary: { window: win }, tables: [{ id: 'daily', first: '20261210', last: '20261215', recent: [0, 5, 5, 0, 0, 0, 5] }] }
const days = x => lately(T({ first: '20261210', last: '20261211', recent: [0, 3, 3, 0, 0, 0, 0], ...x }), fake).map(d => d.is)
const last = [T({ id: 'a', last: '20261217' }), T({ id: 'b', last: null }), T({ id: 'c', last: '20260930' })]
const link = '#/quality?q=%E5%B8%82%E7%9B%88%E7%8E%87&c=%E8%82%A1%E4%B8%9C%E5%92%8C%E5%88%86%E7%BA%A2&s=late&by=asked&desc=1&none=1&o=daily%2Cmargin'
const [cols, rows] = sheet(index.tables, index, finder, () => '能用')
console.log(JSON.stringify({
  all: ids('').length, none: choose(index, finder, read('')).none.length, pe: ids('q=市盈率'), typo: ids('q=市赢率')[0], margin: ids('q=融资融券'), nothing: ids('q=zzzz'), late: ids('s=late'), part: ids('s=part'),
  up: sorted(last, 'last', false).map(t => t.id), down: sorted(last, 'last', true).map(t => t.id),
  link: write(read(link.split('?')[1])) === link, bare: write(read('s=<b>&by=toString')),
  unchecked: [[{ asked: '2026-12-19T00:00:00Z' }], [{ asked: '2026-12-20T00:00:00Z' }], [{ asked: '2026-12-10', changed: '2026-12-20T00:00:00Z' }], [{ asked: null }]].map(([x]) => picked(T(x), 'unchecked', '2026-12-19T12:00:00Z')),
  moved: [{ add: 5577, edit: 3, drop: 0 }, { add: 0, edit: 0, drop: 0 }, { add: null, edit: 0, drop: null }, null].map(moved => movedText(T({ moved })).join('，')), empty: movedText(T({ rows: 0, moved: { add: 0, edit: 0, drop: 0 } })),
  skip: skipText({ skip: '12-18 那轮没轮到它：这张表一周取一次，上次去取是 12-17' }), due: [dueText({ last: '20260930', due: '2026Q3' }), dueText({ last: '2026Q3', due: '2026Q3' }), dueText({ last: '20261216', due: '20261217' })], time: [timeText('2026-12-10'), timeText('2026-12-18T02:46:11Z')],
  check: [checkText(T({})), checkText(T({ unsure: [1, 2] })), checkText(T({ check: 'WARN', issues: [1] })), checkText(T({ rows: 0 }))],
  days: { late: days({ late: true, due: '20261215' }), quiet: days({}), listed: days({ issues: [{ kind: '缺交易日', days: [['20261215', 0]] }] }), weekly: days({ freq: '周' }) },
  sheet: [cols.length, rows.length, [...new Set(rows.map(r => r.length))], rows.find(r => r[1] === 'margin_coll')],
}))
