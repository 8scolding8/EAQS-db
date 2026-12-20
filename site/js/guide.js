// MCP 配置写法、提示词和「测试连接」（计划第五节），不碰页面：看板「MCP 配置指南」用它；tests/site 在 Node 里
// 拿它和 eaqs_api/_guide.py 逐字比对，并用「测试连接」连真的 eaqs serve。
// 写法只用各客户端官方文档里有的（2026-12-20 核对，出处见 DOCS）。

export const NAME = 'eaqs-db'
export const TOKEN = '<你的令牌>'
export const CHECKED = '2026-12-20'
export const DOCS = {
  'claude-code': 'https://code.claude.com/docs/en/mcp',
  hermes: 'https://hermesagent.com/docs/user-guide/features/mcp',
  json: 'https://code.claude.com/docs/en/mcp',
}
export const CLIENTS = ['claude-code', 'hermes', 'json']
/** 公开网站上给的模板命令（实际写法由 eaqs mcp config 按那台电脑打印）。 */
export const TEMPLATE = ['<Python 路径>', '-I', '-B', '-X', 'utf8', '<EAQS-db 文件夹>/eaqs.py', 'mcp']
const PLAIN = new Set('-_./\\:=@+,')
const RISKY = new Set('"$`%!')

/** 命令行里的一个参数（与 _guide.arg 相同）：只有字母、数字（含中文）和 -_./\:=@+, 就原样写，否则加双引号。 */
export function arg(text) {
  if (text && [...text].every(c => /[\p{L}\p{N}]/u.test(c) || PLAIN.has(c))) return text
  const bad = [...new Set([...text].filter(c => RISKY.has(c)))].sort()
  if (bad.length) throw new Error(`路径里有 ${bad.join(' ')} 这类字符，命令行不好写，改用 JSON 写法`)
  return `"${text}"`
}

const dumpList = list => `[${list.map(x => JSON.stringify(x)).join(', ')}]`

/** 这几个参数里有命令行写不安全的（见 arg）就返回原因，都能写就返回 null（与 _guide.unsafe 相同）。 */
export function unsafe(parts) {
  for (const text of parts) {
    try {
      arg(text)
    } catch (e) {
      return e.message
    }
  }
  return null
}

/**
 * 三种客户端的写法（与 _guide.snippets 相同）：command 是 stdio 的命令，url 是网址版地址，token 为 null 时不带令牌。
 * 命令行写不安全时只是不给 Claude Code 的命令行写法；JSON、Hermes 的写法总能写，照给。
 */
export function snippets(command = null, url = null, token = TOKEN) {
  const out = {}
  if (command) {
    if (!unsafe(command)) out['claude-code'] = `claude mcp add --transport stdio ${NAME} -- ` + command.map(arg).join(' ')
    out.hermes = ['mcp_servers:', `  ${NAME}:`, `    command: ${JSON.stringify(command[0])}`, `    args: ${dumpList(command.slice(1))}`].join('\n')
    out.json = JSON.stringify({ mcpServers: { [NAME]: { type: 'stdio', command: command[0], args: command.slice(1) } } }, null, 2)
  }
  if (url) {
    const header = token ? `Bearer ${token}` : null
    if (!unsafe([url])) out['claude-code-http'] = `claude mcp add --transport http ${NAME} ${arg(url)}` + (header ? ` --header "Authorization: ${header}"` : '')
    const lines = ['mcp_servers:', `  ${NAME}:`, `    url: ${JSON.stringify(url)}`]
    if (header) lines.push('    headers:', `      Authorization: ${JSON.stringify(header)}`)
    out['hermes-http'] = lines.join('\n')
    const entry = { type: 'http', url }
    if (header) entry.headers = { Authorization: header }
    out['json-http'] = JSON.stringify({ mcpServers: { [NAME]: entry } }, null, 2)
  }
  return out
}

/** 仓库地址：在 GitHub Pages 上由网址推出（<用户>.github.io/<仓库>/ → github.com/<用户>/<仓库>），别处写占位。 */
export function repository(loc = globalThis.location) {
  const host = loc?.hostname ?? ''
  const repo = (loc?.pathname ?? '').split('/').filter(Boolean)[0]
  if (host.endsWith('.github.io') && repo) return `https://github.com/${host.split('.')[0]}/${repo}.git`
  return '<仓库地址>'
}

const RULES = `约定：这个服务只读；单次最多返回 20,000 行，更多用 export。
回答数据问题时先用 list_tables、describe_table 查表和字段再取数，并写明表名、数据来源和数据截止日。`
const CHECK = '重新加载 MCP 后，调用 data_status 和 list_tables(keyword="日线")，把数据截止日和表数告诉我。'

/**
 * 「测试连接」：在看板服务的同一地址上按 MCP 的约定握手、列工具、调一次 data_status。
 * base 是看板的地址（页面里不用给，取当前网址；Node 里测试时给本机服务的地址）。
 */
export async function testConnection(base = globalThis.location?.href) {
  const url = new URL('mcp', base)
  const rpc = async (id, method, params) => {
    const res = await fetch(url, {
      method: 'POST', cache: 'no-store',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json, text/event-stream' },
      body: JSON.stringify({ jsonrpc: '2.0', id, method, params }),
    })
    if (!res.ok) throw new Error(`HTTP ${res.status}${res.status === 401 ? '（要令牌）' : res.status === 404 ? '（这个服务没开 MCP）' : ''}`)
    const body = await res.json()
    if (body.error) throw new Error(body.error.message)
    return body.result
  }
  const started = performance.now()
  const init = await rpc(1, 'initialize', { protocolVersion: '2025-06-18', capabilities: {}, clientInfo: { name: 'eaqs-guide', version: '1' } })
  const tools = ((await rpc(2, 'tools/list', {})).tools ?? []).map(t => t.name)
  const reply = await rpc(3, 'tools/call', { name: 'data_status', arguments: {} })
  if (reply.isError) throw new Error(reply.content?.[0]?.text ?? 'data_status 出错')
  const status = reply.structuredContent ?? JSON.parse(reply.content?.[0]?.text ?? '{}')
  return { server: init?.serverInfo?.name, tools, status, ms: Math.round(performance.now() - started) }
}

/** 一键复制的提示词：从仓库克隆（公开网站）、本机已有（本机服务）、网址加令牌（工作站）三种。 */
export function connectPrompt({ repo = '<仓库地址>', home = null, launcher = null, url = null } = {}) {
  const head = '请帮我把 EAQS-db 行情数据库接到你自己身上（MCP），并验证能取数。\n'
  const rules = RULES.replace('\n', '\n   ')
  if (url) {
    return head + `EAQS-db 是一个只读的行情数据库，MCP 服务的地址是 ${url}，服务名 ${NAME}。
请求头要带 Authorization: Bearer <令牌>，令牌我单独给你；不要把它写进聊天记录、代码仓库或别的文件。
1. 判断你自己是哪种客户端，用它官方的方式登记一个网址（HTTP）MCP 服务：名字 ${NAME}，地址和请求头如上。
2. ${CHECK}
3. ${rules}
`
  }
  if (home) {
    return head + `EAQS-db 已经在这台电脑上：${home}（就是开着看板的那份），自带只读 MCP 服务，服务名 ${NAME}。
1. 在这个文件夹里执行 ${launcher} mcp config，它按这台电脑打印 Claude Code、Hermes 和 JSON 三种写法。
   判断你自己是哪种客户端，照对应的写法登记；不是这三种的，按你自己客户端的官方方式登记一个本地 MCP 服务，
   命令和参数照 JSON 写法里的 command、args。
2. 执行 ${launcher} mcp --selftest，最后一行应是 EAQS OK。
3. ${CHECK}
4. ${rules}
`
  }
  return head + `EAQS-db 是一个只读的本地行情数据库，自带 MCP 服务，服务名 ${NAME}。
1. 本机还没有它的话：克隆 ${repo}，进入目录，执行 ./eaqs setup（Windows 用 eaqs.cmd setup），
   再执行 ./eaqs doctor，最后一行应是 EAQS OK。
2. 在这个目录里执行 ./eaqs mcp config（Windows 用 eaqs.cmd mcp config），它按这台电脑打印 Claude Code、Hermes
   和 JSON 三种写法。判断你自己是哪种客户端，照对应的写法登记；不是这三种的，按你自己客户端的官方方式
   登记一个本地 MCP 服务，命令和参数照 JSON 写法里的 command、args。
3. 执行 ./eaqs mcp --selftest（Windows 用 eaqs.cmd mcp --selftest），最后一行应是 EAQS OK。
4. ${CHECK}
5. ${rules}
`
}
