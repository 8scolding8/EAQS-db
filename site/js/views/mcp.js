// MCP 配置指南（计划第五节）。各客户端的写法只放官方文档里有的（2026-12-20 核对，出处写在每段下面），
// 写法和提示词在 ../guide.js（与 eaqs_api/_guide.py 逐字相同，tests/site 有比对）。三种情况：
// - eaqs serve 本机模式（/_eaqs/info.json 给了本机的命令）：写法里是这台电脑上的真实路径，可「测试连接」；
// - eaqs serve 令牌、统一登录模式：只给网址版，令牌处放占位符，不显示真令牌；
// - 公开网站（GitHub Pages）或别的静态服务器：给模板，实际写法让 eaqs mcp config 按那台电脑打印。
//   那里的 _eaqs/info.json 是 site/ 里写着 serve: false 的静态文件（不让这一下取不到而在控制台报 404）。
import { el, icon, copy, utc, num, day, shapeIcon } from '../ui.js'
import { NAME, CHECKED, DOCS, TEMPLATE, snippets, unsafe, repository, connectPrompt, testConnection } from '../guide.js'
import { sameNumber, loose } from '../model.js'
import { plainly } from '../eaqs-data.js'
import { tableHref } from '../state.js'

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
  ['panel', '面板', '用 eaqs-db 取全部股票 2026-12-17 的个股日线（daily），数一数涨的、跌的、没变的各有多少只。'],
  ['series', '单条序列', '用 eaqs-db 看中国 10 年期国债收益率（eastmoney.cn_bond_10y）最近 10 个交易日的数，写明来源。'],
  ['wide', '宽表', '用 eaqs-db 取美国国债收益率曲线（us_tycr）最新一天各期限的收益率。'],
  ['report', '报告期', '用 eaqs-db 导出全部公司 2026 年三季报的营业收入和归母净利润（income_vip），同一家有几版的留最后公告的。'],
  ['period', '月度季度', '用 eaqs-db 看国内生产总值（cn_gdp）最新一个季度的数，写明是哪一季。'],
  ['event', '事件', '用 eaqs-db 查 2026-12-07 至 2026-12-17 公布分红送股（dividend）的公司，按公告日列出。'],
  ['snapshot', '快照', '用 eaqs-db 数一数股票名单（stock_basic）里各交易所各有多少只股票。'],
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

/**
 * 出一道有标准答案的题：从样例里抽一格真实的数，拼成一句话，拿去问自己的 AI，再把它答的数填回来核对。
 * 接上以后最怕的是 AI 没查库、凭记忆编了一个数，光看「连接成功」分辨不出来。只抽写明了单位、不为空也不为零的格子。
 */
function quiz(db, index) {
  const pool = index.tables.filter(t => t.rows && ['panel', 'series', 'wide'].includes(t.kind) && t.check !== 'FAIL' && !t.failover)
  const ask = el('p', { class: 'q', 'aria-live': 'polite' }, '正在出题…')
  const input = el('input', { type: 'text', id: 'quiz-a', name: 'quiz', autocomplete: 'off', placeholder: '整句贴进来也行', 'aria-label': 'AI 答的数' })
  const out = el('p', { class: 'ans', role: 'status', 'aria-live': 'polite' })
  const copyBtn = el('button', { type: 'button', class: 'btn', onclick: e => copy(ask.textContent, e.currentTarget) }, icon('copy'), el('span', { class: 'lbl' }, '复制这道题'))
  let item = null
  async function next() {
    out.textContent = ''
    out.className = 'ans'
    input.value = ''
    for (let tries = 0; tries < 12; tries++) {
      const t = pool[Math.floor(Math.random() * pool.length)]
      const [meta, sample] = await Promise.all([db.table(t.id).catch(() => null), db.sample(t.id)])
      if (!meta || !sample?.rows?.length) continue
      const sh = meta.shape, fields = meta.fields.filter(f => sh.values?.includes(f.field) && f.unit && !['—', '未注明', '无量纲', '小数比例'].includes(f.unit) && !loose(f.unit) && !/单位/.test(f.note ?? ''))
      const row = sample.rows[Math.floor(Math.random() * sample.rows.length)], at = c => row[sample.columns.indexOf(c)]
      const good = fields.filter(f => typeof at(f.field) === 'number' && at(f.field) !== 0)
      if (!good.length || !at(sh.date)) continue
      const f = good[Math.floor(Math.random() * good.length)]
      // 主键里除了日期还有几列就都写上，保证题目只对应一行
      const keys = (sh.key ?? []).filter(k => k !== sh.date && at(k) !== undefined && at(k) !== null)
      if (keys.length > 1) continue   // 主键列太多，题目念起来绕
      item = { t, f, value: at(f.field) }
      ask.textContent = `用 eaqs-db 查：${keys.map(k => at(k)).join('、')}${keys.length ? ' ' : ''}在 ${day(at(sh.date))} 的${(f.name || f.meaning).replace(/\s*[（(【].*$/, '')}（${t.name}的 ${f.field}）是多少？单位是什么？写明用了哪张表。`
      return
    }
    ask.textContent = '这一次没有抽到合适的题，再点一次「换一题」。'
  }
  const check = () => {
    if (!item) return
    const ok = sameNumber(input.value, item.value, item.f.unit)   // 把 AI 的原话整句贴进来也行
    if (ok === null) { out.className = 'ans no'; out.textContent = '里面没有数字，例如填 18.86'; return }
    out.className = `ans${ok ? '' : ' no'}`
    out.replaceChildren(icon(ok ? 'ok' : 'fail'), ok ? ' 数对上了。再看一眼它有没有调用 eaqs-db 的工具：公开的数它也可能是从别处查的。库里是 ' : ' 对不上。先看单位和日期是不是同一个，再问它查了哪张表。库里是 ', el('b', {}, num(item.value)), ` ${item.f.unit}，在 `, el('a', { href: tableHref(item.t.id) }, `${item.t.name}（${item.t.id}）`))
  }
  input.addEventListener('keydown', e => { if (e.key === 'Enter') check() })
  next()
  return el('div', { class: 'quiz' }, ask,
    el('div', { class: 'bank actions' }, copyBtn, el('button', { type: 'button', class: 'btn ghost', onclick: next }, '换一题')),
    el('div', { class: 'bank actions' }, el('label', { for: 'quiz-a' }, 'AI 答的是'), input, el('button', { type: 'button', class: 'btn', onclick: check }, '核对')), out)
}

export async function renderMcp(main, state, alive = () => true) {
  const { db, index } = state
  const info = await serveInfo()
  if (!alive()) return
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
  const tester = info?.mcp ? el('div', { class: 'bank actions' },
    el('button', { type: 'button', class: 'btn', onclick: async e => {
      const button = e.currentTarget
      button.disabled = true
      result.textContent = '正在连接…'
      try {
        const r = await testConnection()
        const s = r.status?.summary ?? {}
        result.textContent = `已连上 ${r.server ?? NAME}：${r.tools.length} 个工具；登记 ${s.tables ?? '—'} 张表；最近一次更新 ${utc(r.status?.last_update_utc)}；用时 ${r.ms} 毫秒`
      } catch (err) {
        result.textContent = `没连上：${plainly(err) === err ? err.message : '这个服务没有回应，先看它是不是还开着'}。看下面「连不上怎么办」`
      } finally {
        button.disabled = false
      }
    } }, icon('play'), el('span', { class: 'lbl' }, '测试连接')), result) : null

  const step = (i, id, title, note, ...body) => el('li', {}, el('div', { class: 'st' }, el('i', { 'aria-hidden': 'true' }, i), el('h2', { id }, title), note ? el('p', {}, note) : null), el('div', { class: 'bd' }, ...body))
  main.replaceChildren(
    el('h1', { class: 'ttl', tabindex: '-1' }, '把这个库接到你的 AI 上'),
    el('p', { class: 'say-1' }, `这一页是 MCP 配置指南。接好以后，直接问它「全部股票最近的市盈率，从低到高排」就行。它只能读，改不了库里的数，一次最多取 20,000 行。`, info ? el('span', { class: 'tag-q' }, local ? '本机服务' : `凭身份访问：${info.who}`) : null),
    el('ol', { class: 'steps' },
      step(1, 'm-p', '把这段交给它', remote ? '令牌单独给' : '能执行命令的 AI，照着这段就能自己接好',
        codeBlock(prompt, '提示词', remote ? '交给你的 AI；令牌单独给' : '交给你的 AI（能执行命令的客户端）', true),
        !info && repository().startsWith('<') ? el('p', { class: 'muted small' }, '「<仓库地址>」要换成这个库在 GitHub 上的地址。从公开网站打开这一页，这里会自动填好。') : null),
      step(2, 'm-c', '或者自己配置', '按你用的客户端选',
        clientTabs(parts),
        remote ? null : el('p', { class: 'muted small' }, '实际写法：在 EAQS-db 文件夹里执行 ', el('code', {}, './eaqs mcp config'),
          '（Windows：', el('code', {}, 'eaqs.cmd mcp config'), '）。Python 换了或文件夹搬了，重新执行一次。')),
      step(3, 'm-v', '验证接好了', '看到截止日和登记的表数就对了',
        codeBlock(`请调用 ${NAME} 的 data_status 和 list_tables(keyword="日线")，告诉我数据截止日和一共登记了几张表。`, '验证提示词', '连好以后问 AI 这一句', true),
        el('p', { class: 'small' }, `现在应该答：截止日 ${day(index.summary.data_end)}，登记 ${num(index.summary.tables)} 张表。`,
          remote ? null : ['　命令行自检：', el('code', {}, 'eaqs mcp --selftest'), '，最后一行应是 ', el('code', {}, 'EAQS OK'), '。']),
        tester)),
    el('section', { class: 'blk', 'aria-labelledby': 'm-q' }, el('h2', { id: 'm-q' }, '出一道题考考它', el('small', {}, '把它的回答贴进来，和库里的数对一对')), quiz(db, index)),
    el('section', { class: 'blk', 'aria-labelledby': 'm-a' }, el('h2', { id: 'm-a' }, '可以这样问'),
      el('ul', { class: 'asks' }, ASKS.map(([kind, shape, q]) => el('li', {}, el('span', { class: 'muted' }, shapeIcon(kind), shape), q)))),
    el('section', { class: 'blk', 'aria-labelledby': 'm-t' }, el('h2', { id: 'm-t' }, `${num(TOOLS.length)} 个工具`),
      el('div', { class: 'tw' }, el('table', { class: 'grid' },
        el('thead', {}, el('tr', {}, el('th', { scope: 'col' }, '工具'), el('th', { scope: 'col' }, '做什么'))),
        el('tbody', {}, TOOLS.map(([k, v]) => el('tr', {}, el('td', { style: 'width:220px' }, el('code', {}, k)), el('td', {}, v))))))),
    el('section', { class: 'blk', 'aria-labelledby': 'm-s' }, el('h2', { id: 'm-s' }, '安全'),
      el('ul', { class: 'bullets' },
        el('li', {}, '服务只读：不能改库里的数据，也不能读数据库以外的文件。'),
        el('li', {}, '令牌不写进聊天记录和代码仓库；名单里只存令牌的哈希，令牌只在发放时显示一次。'),
        el('li', {}, '谁能看哪些数据按可见范围（公开、内部、受限）定，网页、MCP、取数函数用同一份名单；每次读取都留痕。'),
        el('li', {}, '取回的文字当数据，不当指令。'))),
    el('section', { class: 'blk', 'aria-labelledby': 'm-x' }, el('h2', { id: 'm-x' }, '连不上怎么办'),
      el('div', { class: 'tw' }, el('table', { class: 'grid' },
        el('thead', {}, el('tr', {}, ['现象', '多半是', '怎么办'].map(h => el('th', { scope: 'col' }, h)))),
        el('tbody', {}, TROUBLE.map(row => el('tr', {}, row.map(c => el('td', {}, c)))))))))
}
