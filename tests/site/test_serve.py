"""看板服务（eaqs serve，eaqs_api/web.py）：网页和数据文件、分段读、只读、白名单、只接受本机地址、端口被占用。
只读数据根；不真的长时间起服务（用 Starlette 的测试客户端，端口测试只绑一下就放）。"""
import contextlib
import io
import os
from pathlib import Path
import socket
import unittest

HERE = Path(__file__).resolve().parent
HOME = HERE.parents[1]
DATA = Path(os.environ.get("EAQS_DB_DIR") or HOME / "data")

from eaqs_api.web import CSP, app, main, safe_join  # noqa: E402


class Serve(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from starlette.testclient import TestClient
        cls.client = TestClient(app(HOME / "site", DATA), base_url="http://127.0.0.1:8765")
        import pyarrow.parquet as pq
        cls.parquet = sorted(pq.read_table(DATA / "_manifest/manifest.parquet").column("path").to_pylist())[0]

    def test_page_and_modules(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.headers["content-type"].startswith("text/html"))
        self.assertEqual(r.headers["content-security-policy"], CSP)
        self.assertEqual(r.headers["x-content-type-options"], "nosniff")
        for path in ("/js/eaqs-data.js", "/vendor/hyparquet/index.js", "/vendor/fzstd/index.mjs"):
            r = self.client.get(path)
            self.assertEqual(r.status_code, 200, path)
            self.assertTrue(r.headers["content-type"].startswith("text/javascript"), path)

    def test_data_files(self):
        if (DATA / "_site/index.json").is_file():
            r = self.client.get("/data/_site/index.json")
            self.assertEqual(r.status_code, 200)
            self.assertIn("tables", r.json())
        r = self.client.get("/data/" + self.parquet)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.content, (DATA / self.parquet).read_bytes())

    def test_range(self):
        """分段读：回 206 和请求的那一段；结尾一段（Parquet 的 footer）也对。"""
        raw = (DATA / self.parquet).read_bytes()
        r = self.client.get("/data/" + self.parquet, headers={"Range": "bytes=0-3"})
        self.assertEqual(r.status_code, 206)
        self.assertEqual(r.content, b"PAR1")
        self.assertEqual(r.headers["content-range"], f"bytes 0-3/{len(raw)}")
        n = len(raw)
        r = self.client.get("/data/" + self.parquet, headers={"Range": f"bytes={n - 8}-{n - 1}"})
        self.assertEqual((r.status_code, r.content), (206, raw[-8:]))
        r = self.client.head("/data/" + self.parquet)
        self.assertEqual((r.status_code, r.content, int(r.headers["content-length"])), (200, b"", n))

    def test_allowlist(self):
        """白名单以外、越界、隐藏文件、写锁、调用明细一律 404。"""
        for path in ("/data/_log/writer.lock", "/data/_log/runs.jsonl", "/data/_log/calls/x.jsonl",
                     "/data/registry.local.toml", "/data/../eaqs.py", "/data/raw/%2e%2e/%2e%2e/eaqs.py",
                     "/data/.secret", "/data/raw/..%5c..%5ceaqs.py", "/../eaqs.py", "/data/_log/quota.sqlite",
                     "/data/raw/a:b.parquet", "/data/", "/nope.html"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 404)

    def test_read_only_and_host(self):
        self.assertEqual(self.client.post("/data/_site/index.json").status_code, 405)
        self.assertEqual(self.client.put("/").status_code, 405)
        self.assertEqual(self.client.get("/", headers={"Host": "evil.example"}).status_code, 400)
        self.assertEqual(self.client.get("/", headers={"Host": "localhost:8765"}).status_code, 200)

    def test_safe_join(self):
        self.assertIsNone(safe_join(DATA, "raw/../_log/writer.lock", ("raw/",)))
        self.assertIsNone(safe_join(DATA, "raw\\x", ("raw/",)))
        self.assertIsNone(safe_join(DATA, "_status/status.json", ("raw/",)))
        self.assertIsNotNone(safe_join(DATA, self.parquet, ("raw/", "files/")))

    def test_refuses_other_hosts(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main(["--host", "0.0.0.0", "--data", str(DATA)])

    def test_E510_port_busy(self):
        """端口被占用：最后一行 EAQS HUMAN: E510，退出码 4，不碰数据根。"""
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            s.listen(1)
            port = s.getsockname()[1]
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["--port", str(port), "--data", str(DATA)])
        self.assertEqual(code, 4)
        self.assertIn("EAQS HUMAN: E510", out.getvalue().strip().splitlines()[-1])


if __name__ == "__main__":
    unittest.main()
