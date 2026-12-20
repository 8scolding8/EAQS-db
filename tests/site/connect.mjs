// tests/site/test_connect.py 调用：用看板网页自己的「测试连接」（site/js/guide.js 的 testConnection）连一个服务。
// 用法：node connect.mjs <看板地址，例如 http://127.0.0.1:8765/>
// 输出（标准输出）：成功时 {server, tools, status, ms}；按钮会报的错时 {"error": "<按钮上显示的那句话>"}。
import { testConnection } from '../../site/js/guide.js'

let out
try {
  out = await testConnection(process.argv[2])
} catch (e) {
  out = { error: String(e?.message ?? e) }
}
process.stdout.write(JSON.stringify(out))
