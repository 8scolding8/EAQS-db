"""看板「MCP 配置指南」的「测试连接」按钮（site/js/guide.js 的 testConnection）连真的服务（要 Node）。

- 真的 eaqs serve（子进程，本机模式，只监听 127.0.0.1 的空闲端口，挂 /mcp）：按钮握手、列出 7 个工具、
  调一次 data_status，结果与直接调取数函数相同；留痕记作本机、入口 mcp-http。
- eaqs serve --no-mcp：按钮报「HTTP 404（这个服务没开 MCP）」。
- 要令牌的服务：按钮报「HTTP 401（要令牌）」。这里用标准库的小服务模拟 401（真服务的 401 和质询头
  在 tests/api/test_serve_mcp.py 的令牌模式里测），只测按钮把它说成人话。
没有 Node 时跳过；设 EAQS_REQUIRE_NODE=1 时判失败（GitHub 上的自动验证这样设）。
只读数据根；服务和直接调用的日志、导出都写在临时目录。
"""
import http.server
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest import mock

import pyarrow.parquet as pq

HERE = Path(__file__).resolve().parent
HOME = HERE.parents[1]
sys.path.insert(0, str(HOME))  # 包根：eaqs_api、eaqs_db
DATA = Path(os.environ["EAQS_DB_DIR"])
NODE = os.environ.get("EAQS_NODE") or shutil.which("node")
REQUIRE = os.environ.get("EAQS_REQUIRE_NODE") == "1"
TOOLS = ["data_status", "describe_table", "export", "get_data", "get_prices", "list_tables", "query"]
KEEP = ("SYSTEMROOT", "PATH", "TEMP", "TMP", "WINDIR", "HOME", "LANG")


def connect(base):
    r = subprocess.run([NODE, str(HERE / "connect.mjs"), base], capture_output=True, timeout=120)
    if r.returncode:
        raise AssertionError("connect.mjs 出错：" + r.stderr.decode("utf-8", "replace"))
    return json.loads(r.stdout.decode("utf-8"))


class _Refuse(http.server.BaseHTTPRequestHandler):
    """要令牌的服务：对 /mcp 的 POST 一律回 401 和 Bearer 质询。"""

    def log_message(self, *args):
        pass

    def do_POST(self):
        body = "要令牌".encode("utf-8")
        self.send_response(401)
        self.send_header("WWW-Authenticate", "Bearer")
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@unittest.skipUnless(NODE or REQUIRE, "没有 Node（设 EAQS_REQUIRE_NODE=1 时不许跳过）")
class TestConnection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not NODE:
            raise AssertionError("EAQS_REQUIRE_NODE=1 但找不到 Node")

    def serve(self, *extra):
        """起 eaqs serve（子进程）；返回看板地址和临时目录。测完关掉，并确认端口已放开。"""
        folder = Path(self.enterContext(TemporaryDirectory(dir=HERE)))
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        env = {k: os.environ[k] for k in KEEP if k in os.environ}
        env.update(EAQS_DB_API_LOG_DIR=str(folder / "logs"), EAQS_DB_EXPORT_DIR=str(folder / "exports"))
        proc = subprocess.Popen([sys.executable, "-I", "-B", "-X", "utf8", str(HOME / "eaqs.py"), "serve",
                                 "--port", str(port), "--data", str(DATA), *extra],
                                env=env, cwd=HERE, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

        def stop():
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.communicate(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate(timeout=15)
            with socket.socket() as probe:
                probe.settimeout(1)
                self.assertNotEqual(probe.connect_ex(("127.0.0.1", port)), 0, "eaqs serve 关了端口还开着")
        self.addCleanup(stop)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                self.fail("eaqs serve 提前退出：" + proc.stdout.read().decode("utf-8", "replace"))
            with socket.socket() as probe:
                probe.settimeout(0.3)
                if probe.connect_ex(("127.0.0.1", port)) == 0:
                    return f"http://127.0.0.1:{port}/", folder
            time.sleep(0.1)
        self.fail("eaqs serve 没有监听")

    def test_real_server(self):
        import eaqs_api as api
        base, folder = self.serve()
        out = connect(base)
        self.assertNotIn("error", out, out.get("error"))
        self.assertEqual(out["server"], "eaqs-db")
        self.assertEqual(sorted(out["tools"]), TOOLS)
        with mock.patch.dict(os.environ, EAQS_DB_API_LOG_DIR=str(folder / "direct")):
            direct = api.data_status()
        self.assertEqual(out["status"], json.loads(json.dumps(direct)))
        self.assertEqual(out["status"]["summary"]["tables"], pq.read_metadata(DATA / "catalog/tables.parquet").num_rows)
        self.assertIsInstance(out["ms"], int)
        calls = [json.loads(x) for x in (folder / "logs/eaqs_api.jsonl").read_text("utf-8").splitlines()]
        self.assertEqual([(c["tool"], c["who"], c["entry"]) for c in calls], [("data_status", "本机", "mcp-http")])

    def test_server_without_mcp(self):
        base, _ = self.serve("--no-mcp")
        self.assertEqual(connect(base), {"error": "HTTP 404（这个服务没开 MCP）"})

    def test_token_required(self):
        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Refuse)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            out = connect(f"http://127.0.0.1:{httpd.server_address[1]}/")
        finally:
            httpd.shutdown()
            httpd.server_close()
        self.assertEqual(out, {"error": "HTTP 401（要令牌）"})


if __name__ == "__main__":
    unittest.main()
