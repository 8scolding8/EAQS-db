// tests/site/test_many_code.py 调用：把一批条件变成代码和提示词。
// 用法：node many_code.mjs <站点数据目录> <输入 JSON>；输入 [{…spec, columns: [["表", "字段"]…], meta?: 改掉表详情里的哪几样}]
import { readFile } from 'node:fs/promises'
import { manyCode, GROUPS, TAGS } from '../../site/js/many-code.js'

const [root, input] = process.argv.slice(2)
const read = async p => JSON.parse(await readFile(p, 'utf8'))
const { items } = await read(`${root}/finder.json`)
const out = []
for (const c of await read(input)) {
  const columns = []
  for (const [table, field] of c.columns) {
    const meta = { ...await read(`${root}/tables/${table}.json`), ...c.meta }
    columns.push({ meta, item: items.find(i => i.table === table && i.field === field) })
  }
  try { out.push(manyCode({ ...c, columns })) } catch (err) { out.push({ error: err.message }) }
}
process.stdout.write(JSON.stringify({ cases: out, groups: GROUPS, tags: TAGS }))
