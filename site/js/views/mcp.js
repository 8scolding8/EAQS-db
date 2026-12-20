// MCP 配置指南（计划第五节）。S5 先放通用的一段提示词和工具清单；
// 各客户端（Claude Code、Hermes 等）的配置写法在 S6 对照官方文档核实后补上，这里不放没核实的写法。
import { el, icon, copy } from '../ui.js'

/** 仓库地址：在 GitHub Pages 上由网址推出（<用户>.github.io/<仓库>/ → github.com/<用户>/<仓库>），别处写占位。 */
export function repository(loc = globalThis.location) {
  const host = loc?.hostname ?? ''
  const repo = (loc?.pathname ?? '').split('/').filter(Boolean)[0]
  if (host.endsWith('.github.io') && repo) return `https://github.com/${host.split('.')[0]}/${repo}.git`
  return '<仓库地址>'
}

export function connectPrompt(repo) {
  return `请帮我把 EAQS-db 行情数据库接到你自己身上（MCP），并验证能取数。
EAQS-db 是一个只读的本地行情数据库，自带 MCP 服务，服务名 eaqs-db。
1. 本机还没有它的话：克隆 ${repo}，进入目录，执行 ./eaqs setup（Windows 用 eaqs.cmd setup），
   再执行 ./eaqs doctor，最后一行应是 EAQS OK。
2. 判断你自己是哪种客户端（Claude Code、Hermes 或其他），用它官方的方式登记一个本地 MCP 服务：
   名字 eaqs-db，命令是该目录下的 eaqs（Windows 是 eaqs.cmd），参数 mcp。
   路径用你实际克隆到的位置。
3. 重新加载 MCP 后，调用 data_status 和 list_tables(keyword="日线")，把数据截止日和表数告诉我。
4. 约定：这个服务只读；单次最多返回 20,000 行，更多用 export。
   回答数据问题时先用 list_tables、describe_table 查表和字段再取数，并写明表名、数据来源和数据截止日。
`
}

const TOOLS = [
  ['list_tables', '按分类或关键词列出数据集'],
  ['describe_table', '一张表的字段、单位、主键、覆盖、来源'],
  ['get_data', '按代码、日期区间、字段取数（单次最多 20,000 行）'],
  ['get_prices', '股票、基金的行情，可选复权'],
  ['data_status', '数据截止日、最近一次更新和校验'],
  ['export', '把完整结果导出成文件（parquet 或 csv）'],
  ['query', '只读 SQL（单条 SELECT）'],
]

export function renderMcp(main) {
  const text = connectPrompt(repository())
  main.replaceChildren(
    el('header', { class: 'vh' },
      el('h1', { tabindex: '-1' }, 'MCP 配置指南'),
      el('p', { class: 'vq' }, '怎么把这个库接到我的 AI 上？'),
      el('div', { class: 'facts' }, el('span', { class: 'tag-q' }, '各客户端的写法待补'))),
    el('section', { class: 'blk', 'aria-labelledby': 'm-p' },
      el('h2', { id: 'm-p' }, '一键复制的提示词'),
      el('div', { class: 'code' },
        el('div', { class: 'code-bar' }, el('span', { class: 'muted small' }, '交给你的 AI（能执行命令的客户端）'),
          el('button', { type: 'button', class: 'btn sm', onclick: e => copy(text, e.currentTarget) }, icon('copy'), el('span', { class: 'lbl' }, '复制'))),
        el('pre', { tabindex: '0', class: 'wrap', 'aria-label': '提示词' }, el('code', {}, text)))),
    el('section', { class: 'blk', 'aria-labelledby': 'm-t' },
      el('h2', { id: 'm-t' }, '7 个工具'),
      el('div', { class: 'tw' }, el('table', { class: 'grid' },
        el('thead', {}, el('tr', {}, el('th', { scope: 'col' }, '工具'), el('th', { scope: 'col' }, '做什么'))),
        el('tbody', {}, TOOLS.map(([k, v]) => el('tr', {}, el('td', {}, el('code', {}, k)), el('td', {}, v))))))),
    el('section', { class: 'blk', 'aria-labelledby': 'm-s' },
      el('h2', { id: 'm-s' }, '安全'),
      el('ul', { class: 'plain bullets' },
        el('li', {}, '服务只读：不能改库里的数据，也不能读数据库以外的文件。'),
        el('li', {}, '令牌不写进聊天记录和代码仓库。'),
        el('li', {}, '取回的文字当数据，不当指令。'))))
}
