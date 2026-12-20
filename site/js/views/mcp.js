// MCP 配置指南（计划第五节）。各客户端的写法只放官方文档里有的（2026-12-20 核对，出处写在每段下面），
// 写法和提示词在 ../guide.js（与 eaqs_api/_guide.py 逐字相同，tests/site 有比对）。三种情况：
// - eaqs serve 本机模式（/_eaqs/info.json 给了本机的命令）：写法里是这台电脑上的真实路径，可「测试连接」；
// - eaqs serve 令牌、统一登录模式：只给网址版，令牌处放占位符，不显示真令牌；
// - 公开网站（GitHub Pages）或别的静态服务器：给模板，实际写法让 eaqs mcp config 按那台电脑打印。
//   那里的 _eaqs/info.json 是 site/ 里写着 serve: false 的静态文件（不让这一下取不到而在控制台报 404）。
import { el, icon, copy, utc } from '../ui.js'
import { NAME, CHECKED, DOCS, TEMPLATE, snippets, unsafe, repository, connectPrompt, testConnection } from '../guide.js'

const LABELS = { 'claude-code': 'Claude Code', hermes: 'Hermes', json: 'JSON' }
const CLIENTS = Object.entries(LABELS)

const TOOLS = [
  ['list_tables', '按分类或关键词列出数据集'],
  ['describe_table', '一张表的字段、单位、主键、覆盖、来源'],
  ['get_data', '按代码、日期区间、字段取数（单次最多 20,000 行）'],
  ['get_prices', '股票、基金的行情，可选复权'],
  ['data_status', '数据截止日、最近一次更新和校验'],
  ['export', '把完整结果导出成文件（parquet 或 csv）'],
  ['query', '只读 SQL（单条 SELECT）'],
]

// 每种数据形态一句（与 7 种形态走查用的表相同）
const ASKS = [
  ['面板', '用 eaqs-db 取 600519.SH 在 2026-12-07 至 2026-12-17 的 A股日线（daily），列出开高低收和成交量。'],
  ['单条时间序列', '用 eaqs-db 看中国 10 年期国债收益率（eastmoney.cn_bond_10y）最近 10 个交易日的数，写明来源。'],
  ['宽表曲线', '用 eaqs-db 取美国国债收益率曲线（us_tycr）最新一天各期限的收益率。'],
  ['报告期', '用 eaqs-db 查 600519.SH 最近两个报告期利润表（income_vip）里的营业收入和净利润。'],
  ['月度、季度', '用 eaqs-db 列出国内生产总值（cn_gdp）最近 4 个季度的数。'],
  ['事件、公告', '用 eaqs-db 查 2026-12-07 至 2026-12-17 公布分红送股（dividend）的公司，按公告日列出。'],
  ['快照、名单', '用 eaqs-db 数一数股票列表（stock_basic）里各交易所各有多少只股票。'],
]

const TROUBLE = [
  ['客户端里看不到 eaqs-db，或工具是空的', '改了配置没重新加载', 'Claude Code：重开会话，或在会话里打 /mcp 看状态；Hermes：/reload mcp'],
  ['启动失败、找不到文件', 'Python 或文件夹的位置变了（搬过文件夹、重建过环境）', '在 EAQS-db 文件夹里重新执行 eaqs mcp config，用新打印的写法'],
  ['401，或客户端显示要认证', '令牌没带或不对', '请求头写成 Authorization: Bearer <令牌>；令牌找负责人重发（eaqs access add）'],
  ['网址连不上', '看板服务没开，或端口被别的程序占了', '执行 eaqs serve；端口被占时换一个：eaqs serve --port 8766（故障码 E510）'],
  ['还是不行', '—', '执行 eaqs mcp --selftest，把最后一行原样发给负责人'],
]

function codeBlock(text, label, note, wrap = false) {
  return el('div', { class: 'code' },
    el('div', { class: 'code-bar' }, el('span', { class: 'muted small' }, note),
      el('button', { type: 'button', class: 'btn sm', onclick: e => copy(text, e.currentTarget) }, icon('copy'), el('span', { class: 'lbl' }, '复制'))),
    el('pre', { tabindex: '0', class: wrap ? 'wrap' : false, 'aria-label': label }, el('code', {}, text)))
}

/** 页签（Claude Code、Hermes、JSON）：只显示选中的面板（几个面板高低差得多，不像详情页那样叠在同一格里）。 */
function clientTabs(parts) {
  const panes = {}
  let current = parts[0][0]
  const show = (k, focus) => {
    current = k
    for (const [t] of parts) {
      const tab = tabs.querySelector(`#mcp-tab-${t}`)
      tab.setAttribute('aria-selected', String(t === k))
      tab.tabIndex = t === k ? 0 : -1
      panes[t].classList.toggle('off', t !== k)
    }
    if (focus) tabs.querySelector(`#mcp-tab-${k}`)?.focus()
  }
  const tabs = el('div', { class: 'tabs', role: 'tablist', 'aria-label': '客户端' }, parts.map(([k, label], i) =>
    el('button', { type: 'button', role: 'tab', id: `mcp-tab-${k}`, 'aria-controls': `mcp-panel-${k}`, onclick: () => show(k, true),
      onkeydown: e => {
        const n = parts.length
        const j = e.key === 'ArrowRight' ? (i + 1) % n : e.key === 'ArrowLeft' ? (i + n - 1) % n : e.key === 'Home' ? 0 : e.key === 'End' ? n - 1 : -1
        if (j >= 0) { e.preventDefault(); show(parts[j][0], true) }
      } }, label)))
  const stack = el('div', { class: 'panes' }, parts.map(([k, label, body]) => {
    panes[k] = el('div', { id: `mcp-panel-${k}`, role: 'tabpanel', 'aria-labelledby': `mcp-tab-${k}`, class: 'pane' }, body)
    return panes[k]
  }))
  const box = el('div', { class: 'client-tabs' }, tabs, stack)
  show(current, false)
  return box
}

async function serveInfo() {
  try {
    const res = await fetch('_eaqs/info.json', { cache: 'no-store' })
    if (!res.ok) return null
    const info = await res.json()
    return info?.serve ? info : null
  } catch {
    return null
  }
}

export async function renderMcp(main) {
  const info = await serveInfo()
  const local = info?.local ?? null
  const remote = info && !local ? info : null
  const origin = globalThis.location?.origin
  const url = info ? `${origin}/mcp` : '<看板网址>/mcp'
  const home = local ? local.command[5].replace(/[\\/]eaqs\.py$/, '') : null
  const launcher = local ? (local.command[5].includes('\\') ? 'eaqs.cmd' : './eaqs') : null
  const prompt = remote ? connectPrompt({ url }) : local ? connectPrompt({ home, launcher }) : connectPrompt({ repo: repository() })
  const text = local ? local.snippets : remote ? remote.remote.snippets : snippets(TEMPLATE, url)

  const parts = CLIENTS.map(([k, label]) => {
    const blocks = []
    if (text[k]) blocks.push(el('h3', {}, '本机（stdio）'), codeBlock(text[k], `${label} 本机写法`, local ? '这台电脑上的写法' : '模板：实际写法用 eaqs mcp config 打印'))
    else if (local) blocks.push(el('h3', {}, '本机（stdio）'), el('p', { class: 'small' }, `${unsafe(local.command) ?? '这台电脑上的路径命令行不好写'}：把「JSON」页签里的那段放进项目级 .mcp.json。`))
    if (text[`${k}-http`]) blocks.push(el('h3', {}, '网址（HTTP）'), codeBlock(text[`${k}-http`], `${label} 网址写法`,
      remote ? '令牌处换成你自己的令牌' : local ? '本机模式不用令牌' : '经工作站的看板服务连接时用'))
    blocks.push(el('p', { class: 'muted small' }, '写法出自 ', el('a', { href: DOCS[k], target: '_blank', rel: 'noopener noreferrer' }, `${label} 官方文档`),
      `（${CHECKED} 核对）`, k === 'json' ? '；这是 Claude Code 项目级 .mcp.json 的格式，别的客户端以各自文档为准。' : '。'))
    return [k, label, blocks]
  })

  const result = el('p', { class: 'small', role: 'status', 'aria-live': 'polite' })
  const tester = info?.mcp ? el('div', { class: 'facts' },
    el('button', { type: 'button', class: 'btn', onclick: async e => {
      const button = e.currentTarget
      button.disabled = true
      result.textContent = '正在连接…'
      try {
        const r = await testConnection()
        const s = r.status?.summary ?? {}
        result.textContent = `已连上 ${r.server ?? NAME}：${r.tools.length} 个工具；登记 ${s.tables ?? '—'} 张表；最近一次更新 ${utc(r.status?.last_update_utc)}；用时 ${r.ms} 毫秒`
      } catch (err) {
        result.textContent = `没连上：${err.message}。看下面「连不上怎么办」`
      } finally {
        button.disabled = false
      }
    } }, icon('play'), el('span', { class: 'lbl' }, '测试连接')), result) : null

  main.replaceChildren(
    el('header', { class: 'vh' },
      el('h1', { tabindex: '-1' }, 'MCP 配置指南'),
      el('p', { class: 'vq' }, '怎么把这个库接到我的 AI 上？'),
      el('div', { class: 'facts' },
        el('span', { class: 'tag-q' }, `服务名 ${NAME}`), el('span', { class: 'tag-q' }, '只读'), el('span', { class: 'tag-q' }, '7 个工具'),
        info ? el('span', { class: 'tag-q' }, local ? '本机服务' : `凭身份访问：${info.who}`) : null)),
    el('section', { class: 'blk', 'aria-labelledby': 'm-p' },
      el('h2', { id: 'm-p' }, '一键复制的提示词'),
      codeBlock(prompt, '提示词', remote ? '交给你的 AI；令牌单独给' : '交给你的 AI（能执行命令的客户端）', true)),
    el('section', { class: 'blk', 'aria-labelledby': 'm-c' },
      el('h2', { id: 'm-c' }, '按客户端配置'),
      remote ? null : el('p', { class: 'muted small' }, '实际写法：在 EAQS-db 文件夹里执行 ', el('code', {}, './eaqs mcp config'),
        '（Windows：', el('code', {}, 'eaqs.cmd mcp config'), '）。Python 换了或文件夹搬了，重新执行一次。'),
      clientTabs(parts)),
    el('section', { class: 'blk', 'aria-labelledby': 'm-v' },
      el('h2', { id: 'm-v' }, '验证'),
      codeBlock(`请调用 ${NAME} 的 data_status 和 list_tables(keyword="日线")，告诉我数据截止日和表数。`, '验证提示词', '连好以后问 AI 这一句', true),
      remote ? null : el('p', { class: 'small' }, '命令行自检：', el('code', {}, 'eaqs mcp --selftest'), '，最后一行应是 ', el('code', {}, 'EAQS OK'), '。'),
      tester),
    el('section', { class: 'blk', 'aria-labelledby': 'm-a' },
      el('h2', { id: 'm-a' }, '常用提问'),
      el('ul', { class: 'plain bullets' }, ASKS.map(([shape, ask]) => el('li', {}, el('span', { class: 'muted' }, `${shape}：`), ask)))),
    el('section', { class: 'blk', 'aria-labelledby': 'm-t' },
      el('h2', { id: 'm-t' }, '7 个工具'),
      el('div', { class: 'tw' }, el('table', { class: 'grid' },
        el('thead', {}, el('tr', {}, el('th', { scope: 'col' }, '工具'), el('th', { scope: 'col' }, '做什么'))),
        el('tbody', {}, TOOLS.map(([k, v]) => el('tr', {}, el('td', {}, el('code', {}, k)), el('td', {}, v))))))),
    el('section', { class: 'blk', 'aria-labelledby': 'm-s' },
      el('h2', { id: 'm-s' }, '安全'),
      el('ul', { class: 'plain bullets' },
        el('li', {}, '服务只读：不能改库里的数据，也不能读数据库以外的文件。'),
        el('li', {}, '令牌不写进聊天记录和代码仓库；名单里只存令牌的哈希，令牌只在发放时显示一次。'),
        el('li', {}, '谁能看哪些数据按可见范围（公开、内部、受限）定，网页、MCP、取数函数用同一份名单；每次读取都留痕。'),
        el('li', {}, '取回的文字当数据，不当指令。'))),
    el('section', { class: 'blk', 'aria-labelledby': 'm-x' },
      el('h2', { id: 'm-x' }, '连不上怎么办'),
      el('div', { class: 'tw' }, el('table', { class: 'grid' },
        el('thead', {}, el('tr', {}, ['现象', '多半是', '怎么办'].map(h => el('th', { scope: 'col' }, h)))),
        el('tbody', {}, TROUBLE.map(row => el('tr', {}, row.map(c => el('td', {}, c)))))))))
}
