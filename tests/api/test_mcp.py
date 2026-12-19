"""Black-box checks with the official MCP SDK, no host configuration required."""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
from uuid import uuid4

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent.parent))  # 包根：eaqs_api、eaqs_db
import eaqs_api as api
from mcp import Client, StdioServerParameters
from mcp.client.streamable_http import streamable_http_client
import httpx2
import pyarrow.parquet as pq

ARGS = ["-I", "-B", "-X", "utf8", str(HERE.parent.parent / "eaqs.py"), "mcp"]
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
RECORDS = []
FORWARDED = {}
HTTP = {}
DIR = HERE / ("mcp-test-" + uuid4().hex[:12])


def env_for(folder):
    return dict(EAQS_DB_DIR=os.environ["EAQS_DB_DIR"],
                EAQS_DB_API_LOG_DIR=str(folder / "logs"),
                EAQS_DB_EXPORT_DIR=str(folder / "exports"))


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, allow_nan=False,
                                     sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class TransportTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        # Windows' socket close and process startup take longer than asyncio's
        # debug warning threshold. Keep normal assertions and request timeouts.
        asyncio.get_running_loop().slow_callback_duration = 10.0

    async def test_same_invocation_forwarding(self):
        """Observe original returns without replacing any API, UUID or SDK call."""
        from eaqs_api._mcp import server
        functions = {getattr(api, name).__wrapped__.__code__: name for name in CASES}
        observed = {}

        def capture(frame, event, value):
            if event == "return" and frame.f_code in functions and isinstance(value, dict):
                observed[functions[frame.f_code]] = digest(value)

        previous = threading.getprofile()
        threading.setprofile(capture)
        try:
            async with Client(server, read_timeout_seconds=90) as client:
                for name, params in CASES.items():
                    result = await client.call_tool(name, params)
                    self.assertFalse(result.is_error, name)
                    self.assertEqual(observed[name], digest(result.structured_content), name)
                    FORWARDED[name] = observed[name]
        finally:
            threading.setprofile(previous)

    async def test_stdio_tools(self):
        self.assertTrue((HERE.parent.parent / "eaqs.py").is_file(), "stdio entry point missing")
        env = env_for(DIR / "stdio")
        env["EAQS_DB_EXPORT_DIR"] = self.enterContext(TemporaryDirectory(dir=HERE))
        server = StdioServerParameters(command=sys.executable, args=ARGS, env=env, cwd=HERE)
        async with Client(server, read_timeout_seconds=90) as client:
            tools = (await client.list_tools()).tools
            self.assertCountEqual([t.name for t in tools], CASES)
            for tool in tools:
                self.assertRegex(tool.description, r"[\u4e00-\u9fff]")
                self.assertIn("上限", tool.description)
                if tool.name == "get_prices":
                    self.assertIn("锚定", tool.description)
                    self.assertIn("现算", tool.description)
            for name, params in CASES.items():
                result = await client.call_tool(name, params)
                self.assertFalse(result.is_error, name)
                remote = result.structured_content
                self.assertIsInstance(remote, dict)
                direct = getattr(api, name)(**params)
                same = remote == direct
                note = "完整字典一致"
                raw_direct, raw_remote = digest(direct), digest(remote)
                if name == "export":
                    # Each call owns a fresh filename. Match all metadata plus actual bytes.
                    blobs = []
                    for value, key in [(direct, os.environ), (remote, env)]:
                        self.assertRegex(value["filename"], r"^eaqs_export_[0-9a-f]{32}\.parquet$")
                        path = Path(key["EAQS_DB_EXPORT_DIR"]) / value["filename"]
                        blobs.append(path.read_bytes())
                        self.assertEqual(len(blobs[-1]), value["bytes"])
                        proof = json.loads(path.with_suffix(".parquet.receipt").read_bytes())
                        self.assertEqual(value, {"filename": proof["name"], "bytes": proof["bytes"],
                                                 "rows": pq.ParquetFile(path).metadata.num_rows})
                        self.assertEqual(proof["sha256"], hashlib.sha256(blobs[-1]).hexdigest())
                    self.assertNotEqual(direct["filename"], remote["filename"])
                    self.assertTrue(blobs[0] == blobs[1])
                    sha = hashlib.sha256(blobs[0]).hexdigest()
                    note = "独立调用随机文件名不同，行数、大小与文件逐字节一致，文件 SHA256 " + sha
                    direct = {k: v for k, v in direct.items() if k != "filename"}
                    remote = {k: v for k, v in remote.items() if k != "filename"}
                self.assertEqual(remote, direct, name)
                self.assertEqual(digest(remote), digest(direct), name)
                RECORDS.append([name, "stdio", "是", "是" if same else "否", raw_direct, raw_remote,
                                digest(direct), digest(remote), note])
            for name, params in [
                ("query", {"sql": "SELECT * FROM read_text('REJECT_SECRET.csv')"}),
                ("query", {"sql": "SELECT 1", "limit": True}),
                ("get_data", {"table": "../REJECT_SECRET"}),
                ("export", {"table": "daily", "filename": "REJECT_SECRET"}),
            ]:
                denied = await client.call_tool(name, params)
                self.assertTrue(denied.is_error, name)
                reply = str(denied.content)
                for marker in ["REJECT_SECRET", str(HERE), "C:\\", "C:/"]:
                    self.assertNotIn(marker, reply)
        text = (Path(env["EAQS_DB_API_LOG_DIR"]) / "eaqs_api.jsonl").read_text(encoding="utf8")
        logs = [json.loads(line) for line in text.splitlines()]
        self.assertEqual(len(logs), len(CASES) + 4)
        self.assertEqual([e["tool"] for e in logs[:7]], list(CASES))
        self.assertEqual([e["rejected"] for e in logs], [False]*7 + [True]*4)
        self.assertEqual([e["params"]["tables"] for e in logs[:7]],
                         [[], ["daily"], ["daily"], ["adj_factor", "daily"], [], ["daily"], ["daily"]])
        for marker in ["REJECT_SECRET", "SELECT", "trade_date", "000001.SZ", "20261211", "142.0699"]:
            self.assertNotIn(marker, text)

    async def test_http(self):
        self.assertTrue((HERE.parent.parent / "eaqs.py").is_file(), "HTTP entry point missing")
        env = {k: os.environ[k] for k in ("SYSTEMROOT", "PATH", "TEMP", "TMP", "WINDIR") if k in os.environ}
        env.update(env_for(DIR / "http"))
        token = secrets.token_urlsafe(24)
        self.assertEqual(len(token), 32)
        host = "127.0.0.1"
        with socket.socket() as probe:
            probe.bind((host, 0))
            port = probe.getsockname()[1]
        args = [sys.executable, *ARGS, "--transport", "http", "--port", str(port)]
        for extra, auth, marker in [
            (["--host", host], {}, "EAQS_MCP_TOKEN"),
            (["--host", host], {"EAQS_MCP_TOKEN": token[:31]}, "32"),
            ([], {"EAQS_MCP_TOKEN": token}, "--host"),
            (["--host", "0.0.0.0"], {"EAQS_MCP_TOKEN": token}, "回环"),
        ]:
            rejected = subprocess.run([*args, *extra], env={**env, **auth}, cwd=HERE, timeout=45,
                                      capture_output=True, encoding="utf8")
            self.assertNotEqual(rejected.returncode, 0)
            self.assertFalse(token[:31] in rejected.stderr + rejected.stdout)
            self.assertIn(marker, rejected.stderr)
            HTTP[marker] = rejected.returncode
        env["EAQS_MCP_TOKEN"] = token
        HTTP["accepted_token_length"] = len(token)
        proc = subprocess.Popen([*args, "--host", host], env=env, cwd=HERE, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        url = f"http://{host}:{port}/mcp"
        try:
            for _ in range(450):
                if proc.poll() is not None:
                    self.fail("HTTP server exited before test")
                with socket.socket() as probe:
                    probe.settimeout(0.3)
                    if probe.connect_ex((host, port)) == 0:
                        break
                await asyncio.sleep(0.1)
            else:
                self.fail("no loopback listener")
            async with httpx2.AsyncClient(trust_env=False) as web:
                for label, headers in [
                    ("no_header", {}), ("bad_header", {"Authorization": "Bearer invalid"}),
                    ("two_headers", [("Authorization", "Bearer " + token), ("Authorization", "Bearer invalid")]),
                ]:
                    response = await web.post(url, json={}, headers=headers)
                    self.assertEqual(response.status_code, 401)
                    self.assertFalse(token in response.text)
                    HTTP[label] = response.status_code
                web.headers["Authorization"] = "Bearer " + token
                request = json.dumps(dict(jsonrpc="2.0", id=1, method="tools/list", params={})).encode()
                headers = {"Content-Type":"application/json","Accept":"application/json, text/event-stream"}
                for length, status in [(1048576,200),(1048577,413)]:
                    response = await web.post(url, content=request.ljust(length,b" "), headers=headers)
                    self.assertEqual(response.status_code,status)
                    self.assertFalse(token in response.text)
                    HTTP[str(length)] = status
                async with Client(streamable_http_client(url, http_client=web)) as client:
                    HTTP["tools"] = len((await client.list_tools()).tools)
                    self.assertEqual(HTTP["tools"], 7)
                    res = await client.call_tool("query", {"sql": "SELECT 123 AS test_value"})
                    self.assertFalse(res.is_error)
                    self.assertEqual(res.structured_content["rows"], [{"test_value": 123}])
                    HTTP["authenticated_query"] = True
        finally:
            if proc.poll() is None:
                proc.terminate()
            try:
                out, err = proc.communicate(timeout=12)
            except subprocess.TimeoutExpired:
                proc.kill()
                out, err = proc.communicate(timeout=12)
            self.assertFalse(token.encode() in out + err)
            self.assertIsNotNone(proc.poll())
            HTTP["child_reaped"] = True
        with socket.socket() as probe:
            probe.settimeout(1)
            self.assertNotEqual(probe.connect_ex((host, port)), 0)
            HTTP["listener_closed"] = True
        log = (Path(env["EAQS_DB_API_LOG_DIR"]) / "eaqs_api.jsonl").read_text(encoding="utf8")
        self.assertFalse(token in log or "test_value" in log)
        self.assertEqual(json.loads(log)["tool"], "query")
        counts = (Path(env["EAQS_DB_API_LOG_DIR"]) / "eaqs_rejections.jsonl").read_text(encoding="utf8")
        self.assertFalse(token in counts or "Bearer" in counts or "method" in counts)
        counters = [json.loads(row) for row in counts.splitlines()]
        self.assertTrue(all(set(row)=={"utc","reason","count"} for row in counters))
        self.assertEqual([row["reason"] for row in counters],["auth_failed"]*3+["request_too_large"])
        self.assertTrue(all(row["count"]==1 for row in counters))
        HTTP["auth_failed_count"] = 3
        HTTP["oversize_count"] = 1
        HTTP["token_absent"] = True


if __name__ == "__main__":
    os.environ.update(env_for(DIR / "direct"))
    with TemporaryDirectory(dir=HERE) as temporary:
        os.environ["EAQS_DB_EXPORT_DIR"] = temporary
        unittest.main(verbosity=2)
