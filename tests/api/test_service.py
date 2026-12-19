"""Service-wide quotas, admission and read-only discovery."""
import asyncio
from contextlib import redirect_stderr
import io
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent.parent))  # 包根：eaqs_api、eaqs_db
import eaqs_api as api
from eaqs_api import _mcp, _query
from mcp import Client, StdioServerParameters
from mcp.server.mcpserver.exceptions import ToolError
import test_mcp

LIMITS = {}


class ServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        asyncio.get_running_loop().slow_callback_duration = 10
        tmp = TemporaryDirectory(dir=HERE)
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.env = test_mcp.env_for(self.folder)
        self.enterContext(patch.dict(os.environ, self.env))

    async def test_query_only_stdio(self):
        env = self.env.copy()
        env.pop("EAQS_DB_EXPORT_DIR")
        env["EAQS_DB_QUERY_ONLY"] = "1"
        params = StdioServerParameters(command=sys.executable, args=test_mcp.ARGS, env=env, cwd=HERE)
        async with Client(params, read_timeout_seconds=75) as client:
            names = sorted(t.name for t in (await client.list_tools()).tools)
            self.assertEqual(names, sorted(set(test_mcp.CASES)-{"export"}))
            self.assertTrue((await client.call_tool("export", {"table": "daily"})).is_error)
            result = await client.call_tool("query", {"sql": "SELECT count(*) AS n FROM tushare.daily"})
            self.assertFalse(result.is_error)
            self.assertEqual(result.structured_content["rows"], [{"n":50205}])
            LIMITS["query_only_tools"] = names
        self.assertFalse((self.folder/"exports").exists())

    async def test_capacity_queue_and_timeout(self):
        # Only delay one real table read; use a single gate across dissimilar tools.
        started, finish = threading.Event(), threading.Event()
        old = _query.Query.read

        def slow(*args, **kwargs):
            started.set()
            if not finish.wait(15):
                raise AssertionError("test barrier timed out")
            return old(*args, **kwargs)

        with patch.dict(os.environ, EAQS_DB_MAX_CONCURRENCY="1", EAQS_DB_MAX_QUEUE="1",
                        EAQS_DB_QUEUE_TIMEOUT_SECONDS="0.4"):
            service = _mcp.MarketServer()
            with patch.object(_query.Query, "read", slow):
                running = asyncio.create_task(service.call_tool("get_data",dict(table="daily",codes=[])))
                try:
                    self.assertTrue(await asyncio.to_thread(started.wait, 8))
                    t = time.monotonic()
                    waiter = asyncio.create_task(service.call_tool("data_status", {}))
                    for _ in range(50):
                        if service.capacity.statistics().tasks_waiting == 1:
                            break
                        await asyncio.sleep(0.002)
                    self.assertEqual(service.capacity.statistics().tasks_waiting, 1)
                    for name in ("query","list_tables","export","get_prices","describe_table"):
                        with self.assertRaisesRegex(ToolError,"排队已满"):
                            await service.call_tool(name, test_mcp.CASES[name])
                    with self.assertRaisesRegex(ToolError,"排队超时"):
                        await waiter
                    LIMITS["wait_seconds"] = round(time.monotonic()-t,4)
                    self.assertGreaterEqual(LIMITS["wait_seconds"],0.35)
                    self.assertFalse((self.folder/"exports").exists())
                finally:
                    finish.set()
                    await running
            await service.call_tool("data_status",{})
            self.assertEqual(service.capacity.borrowed_tokens,0)
            LIMITS["full_denied"] = 5
            LIMITS["recovered"] = True
            events = [json.loads(line) for line in (self.folder/"logs/eaqs_api.jsonl").read_text("utf8").splitlines()]
            self.assertEqual(len(events),8)
            self.assertEqual(sum(e["rejected"] for e in events),6)

    async def test_cancelled_queue_frees_place(self):
        with patch.dict(os.environ, EAQS_DB_MAX_CONCURRENCY="1", EAQS_DB_MAX_QUEUE="1"):
            service = _mcp.MarketServer()
            async with service.capacity:
                pending = asyncio.create_task(service.call_tool("data_status",{}))
                await asyncio.sleep(0.02)
                pending.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await pending
                self.assertEqual(service.capacity.statistics().tasks_waiting,0)
            self.assertFalse((await service.call_tool("query", {"sql":"SELECT 1 AS a"})).is_error)

    async def test_byte_cap_and_export_cap(self):
        with patch.dict(os.environ, EAQS_DB_MAX_RESPONSE_BYTES="1024", EAQS_DB_EXPORT_MAX_ROWS="2"):
            service = _mcp.MarketServer()
            actual = {}
            async with Client(service) as client:
                for name, params in [
                    ("query",dict(sql="SELECT * FROM tushare.daily LIMIT 100")),
                    ("get_data",dict(table="daily",codes=["000001.SZ","000002.SZ"])),
                    ("get_prices",dict(codes=["000001.SZ","000002.SZ"])),
                    ("list_tables",{}), ("data_status",{}), ("describe_table",dict(table="daily")),
                ]:
                    reply = await client.call_tool(name,params)
                    self.assertFalse(reply.is_error, name)
                    size = len(reply.model_dump_json(by_alias=True,exclude_none=True).encode())
                    actual[name] = size
                    self.assertLessEqual(size,1024)
                    self.assertTrue(reply.structured_content["truncated"])
                    self.assertEqual(reply.structured_content["rows"],[])
                    self.assertIn("字节",reply.structured_content["message"])
                    if name=="query":
                        self.assertEqual(reply.structured_content["total_rows"],100)
                small = await client.call_tool("query",dict(sql="SELECT 1 AS value"))
                self.assertEqual(small.structured_content["rows"],[{"value":1}])
                refused = await client.call_tool("export",dict(table="trade_cal"))
                self.assertTrue(refused.is_error)
                self.assertFalse(list((self.folder/"exports").glob("*")))
                LIMITS["clipped_bytes"] = actual
            logs = [json.loads(s) for s in (self.folder/"logs/eaqs_api.jsonl").read_text("utf8").splitlines()]
            self.assertEqual([e["rejected"] for e in logs], [True]*6+[False,True])
            self.assertTrue(all(e["returned_rows"]==0 for e in logs[:6]))

    async def test_wide_sql_stops_decoding_and_keeps_total(self):
        from eaqs_api import _sql
        with patch.dict(os.environ, EAQS_DB_MAX_RESPONSE_BYTES="512"):
            service = _mcp.MarketServer()
            sql = "SELECT '" + "宽"*1024 + "' AS wide FROM tushare.daily LIMIT 1000"
            with patch.object(_sql, "_value", wraps=_sql._value) as decode:
                result = await service.call_tool("query", dict(sql=sql))
            self.assertEqual(result.structured_content["total_rows"], 1000)
            self.assertEqual(result.structured_content["rows"], [])
            self.assertTrue(result.structured_content["truncated"])
            self.assertLessEqual(len(result.model_dump_json(by_alias=True, exclude_none=True).encode()),512)
            self.assertLess(decode.call_count,1000)

    def test_invalid_startup_configuration(self):
        for key, value in (("QUERY_ONLY","maybe"),("MAX_CONCURRENCY","0"),("MAX_QUEUE","-1"),
                           ("QUEUE_TIMEOUT_SECONDS","nan"),("MAX_RESPONSE_BYTES","0"),
                           ("EXPORT_MAX_ROWS","-2")):
            with patch.dict(os.environ,{"EAQS_DB_"+key:value}), self.assertRaises(api.QueryError):
                _mcp.MarketServer()

    def test_counter_failure_alert_is_sanitized(self):
        err = io.StringIO()
        with patch.object(_mcp, "_open_log", side_effect=OSError("private_location")), redirect_stderr(err):
            _mcp._count_rejection("auth_failed")
        self.assertEqual(err.getvalue().strip(), "AUDIT_WRITE_FAILED")


if __name__=="__main__":
    unittest.main(verbosity=2)
