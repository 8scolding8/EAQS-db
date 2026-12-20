// tests/site/test_guide.py 调用：用看板网页自己的 site/js/guide.js 生成 MCP 写法，与 eaqs_api/_guide.py 逐字比对。
// 用法：node guide.mjs <输入 JSON 文件>
//   输入 {"snippets": [{command, url, token?}], "args": ["…"]}：token 没给表示用默认占位符，null 表示不带令牌。
// 输出（标准输出）：{"constants": …, "snippets": [{"ok": {…}} 或 {"error": true}], "args": [同上]}
import { readFile } from 'node:fs/promises'
import { arg, snippets, NAME, TOKEN, CHECKED, DOCS, CLIENTS } from '../../site/js/guide.js'

const input = JSON.parse(await readFile(process.argv[2], 'utf8'))
const attempt = fn => {
  try {
    return { ok: fn() }
  } catch {
    return { error: true }
  }
}
const out = {
  constants: { NAME, TOKEN, CHECKED, DOCS, CLIENTS },
  snippets: input.snippets.map(c => attempt(() => ('token' in c ? snippets(c.command, c.url, c.token) : snippets(c.command, c.url)))),
  args: input.args.map(a => attempt(() => arg(a))),
}
process.stdout.write(JSON.stringify(out))
