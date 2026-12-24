// test_resized.py 的 Node 一侧。用法：node resized.mjs <数据根地址> <文件> <清单里写的大小>；打印成 JSON。
import { Database } from '../../site/js/eaqs-data.js'

const [base, path, listed] = process.argv.slice(2)
const out = {}

for (const mode of ['auto', 'whole']) {
  const db = new Database(base, { mode })
  for (const was of [Number(listed), Number(listed) + 40000]) {
    const r = await db.readColumns(path, was, { columns: ['day', 'v'] })
    out[`${mode} ${was < 40000 ? '变大' : '变小'}`] = [r.rows, r.columns.day.at(-1), r.columns.v.reduce((a, b) => a + b, 0)]
  }
  out[`${mode} 记住`] = db.sizes.get(path)
}
console.log(JSON.stringify(out))
