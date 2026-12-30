// 另一个线程：替页面读数据文件（eaqs-data.js 的 readJob）。收 { id, job }，回 { id, got } 或 { id, error }。只连本站，和页面是同一份读数代码。
import { opener, readJob, parquetLibs } from './eaqs-data.js'
import { blocks } from './rows.js'

const at = opener()
parquetLibs().catch(() => {})   // 读数库先装上，不等第一次要数
onmessage = async ({ data: { id, job } }) => {
  try { const got = await readJob(at, job); postMessage({ id, got }, blocks(got)) } catch (err) { postMessage({ id, error: err?.message || String(err) }) }
}
