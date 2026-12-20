"""eaqs publish、recheck 和隐私扫描（第二版计划 6.1～6.3；S3）。

在临时目录里建一个小工作库：tushare 的交易日历和日线、东方财富 10 年国债（公开）、本机登记表里的一个用户上传
数据集（不公开）。家目录和令牌都用假的。不联网，不碰本机的工作库和 data/。
"""
from collections import Counter
import contextlib
import io
import json
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest import mock

import pandas as pd
pd.set_option("compute.use_numexpr", False)
import pyarrow as pa
import pyarrow.parquet as pq

import sources
from eaqs_db import paths
from eaqs_db.catalog import SPECS
from eaqs_db.files import Lock, load, save
from eaqs_db.store import normalize, publish as store_publish
from ops import privacy, publish, recheck

DAYS = ["20261207", "20261208", "20261209", "20261210", "20261211"]
CODES = ["000001.SZ", "000002.SZ", "600000.SH"]
TOKEN = "f" * 8 + "0123456789abcdef" * 2  # 假令牌，40 个字母数字
FAKE_HOME = "qa-home-7319"
PRIVATE = "user.demo_index"
RUN = "1797000000000000000"
UPLOAD = """
[datasets."user.demo_index"]
name = "测试指数"
role = "用户上传"
visibility = "internal"
group = "指数专题"
freq = "日"
tushare_api = "无"
tushare_note = "测试用的自编指数，tushare 没有"
origin = "测试文件"
key = ["ts_code", "trade_date"]
date = "trade_date"
fetched = "ingest"
file = { paths = ["user/demo_index/a.csv", "user/demo_index/b.csv"], format = "csv", encoding = "utf-8-sig" }
fields = [
  { name = "ts_code", from = "代码", type = "str", meaning = "指数代码", unit = "—" },
  { name = "close", from = "收盘", type = "float", meaning = "收盘点位", unit = "点" },
  { name = "trade_date", from = "日期", type = "str", convert = "date8", meaning = "交易日期", unit = "YYYYMMDD" },
]
"""


def text_of(f):
    """文件的可读内容：Parquet 读成 CSV 文本（压缩过的字节里搜不到字），其他按字节。"""
    if f.suffix == ".parquet":
        return pq.read_table(f).to_pandas().to_csv(index=False).encode("utf-8")
    return f.read_bytes()


class FakeHome:
    """把家目录换成临时目录里的假目录，规则里的「用户目录名」就是 FAKE_HOME。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.home = self.base / FAKE_HOME
        self.home.mkdir()
        patcher = mock.patch.object(Path, "home", return_value=self.home)
        patcher.start()
        self.addCleanup(patcher.stop)


class PublishFixture(FakeHome):
    """临时目录里的小工作库（见文件开头）和发布目标 pkg/data。测试类再混入 unittest.TestCase
    （tests/ops/test_zero_agent.py 也用它：零智能代理在发布的几种故障下的表现）。"""

    def setUp(self):
        super().setUp()
        self.src = self.base / "db"
        self.target = self.base / "pkg" / "data"
        self.runtime = self.base / "runtime"
        for patcher in (
                mock.patch.dict(os.environ, EAQS_DB_DIR=str(self.src), EAQS_DB_API_LOG_DIR="",
                                EAQS_DB_EXPORT_DIR=str(self.base / "exports")),
                mock.patch.object(paths, "runtime", lambda *parts: self.runtime.joinpath(*parts)),
                mock.patch.object(privacy, "token_in_memory", return_value=TOKEN)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.build()

    def put(self, api, rows):
        s = SPECS[api]
        store_publish(self.src, s, normalize(s, pd.DataFrame(rows), {}, "2026-12-11T14:30:00+00:00"))

    def build(self):
        self.src.mkdir()
        log = self.src / "_log"
        save(log / "progress.json", dict(state="done", end="20261211", apis=[]))
        self.put("trade_cal", [dict(exchange="SSE", cal_date=d, is_open="1", pretrade_date=p)
                               for p, d in zip(["20261204", *DAYS], DAYS)])
        self.put("daily", [dict(ts_code=c, trade_date=d, open=10 + i, high=11 + i, low=9 + i, close=10.5 + i,
                                vol=100.0 * (i + 1), amount=1000.0 * (i + 1)) for d in DAYS[:4] for i, c in enumerate(CODES)])
        # 运行记录：更新检查点（一个不是接口名的文件不发布）、运行报告；本机才有的调用明细、备份、额度库
        save(log / "updates" / RUN / "daily.json", dict(state="done", units={}))
        save(log / "updates" / RUN / "daily.plan.json", {})
        save(log / "updates" / RUN / "notes.json", {})
        (log / "reports").mkdir()
        (log / "reports" / f"{RUN}.txt").write_text("晚档更新报告（测试）\n", encoding="utf-8")
        save(log / "state.json", {"stock_basic": "20261211"})
        for rel in ("calls/daily.jsonl", "backup/daily/old.parquet", "quota.sqlite"):
            (log / rel).parent.mkdir(parents=True, exist_ok=True)
            (log / rel).write_bytes(b"local only")
        # 本机登记表里的用户上传（不公开）和登记在仓库里的东方财富 10 年国债（公开）
        (self.src / sources.LOCAL).write_text("version = 1\n" + UPLOAD, encoding="utf-8")
        incoming = self.base / "incoming"
        (incoming / "eastmoney").mkdir(parents=True)
        pd.DataFrame({"日期": ["2026-12-07", "2026-12-08", "2026-12-09"], "中国国债收益率10年": [1.84, 1.83, 1.82],
                      "美国国债收益率10年": [4.1, 4.2, 4.3], "_fetched_utc": ["2026-12-10T08:00:00+00:00"] * 3}
                     ).to_parquet(incoming / "eastmoney/bond_zh_us_rate.parquet", index=False)
        (incoming / "user/demo_index").mkdir(parents=True)
        (incoming / "user/demo_index/a.csv").write_text("代码,收盘,日期\nDEMO1,100.5,2026-12-08\n", encoding="utf-8-sig")
        (incoming / "user/demo_index/b.csv").write_text("代码,收盘,日期\nDEMO2,200.25,2026-12-08\n", encoding="utf-8-sig")
        from eaqs_db.ingest import run
        reg = sources.check(root=self.src)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(run(self.src, reg, ["eastmoney.cn_bond_10y", PRIVATE], incoming)[1], [])
            self.assertEqual(run(self.src, reg, [PRIVATE], force=True)[1], [])

    def publish(self, **kw):
        kw.setdefault("dry_run", False)
        kw.setdefault("max_days", 31)
        return publish.publish(self.src, self.target, **kw)

    def refused(self, **kw):
        with self.assertRaises(publish.Refused) as r:
            self.publish(**kw)
        return r.exception


class PublishTest(PublishFixture, unittest.TestCase):
    def test_exports_only_public(self):
        s = self.publish()
        t = self.target
        for there in ("raw/tushare/daily", "raw/eastmoney/cn_bond_10y", "files/eastmoney/cn_bond_10y/bond_zh_us_rate.parquet",
                      "_log/ingest/eastmoney.cn_bond_10y.json", f"_log/updates/{RUN}/daily.plan.json",
                      f"_log/reports/{RUN}.txt", "_log/state.json", "_dashboard/index.html"):
            self.assertTrue((t / there).exists(), there)
        for gone in ("raw/user", "files/user", sources.LOCAL, f"_log/ingest/{PRIVATE}.json", "_log/calls", "_log/backup",
                     "_log/quota.sqlite", "_log/file-facts.json", "_log/stat-cache.json", "_log/writer.lock",
                     f"_log/updates/{RUN}/notes.json"):
            self.assertFalse((t / gone).exists(), gone)
        # 不公开数据集的编号、名称、取值一个字都不进 data/
        for f in t.rglob("*"):
            if f.is_file():
                content = text_of(f)
                for word in ("demo_index", "测试指数", "DEMO1"):
                    self.assertNotIn(word.encode("utf-8"), content, f"{f.relative_to(t)} 含 {word}")
        self.assertEqual(set(load(t / "_log/checks.json")), set(SPECS) | {"eastmoney.cn_bond_10y"})
        self.assertEqual(len(pd.read_parquet(t / "catalog/tables.parquet")), len(SPECS) + 1)
        self.assertIsNone(load(t / "_status/status.json")["disk_free_bytes"])
        runs = [json.loads(x) for x in (t / "_log/runs.jsonl").read_text("utf-8").splitlines()]
        self.assertEqual([(r["datasets"], r["written"]) for r in runs], [(["eastmoney.cn_bond_10y"], ["eastmoney.cn_bond_10y"])])
        self.assertEqual((s["public_other"], s["private_count"], s["runs"]), (["eastmoney.cn_bond_10y"], 1, dict(total=2, kept=1)))
        self.assertEqual(s["skipped_update_files"], [f"_log/updates/{RUN}/notes.json"])
        self.assertEqual(s["scan"]["hits"], 0)
        self.assertEqual(s["size"]["spans"]["trade_cal"]["days"], 4)
        self.assertTrue((self.runtime / "publish/last.json").is_file())
        # 公开库单独就能通过登记表核对（里面没有本机登记表）
        self.assertEqual(sorted(sources.check(root=t).datasets), ["eastmoney.cn_bond_10y"])

    def test_E602_recheck_matches_and_catches_changes(self):
        self.publish()
        for root in (self.target, self.src):
            with self.subTest(root=root.name):
                problems, info = recheck.recheck(root)
                self.assertEqual(problems, [])
                self.assertIsNone(info["copy"])
        checks = load(self.target / "_log/checks.json")
        checks["daily"]["reason"] = "被改过"
        save(self.target / "_log/checks.json", checks)
        problems, info = recheck.recheck(self.target)
        self.assertTrue(any("checks.json" in p and "daily" in p for p in problems), problems)
        self.assertIsNotNone(info["copy"])  # 对不上时复制品留着给人看
        with mock.patch.dict(os.environ, EAQS_DB_DIR=str(self.target)), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            code = recheck.main([])
        self.assertEqual(code, 4)
        self.assertTrue(out.getvalue().strip().splitlines()[-1].startswith("EAQS HUMAN: E602"), out.getvalue())

    def test_E601_limits(self):
        r = self.refused(max_days=1)
        self.assertEqual(r.code, "E601")
        self.assertTrue(any("trade_cal" in d for d in r.detail), r.detail)
        with mock.patch.object(publish, "MAX_BYTES", 1000):
            self.assertEqual(self.refused().code, "E601")
        with mock.patch.object(publish, "MAX_FILE", 100):
            self.assertEqual(self.refused().code, "E601")
        self.assertFalse(self.target.exists())

    def test_E600_privacy_scan_blocks(self):
        (self.src / "_log/reports/note.txt").write_text(f"令牌 {TOKEN}，路径 {self.home / 'x'}\n", encoding="utf-8")
        save(self.src / "_log/state.json", {"note": f"{PRIVATE} 和 测试指数"})
        r = self.refused()
        self.assertEqual(r.code, "E600")
        rules = Counter(re.search(r"\[(.+?)\]", d).group(1) for d in r.detail)
        self.assertEqual(rules["令牌原文"], 1)
        self.assertGreaterEqual(rules["不公开的数据集名字"], 2)
        self.assertGreaterEqual(rules["本机绝对路径"] + rules["用户目录名"], 1)
        self.assertFalse(any(TOKEN[:12] in d for d in r.detail))  # 令牌连片段都不显示
        self.assertFalse(self.target.exists())

    def test_E603_E300_preconditions(self):
        save(self.src / "_log/failover.json", {"daily": dict(standby="tencent.daily", notice="测试")})
        self.assertEqual(self.refused().code, "E603")
        (self.src / "_log/failover.json").unlink()
        with Lock(self.src):
            self.assertEqual(self.refused().code, "E300")
        (self.src / "_log/check-run.json").unlink()
        r = self.refused()
        self.assertEqual((r.code, r.command), ("NEXT", "check"))
        self.assertFalse(self.target.exists())

    def test_dry_run_then_replace_keeps_previous(self):
        s = self.publish(dry_run=True)
        self.assertFalse(self.target.exists())
        self.assertEqual(len(list(self.runtime.glob("publish/stage-*"))), 1)
        self.assertTrue(s["dry_run"])
        self.publish()
        before = sorted(p.relative_to(self.target).as_posix() for p in self.target.rglob("*"))
        s = self.publish()
        previous = list(self.runtime.glob("publish/previous-*"))
        self.assertEqual(len(previous), 1)
        self.assertIsNotNone(s["previous"])
        self.assertEqual(sorted(p.relative_to(previous[0]).as_posix() for p in previous[0].rglob("*")), before)

    def test_main_refuses_data_as_source(self):
        with mock.patch.dict(os.environ, EAQS_DB_DIR=str(paths.HOME / "data")), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            code = publish.main([])
        self.assertEqual(code, 4)
        self.assertIn("EAQS HUMAN: E603", out.getvalue())


class RunsFilterTest(unittest.TestCase):
    def test_keeps_public_ids_only(self):
        lines = [json.dumps(dict(command="update", end="1", fails=["daily"], skipped={"daily": "未到重取日"}), ensure_ascii=False),
                 json.dumps(dict(command="ingest", end="2", datasets=["eastmoney.x", "user.a"], written=["user.a"])),
                 json.dumps(dict(command="ingest", end="3", datasets=["user.a"], written=["user.a"])),
                 json.dumps(dict(command="ingest", end="4", datasets=["eastmoney.x"], detail="user.a 入库失败"),
                            ensure_ascii=False)]
        text, total, kept = publish.filter_runs("\r\n".join(lines) + "\r\n", {"daily", "eastmoney.x"}, re.compile(r"user\.a"))
        self.assertEqual((total, kept), (4, 2))
        out = text.splitlines()
        self.assertEqual(out[0], lines[0])  # 没改的行原样保留
        self.assertEqual(json.loads(out[1]), dict(command="ingest", end="2", datasets=["eastmoney.x"], written=[]))
        self.assertNotIn("\r", text)


class ScannerTest(FakeHome, unittest.TestCase):
    def rules(self, scanner):
        return Counter(h["rule"] for h in scanner.hits)

    def test_text_rules(self):
        s = privacy.Scanner(token=TOKEN, words=["user.demo_index", "测试指数"])
        s.scan_text("a.txt", f"C:\\Data\\x，/home/bob/y，{FAKE_HOME} 前后，令牌 {TOKEN}，ops@corp.cn，dev@example.invalid，"
                             "10.1.2.3，127.0.0.1，user.demo_index，测试指数")
        self.assertEqual(self.rules(s), Counter({"盘符路径": 1, "家目录或挂载路径": 1, "用户目录名": 1, "令牌原文": 1,
                                                 "邮箱": 1, "IPv4 地址": 1, "不公开的数据集名字": 2}))
        self.assertFalse(any(TOKEN[:12] in h.get("text", "") for h in s.hits))
        s = privacy.Scanner()
        s.scan_text("x.json", json.dumps({"root": str(self.home / "db")}))
        self.assertTrue(set(self.rules(s)) & {"本机绝对路径", "用户目录名"}, s.hits)

    def test_data_and_source_values(self):
        s = privacy.Scanner(words=["user.demo_index", "测试指数"])
        # 来源数据：网址里的 /home/、盘符样式、中文名称都不算；邮箱只计数；英文编号照查
        s.scan_text("raw/t/x/x.parquet:website", "http://example.cn/home/a\nD:/x\n测试指数\nir@corp.cn", data=True, source=True)
        self.assertEqual((s.hits, s.summary()["data_mail"]), ([], 1))
        s.scan_text("raw/t/x/x.parquet:name", "user.demo_index", data=True, source=True)
        self.assertEqual(self.rules(s), Counter({"不公开的数据集名字": 1}))
        # 我们自己写的数据文件（目录、清单）全部规则都查
        s = privacy.Scanner()
        s.scan_text("catalog/tables.parquet:note", "http://example.cn/home/a", data=True)
        self.assertEqual(self.rules(s), Counter({"家目录或挂载路径": 1}))

    def test_files(self):
        folder = self.base / "pkg"
        (folder / "raw/tushare/stock_company").mkdir(parents=True)
        (folder / "catalog").mkdir()
        frame = pa.table({"website": ["http://example.cn/home/a"]})
        pq.write_table(frame, folder / "raw/tushare/stock_company/x.parquet")
        pq.write_table(frame, folder / "catalog/t.parquet")
        (folder / "bad.bin").write_bytes(b"\xff\xfe\x00bad")
        (folder / "t.py").write_text("FAKE = 'C:\\\\tmp\\\\daily'\n", encoding="utf-8")
        s = privacy.Scanner(allow={"t.py": ("C:\\\\tmp\\\\daily",)})
        s.scan_tree(folder)
        self.assertEqual(sorted((h["where"], h["rule"]) for h in s.hits),
                         [("bad.bin", "无法按 UTF-8 读的文件"), ("catalog/t.parquet:website", "家目录或挂载路径")])


if __name__ == "__main__":
    unittest.main()
