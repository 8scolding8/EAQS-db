// 「只要一部分行」的数（涨停股票、游资净买入额……）在单张表那一页「取一段」里怎么取（tests/site/test_part.py 调用）。
// 用页面自己的 Trial：改条件、去掉勾、取数、三种写法、导出 CSV。用法：node part.mjs <数据根地址> <输入 JSON>
// 输入 [{name, id, only, start, end, drop?: [去掉哪几列的勾], off?: 不筛}]；结果写到标准输出。
import { readFile } from 'node:fs/promises'
import { Database } from '../../site/js/eaqs-data.js'
import * as snip from '../../site/js/snippets.js'
import { Trial } from '../../site/js/views/detail.js'

const [base, input] = process.argv.slice(2), db = new Database(base), out = []
for (const c of JSON.parse(await readFile(input, 'utf8'))) {
  const trial = new Trial(db, await db.table(c.id), await db.sample(c.id), null)
  Object.assign(trial, { only: c.off ? null : c.only, part: c.only, onlyName: c.name })
  trial.q = { start: c.start, end: c.end, codes: [] }
  for (const f of c.drop ?? []) trial.chosen.delete(f)
  const cold = snip.python(trial.request())   // 还没运行、条件刚改的时候，代码也要带着筛选
  trial.accept(await trial.fetch())
  const r = trial.result, q = trial.request(), csv = trial.exported()
  out.push({ total: r.total, raw: r.raw, truncated: r.truncated, columns: r.columns, rows: r.rows.length,
    cells: r.rows.map(x => x.map(v => (typeof v === 'bigint' ? Number(v) : v))), whole: q.whole, cold,
    python: snip.python(q), sql: snip.sql(q), prompt: snip.prompt(q), csv: csv.name, lines: csv.body.replace(/"[^"]*"/g, '').trim().split(/\r?\n/).length - 1 })   // 格子里自己带换行的不算
}
console.log(JSON.stringify(out))
