// S4 的临时页面：读站点数据、列出全部表；点一张表，用读数模块取最新一天的数据（证明浏览器能分段读 Parquet）。
// 正式界面（数据目录、详情、试运行、导出、图表、MCP 指南）在 S5 做。
import { Database, text } from './eaqs-data.js'

const db = new Database('data/')
const app = document.getElementById('app')

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag)
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v)
  for (const c of children) node.append(c instanceof Node ? c : document.createTextNode(String(c)))
  return node
}

function grid(columns, rows) {
  const head = el('tr', {}, ...columns.map(c => el('th', {}, c)))
  return el('table', {}, el('thead', {}, head), el('tbody', {}, ...rows.map(r => el('tr', {}, ...r.map(v => el('td', {}, text(v)))))))
}

async function show(id, out) {
  out.replaceChildren(el('p', {}, `正在读取 ${id}…`))
  const meta = await db.table(id)
  const last = meta.files.map(f => f.last).filter(Boolean).sort().at(-1)
  const r = await db.query(id, last ? { start: last, end: last, limit: 20 } : { limit: 20 })
  out.replaceChildren(
    el('p', {}, `${meta.entry.name}（${id}，${meta.shape.kind}）：读了 ${r.files.length} 个文件，`
      + `共 ${r.total} 行${r.truncated ? '，只显示前 20 行' : ''}；读数方式 ${r.mode ?? '—'}${r.fallback ? '（' + r.fallback + '）' : ''}；用时 ${r.ms} 毫秒`),
    grid(r.columns, r.rows))
}

try {
  const index = await db.index()
  const s = index.summary
  const out = el('section')
  app.replaceChildren(
    el('h1', {}, 'EAQS-db 数据库看板（S4 临时页面）'),
    el('p', {}, `${s.tables} 张表，有数据 ${s.with_data} 张；数据截至 ${s.data_end ?? '—'}；校验 ${Object.entries(s.levels).map(([k, v]) => k + ' ' + v).join('，')}`),
    el('p', { class: 'muted' }, '点一张有数据的表，读它最新一天的前 20 行：'),
    el('div', {}, ...index.tables.filter(t => t.rows).map(t => {
      const b = el('button', { type: 'button' }, `${t.name}（${t.id}）`)
      b.addEventListener('click', () => show(t.id, out).catch(err => out.replaceChildren(el('p', {}, '读取失败：' + err.message))))
      return b
    })),
    out)
} catch (err) {
  app.replaceChildren(el('p', {}, '读不到站点数据：' + err.message))
}
