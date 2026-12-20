"""S6 验收：照「MCP 配置指南」给的写法，用官方 MCP 客户端实连，7 个工具都能调（第二版计划第五节、第十二节）。

1. 本机模式（[access] mode = none，默认）：起真正的 eaqs serve（子进程，只监听 127.0.0.1 的空闲端口），
   从它的 /_eaqs/info.json 取看板给的网址版写法（JSON 写法里的 url，不带令牌），官方客户端照它连，
   7 个工具各调一次，结果与直接调取数函数相同；留痕记作本机、入口 mcp-http。
2. 令牌模式：同一个看板服务的应用（eaqs_api/web.py 的 app，挂 /mcp）起在本进程的空闲端口上，
   名单里两个人：只看公开的、只看内部的。没带令牌、令牌不对 → 401（带 WWW-Authenticate）；
   照看板给的写法换上自己的令牌 → 7 个工具都能调，结果与同一身份直接调取数函数相同；
   只看内部的人读不到公开的 daily；留痕记着是谁、从哪个入口；认证失败只记次数。
3. eaqs mcp --selftest：照 eaqs mcp config 打印的命令起 stdio 服务，最后一行 EAQS OK，导出的文件自检完删掉。

只读数据根；导出、日志写在本目录下的临时子目录。
"""
import asyncio
import base64
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest

HERE = Path(__file__).resolve().parent
HOME = HERE.parents[1]
sys.path.insert(0, str(HOME))  # 包根：eaqs_api、eaqs_db
import eaqs_api as api  # noqa: E402
from eaqs_api import _access as access, _guide as guide  # noqa: E402
from eaqs_api._access import Gate, Viewer, viewer  # noqa: E402
from mcp import Client  # noqa: E402
from mcp.client.streamable_http import streamable_http_client  # noqa: E402
import httpx2  # noqa: E402
import pyarrow.parquet as pq  # noqa: E402

DATA = Path(os.environ["EAQS_DB_DIR"])
ENTRY = ["-I", "-B", "-X", "utf8", str(HOME / "eaqs.py")]
SAMPLE = dict(codes=["000001.SZ", "000002.SZ"], start="20261210", end="20261211")
CASES = {
    "list_tables": dict(keyword="日线", with_data=True),
    "describe_table": dict(table="daily"),
    "get_data": dict(table="daily", fields=["ts_code", "trade_date", "close"], **SAMPLE),
    "get_prices": dict(adjust="qfq", asof="20261211", **SAMPLE),
    "data_status": {},
    "export": dict(table="daily", fmt="parquet", **SAMPLE),
    "query": dict(sql="SELECT trade_date, count(*) AS n FROM tushare.daily GROUP BY 1 ORDER BY 1"),
}
KEEP = ("SYSTEMROOT", "PATH", "TEMP", "TMP", "WINDIR", "HOME", "LANG")


def visible(scopes):
    rows = pq.read_table(DATA / "catalog/tables.parquet").to_pylist()
    return sorted(r["api"] for r in rows if (r.get("visibility") or "internal") in scopes)


def env_for(folder):
    """子进程的环境：只带系统必需的几项，日志和导出写到临时目录；不带数据根（由参数或配置给）。"""
    env = {k: os.environ[k] for k in KEEP if k in os.environ}
    env.update(EAQS_DB_API_LOG_DIR=str(folder / "logs"), EAQS_DB_EXPORT_DIR=str(folder / "exports"))
    return env


def call_as(who, name, params):
    token = viewer.set(who)
    try:
        return getattr(api, name)(**params)
    finally:
        viewer.reset(token)


def lines(path):
    return [json.loads(x) for x in path.read_text("utf-8").splitlines()] if path.is_file() else []


def basic(token):
    return "Basic " + base64.b64encode(("随便:" + token).encode("utf-8")).decode("ascii")


class Calls(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        asyncio.get_running_loop().slow_callback_duration = 10.0  # Windows 上起进程、关端口较慢

    def same_as_direct(self, name, remote, direct, remote_exports):
        """MCP 给的结果与直接调取数函数相同；导出比行数、大小和文件内容（文件名每次随机）。"""
        if name == "export":
            blobs = []
            for value, folder in ((remote, remote_exports), (direct, Path(os.environ["EAQS_DB_EXPORT_DIR"]))):
                path = folder / value["filename"]
                blobs.append(path.read_bytes())
                for item in (path, path.with_suffix(path.suffix + ".receipt")):
                    item.unlink()
            self.assertEqual(blobs[0], blobs[1])
            remote = {k: v for k, v in remote.items() if k != "filename"}
            direct = {k: v for k, v in direct.items() if k != "filename"}
        self.assertEqual(remote, direct, name)

    async def test_local_serve_as_the_guide_says(self):
        """本机模式：照 /_eaqs/info.json 给的网址版写法连 eaqs serve 的 /mcp。"""
        from eaqs_db.site import VERSION
        index = json.loads((DATA / "_site/index.json").read_bytes())
        status = json.loads((DATA / "_status/status.json").read_bytes())
        self.assertTrue(index.get("version") == VERSION and
                        (index.get("generated_from") or {}).get("status_utc") == status.get("generated_utc"),
                        "站点数据不是最新的：先执行 eaqs site build（这个测试不改数据根）")
        folder = Path(self.enterContext(TemporaryDirectory(dir=HERE)))
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        proc = subprocess.Popen([sys.executable, *ENTRY, "serve", "--port", str(port), "--data", str(DATA)],
                                env=env_for(folder), cwd=HERE, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        base = f"http://127.0.0.1:{port}/"
        try:
            for _ in range(600):
                if proc.poll() is not None:
                    self.fail("eaqs serve 提前退出：" + proc.stdout.read().decode("utf-8", "replace"))
                with socket.socket() as probe:
                    probe.settimeout(0.3)
                    if probe.connect_ex(("127.0.0.1", port)) == 0:
                        break
                await asyncio.sleep(0.1)
            else:
                self.fail("eaqs serve 没有监听")
            async with httpx2.AsyncClient(trust_env=False) as web:
                info = (await web.get(base + "_eaqs/info.json")).json()
                self.assertEqual((info["mode"], info["who"], info["full"]), ("none", "本机", True))
                self.assertNotIn("remote", info)
                self.assertEqual(info["local"]["command"], guide.stdio_command())
                self.assertEqual(info["local"]["snippets"], guide.snippets(guide.stdio_command(), base + "mcp", token=None))
                conf = json.loads(info["local"]["snippets"]["json-http"])["mcpServers"][guide.NAME]
                self.assertEqual(conf, {"type": "http", "url": base + "mcp"})
                self.assertEqual((await web.get(base + "data/_site/index.json")).status_code, 200)
                async with Client(streamable_http_client(conf["url"], http_client=web)) as client:
                    names = sorted(t.name for t in (await client.list_tools()).tools)
                    self.assertEqual(names, sorted(CASES))
                    for name, params in CASES.items():
                        result = await client.call_tool(name, params)
                        self.assertFalse(result.is_error, name)
                        self.same_as_direct(name, result.structured_content, getattr(api, name)(**params),
                                            folder / "exports")
        finally:
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.communicate(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate(timeout=15)
        with socket.socket() as probe:
            probe.settimeout(1)
            self.assertNotEqual(probe.connect_ex(("127.0.0.1", port)), 0)
        calls = lines(folder / "logs/eaqs_api.jsonl")
        self.assertEqual([(c["tool"], c["who"], c["entry"]) for c in calls], [(n, "本机", "mcp-http") for n in CASES])
        reads = lines(folder / "logs/eaqs_web.jsonl")
        self.assertEqual([(r["who"], r["entry"], r["kind"], r["status"]) for r in reads], [("本机", "web", "site-index", 200)])

    async def test_token_mode(self):
        """令牌模式：没令牌 401；照看板给的写法换上自己的令牌能调 7 个工具；看不到的表读不到；留痕记人。"""
        from eaqs_api import _mcp
        from eaqs_api.web import app, info_maker
        import uvicorn
        folder = Path(self.enterContext(TemporaryDirectory(dir=HERE)))
        tokens = {"测试员": access.new_token(), "内部员": access.new_token()}
        users = {"测试员": dict(token_sha256=access.token_hash(tokens["测试员"]), scopes=frozenset({"public"})),
                 "内部员": dict(token_sha256=access.token_hash(tokens["内部员"]), scopes=frozenset({"internal"}))}
        gate = Gate(dict(mode="token"), users)
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        hosts = [f"127.0.0.1:{port}"]
        _mcp.prepare()
        mcp = _mcp.http_app(hosts, [f"http://{h}" for h in hosts])
        server = uvicorn.Server(uvicorn.Config(
            app(HOME / "site", DATA, gate=gate, mcp=mcp, logs=folder, info=info_maker(gate)),
            log_level="warning", access_log=False, lifespan="on", proxy_headers=False, ws="none"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        deadline = time.monotonic() + 60
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        self.assertTrue(server.started, "看板服务没有起来")
        base = f"http://127.0.0.1:{port}/"
        log = Path(os.environ["EAQS_DB_API_LOG_DIR"]) / "eaqs_api.jsonl"
        seen = len(lines(log))
        try:
            async with httpx2.AsyncClient(trust_env=False) as web:
                for headers in ({}, {"Authorization": "Bearer " + "x" * 43}):
                    r = await web.post(base + "mcp", json={}, headers=headers)
                    self.assertEqual((r.status_code, r.headers.get("www-authenticate")), (401, "Bearer"))
                r = await web.get(base)
                self.assertEqual(r.status_code, 401)
                self.assertTrue(r.headers["www-authenticate"].startswith('Basic realm="EAQS-db"'))
                reader = {"Authorization": basic(tokens["测试员"])}  # 浏览器的登录框：密码填令牌
                self.assertEqual((await web.get(base, headers=reader)).status_code, 200)
                info = (await web.get(base + "_eaqs/info.json", headers=reader)).json()
                self.assertEqual((info["mode"], info["who"], info["full"]), ("token", "测试员", False))
                self.assertNotIn("local", info)
                self.assertNotIn(tokens["测试员"], json.dumps(info, ensure_ascii=False))
                conf = json.loads(info["remote"]["snippets"]["json-http"])["mcpServers"][guide.NAME]
                self.assertEqual(conf, {"type": "http", "url": base + "mcp",
                                        "headers": {"Authorization": f"Bearer {guide.TOKEN}"}})
                self.assertEqual((await web.get(base + "data/catalog/tables.parquet", headers=reader)).status_code, 404)

            who = Viewer("测试员", frozenset({"public"}), "python")  # 直接调用记作 python 入口，与经 MCP 的分开
            headers = {k: v.replace(guide.TOKEN, tokens["测试员"]) for k, v in conf["headers"].items()}
            async with httpx2.AsyncClient(trust_env=False, headers=headers) as web:
                async with Client(streamable_http_client(conf["url"], http_client=web)) as client:
                    names = sorted(t.name for t in (await client.list_tools()).tools)
                    self.assertEqual(names, sorted(CASES))
                    for name, params in CASES.items():
                        result = await client.call_tool(name, params)
                        self.assertFalse(result.is_error, name)
                        self.same_as_direct(name, result.structured_content, call_as(who, name, params),
                                            Path(os.environ["EAQS_DB_EXPORT_DIR"]))

            async with httpx2.AsyncClient(trust_env=False, headers={"Authorization": "Bearer " + tokens["内部员"]}) as web:
                async with Client(streamable_http_client(base + "mcp", http_client=web)) as client:
                    listed = await client.call_tool("list_tables", {})
                    self.assertFalse(listed.is_error)
                    self.assertEqual(sorted(r["api"] for r in listed.structured_content["rows"]), visible({"internal"}))
                    denied = await client.call_tool("describe_table", {"table": "daily"})
                    self.assertTrue(denied.is_error)
                    self.assertIn("未登记", str(denied.content))
        finally:
            server.should_exit = True
            thread.join(30)
            sock.close()
        calls = [c for c in lines(log)[seen:] if c["entry"] == "mcp-http"]
        self.assertEqual([(c["tool"], c["who"], c["entry"]) for c in calls],
                         [(n, "测试员", "mcp-http") for n in CASES] +
                         [("list_tables", "内部员", "mcp-http"), ("describe_table", "内部员", "mcp-http")])
        self.assertTrue(calls[-1]["rejected"])
        refused = lines(folder / "eaqs_rejections.jsonl")
        self.assertTrue(all(set(r) == {"utc", "reason", "count"} and r["count"] == 1 for r in refused))
        self.assertEqual([r["reason"] for r in refused], ["auth_missing", "auth_failed", "auth_missing"])
        reads = lines(folder / "eaqs_web.jsonl")
        self.assertEqual([(r["who"], r["entry"], r["kind"], r["status"]) for r in reads], [("测试员", "web", "whole", 404)])
        for path in (log, folder / "eaqs_rejections.jsonl", folder / "eaqs_web.jsonl"):
            text = path.read_text("utf-8")
            for token in tokens.values():
                self.assertNotIn(token, text)
                self.assertNotIn(hashlib.sha256(token.encode()).hexdigest(), text)


class SelfTest(unittest.TestCase):
    def test_selftest(self):
        """eaqs mcp --selftest：照 eaqs mcp config 的命令起 stdio 服务，7 个工具都能调，导出的文件自检完删掉。"""
        folder = Path(self.enterContext(TemporaryDirectory(dir=HERE)))
        r = subprocess.run([sys.executable, *ENTRY, "mcp", "--selftest"], env=env_for(folder), cwd=HERE,
                           capture_output=True, encoding="utf-8", errors="replace", timeout=600)
        last = (r.stdout.strip().splitlines() or [""])[-1]
        self.assertEqual(last, "EAQS OK mcp 自检通过：照 eaqs mcp config 的写法启动，7 个工具都能调", r.stdout + r.stderr)
        self.assertEqual(r.returncode, 0)
        exports = folder / "exports"
        self.assertEqual(sorted(p.name for p in exports.iterdir()) if exports.is_dir() else [], [])
        calls = lines(folder / "logs/eaqs_api.jsonl")
        self.assertEqual(sorted(c["tool"] for c in calls), sorted(CASES))
        self.assertEqual({(c["who"], c["entry"], c["rejected"]) for c in calls}, {("本机", "mcp-stdio", False)})


if __name__ == "__main__":
    unittest.main(verbosity=2)
