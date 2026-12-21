// tests/site/test_failover_page.py 调用：换源期间详情页的三种写法（site/js/snippets.js）。
// 用法：node failover.mjs <输入 JSON 文件>
//   输入 {"cases": [{"meta": 站点数据里一张表的详情（只要 id、entry、shape、fields、failover）, "q": {start, end, codes, columns}}]}
// 输出（标准输出）：[{"request": …, "python": …, "sql": …, "prompt": …}]
import { readFile } from 'node:fs/promises'
import * as snip from '../../site/js/snippets.js'

const input = JSON.parse(await readFile(process.argv[2], 'utf8'))
const out = input.cases.map(({ meta, q }) => {
  const r = snip.request(meta, q)
  return { request: r, python: snip.python(r), sql: snip.sql(r), prompt: snip.prompt(r) }
})
process.stdout.write(JSON.stringify(out))
