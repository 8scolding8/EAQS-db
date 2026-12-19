"""S4 验收（第二版计划 4.5、十三节 S4）：看板网页的读数模块（site/js/eaqs-data.js）在 Node 下经 HTTP 读，
与 Python（pyarrow）读的逐值相同。

1. 全部 Parquet（数据文件、原文件留档、数据目录、清单、修订记录）逐列逐值相同：列名、类型、空值、
   64 位整数、日期文字、小数的每一位（规范摘要见 canon.py）。经真正的看板服务（eaqs serve）分段读。
2. 分段读失败能自动回退：服务器不认 Range（回 200）、分段请求报错（回 500）时改为整文件读，结果不变。
3. 取数（试运行）：各种形态的二十多个取法（日期区间、代码、字段、截断、超上限、按起止日挑文件），
   与 Python 同样的取法逐值相同。
没有 Node 时跳过；设 EAQS_REQUIRE_NODE=1 时判失败（GitHub 上的自动验证这样设）。
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
HOME = HERE.parents[1]
sys.path.insert(0, str(HERE))
import canon  # noqa: E402
import servers  # noqa: E402

DATA = Path(os.environ.get("EAQS_DB_DIR") or HOME / "data")
NODE = os.environ.get("EAQS_NODE") or shutil.which("node")
REQUIRE = os.environ.get("EAQS_REQUIRE_NODE") == "1"
FALLBACK_SAMPLE = 8  # 回退两种模式各读几个文件（含最大的和最小的）


def node(*args, timeout=1800):
    r = subprocess.run([NODE, str(HERE / "reconcile.mjs"), *map(str, args)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout)
    if r.returncode:
        raise AssertionError(f"Node 对账脚本失败：{(r.stderr or r.stdout)[-2000:]}")
    return r.stdout


def parquet_files(root):
    out = []
    for p in sorted(root.rglob("*.parquet")):
        rel = p.relative_to(root).as_posix()
        if any(part.startswith(".") for part in rel.split("/")):
            continue
        out.append({"path": rel, "bytes": p.stat().st_size})
    return out


@unittest.skipUnless(NODE or REQUIRE, "没有 Node（设 EAQS_REQUIRE_NODE=1 时不许跳过）")
class Reader(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not NODE:
            raise AssertionError("EAQS_REQUIRE_NODE=1 但找不到 Node")
        if not (DATA / "_site/index.json").is_file():
            raise AssertionError(f"数据根里没有站点数据（{DATA.name}/_site）：先运行 eaqs site build 或 eaqs publish")
        cls.tmp = Path(tempfile.mkdtemp(prefix="site-reader-"))
        cls.files = parquet_files(DATA)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_files(self, base, items, mode="auto"):
        src, dst = self.tmp / f"in-{len(items)}-{mode}.json", self.tmp / f"out-{len(items)}-{mode}.json"
        src.write_text(json.dumps(items), "utf-8")
        node("files", base, src, dst, mode)
        return json.loads(dst.read_text("utf-8"))["result"]

    def assert_same(self, got, items):
        for item in items:
            want = canon.file(DATA / item["path"])
            have = got[item["path"]]
            self.assertEqual(have["rows"], want["rows"], item["path"])
            self.assertEqual([c[0] for c in have["columns"]], [c[0] for c in want["columns"]], item["path"])
            for a, b in zip(have["columns"], want["columns"]):
                self.assertEqual(a, b, f"{item['path']} 的 {a[0]} 列与 Python 读的不同")

    def test_all_files_range(self):
        """全部 Parquet 经看板服务分段读，与 Python 逐值相同。"""
        self.assertGreater(len(self.files), 100)
        with servers.eaqs(HOME / "site", DATA) as base:
            got = self.run_files(base, self.files)
        self.assert_same(got, self.files)
        modes = {v["mode"] for v in got.values()}
        self.assertEqual(modes, {"range"}, "看板服务支持分段读，不该回退")
        tables = {f["path"].split("/")[2] for f in self.files if f["path"].startswith("raw/")}
        print(f"\n  对账：{len(self.files)} 个 Parquet（其中数据表 {len(tables)} 张）逐列逐值相同", flush=True)

    def test_fallback(self):
        """服务器不认 Range（回 200）或分段请求报错（回 500）：自动改为整文件读，结果不变。"""
        by_size = sorted(self.files, key=lambda f: f["bytes"])
        pick = {f["path"]: f for f in by_size[:FALLBACK_SAMPLE // 2] + by_size[-(FALLBACK_SAMPLE // 2):]}
        items = list(pick.values())
        for mode, word in (("ignore", "回 200"), ("error", "HTTP 500")):
            with self.subTest(mode=mode), servers.plain(DATA, mode) as base:
                got = self.run_files(base, items)
                self.assert_same(got, items)
                for path, v in got.items():
                    self.assertEqual(v["mode"], "whole", path)
                    self.assertIn(word, v["fallback"] or "", path)

    def test_whole_mode(self):
        """页面也可以直接整文件读（mode=whole），结果相同。"""
        items = sorted(self.files, key=lambda f: f["bytes"])[-2:]
        with servers.eaqs(HOME / "site", DATA) as base:
            got = self.run_files(base, items, "whole")
        self.assert_same(got, items)
        self.assertEqual({v["mode"] for v in got.values()}, {"whole"})

    def test_queries(self):
        """试运行的取数：Node（Database.query）与 Python 同样的取法逐值相同。"""
        cases = query_cases(DATA)
        self.assertGreaterEqual(len(cases), 20)
        src, dst = self.tmp / "queries.json", self.tmp / "queries-out.json"
        src.write_text(json.dumps(cases, ensure_ascii=False), "utf-8")
        with servers.eaqs(HOME / "site", DATA) as base:
            node("query", base, src, dst)
        got = json.loads(dst.read_text("utf-8"))["result"]
        self.assertEqual(len(got), len(cases))
        kinds = set()
        for case, have in zip(cases, got):
            with self.subTest(case=case["label"]):
                detail = json.loads((DATA / "_site/tables" / f"{case['id']}.json").read_text("utf-8"))
                kinds.add(detail["shape"]["kind"])
                if case.get("maxBytes"):
                    self.assertTrue(have["tooBig"], "超过上限应该不读")
                    continue
                kind = detail["shape"]["date_kind"]
                want, total, truncated, columns = canon.query(
                    DATA, detail, norm(kind, case.get("start")), norm(kind, case.get("end")), case.get("codes"),
                    case.get("fields"), case.get("limit", 20000))
                self.assertEqual((have["total"], have["truncated"]), (total, truncated))
                self.assertEqual([c[0] for c in have["columns"]], columns)
                self.assertEqual(have["columns"], want["columns"])
                if case.get("expect_truncated"):
                    self.assertTrue(have["truncated"])
                if case.get("expect_files") is not None:
                    self.assertEqual(len(have["files"]), case["expect_files"])
                self.assertGreater(have["total"], 0, "取法应该取到数据")
        self.assertTrue({"panel", "series", "wide", "report", "event", "period", "snapshot"} <= kinds, kinds)


def norm(kind, value):
    """页面上的日期写法 → 库里的写法（与 eaqs-data.js 的 normalizeDate 一样）。"""
    if not value:
        return None
    s = "".join(ch for ch in str(value).strip().upper() if ch not in "-/. ")
    return s[:6] if kind == "month" and len(s) == 8 else s


def query_cases(root):
    """按数据定取法（我定）：每种形态至少一个；代码取这张表最新文件里排在前面的两个，再加一个不存在的代码。"""
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    def detail(api):
        return json.loads((root / "_site/tables" / f"{api}.json").read_text("utf-8"))

    def values(api, column):
        d = detail(api)
        f = [f for f in d["files"] if f["rows"]][-1]
        col = pq.read_table(root / f["path"], columns=[column]).column(column)
        return sorted(v for v in pc.unique(col).to_pylist() if v is not None)

    def codes(api):
        d = detail(api)
        found = values(api, d["shape"]["code"])
        return found[:2] + ["NOT.EXIST"]

    def dates(api):
        d = detail(api)
        return values(api, d["shape"]["date"])

    cases = []

    def add(label, api, **q):
        cases.append(dict(label=label, id=api, **q))

    d = dates("daily")
    add("日线：两只股票、全周、五个字段", "daily", start=d[0], end=d[-1], codes=codes("daily"),
        fields=["open", "high", "low", "close", "vol"])
    add("日线：中间三天、全市场、全部字段", "daily", start=d[1], end=d[3])
    add("日线：不加条件（超过 20,000 行截断）", "daily", expect_truncated=True)
    add("日线：超过上限不读", "daily", maxBytes=1000)
    add("日线：只限起点", "daily", start=d[-2])
    add("复权周月线：只读 2000 年的文件", "stk_week_month_adj", start="20000101", end="20001231", expect_files=1)
    add("东方财富 10 年国债（单条序列）：两年", "eastmoney.cn_bond_10y", start="20200101", end="20211231",
        expect_files=2)
    add("美国国债收益率曲线（宽表）", "us_tycr")
    add("Shibor（宽表）：只限起点", "shibor", start=dates("shibor")[2])
    add("利润表（报告期）：两只股票", "income_vip", codes=codes("income_vip"))
    fi = detail("fina_indicator_vip")
    add("财务指标（报告期）：三个字段", "fina_indicator_vip", fields=fi["shape"]["values"][:3],
        start=dates("fina_indicator_vip")[0])
    add("分红送股（事件）：全部", "dividend")
    hd = dates("stk_holdertrade")
    add("股东增减持（事件）：公告日区间", "stk_holdertrade", start=hd[0], end=hd[len(hd) // 2])
    add("券商每月荐股（月度）", "broker_recommend", start=dates("broker_recommend")[-1][:4] + "-" +
        dates("broker_recommend")[-1][4:], end=dates("broker_recommend")[-1])
    add("GDP（季度）", "cn_gdp", start=dates("cn_gdp")[0], end=dates("cn_gdp")[-1])
    add("股票列表（快照）：两只股票", "stock_basic", codes=codes("stock_basic"))
    add("概念板块成分（快照，超过 20,000 行截断）", "ths_member", expect_truncated=True)
    add("交易日历（面板，代码是交易所）", "trade_cal", codes=["SSE"])
    add("融资融券汇总（面板，代码是交易所）", "margin", codes=codes("margin"))
    fn = dates("fund_nav")
    add("基金净值（大表）：两只基金", "fund_nav", codes=codes("fund_nav"), start=fn[0], end=fn[-1])
    add("期权日线：最后一天", "opt_daily", start=dates("opt_daily")[-1], end=dates("opt_daily")[-1],
        fields=["close", "vol", "oi"])
    add("沪深股通十大成交股（日期列是 _p_trade_date）", "hsgt_top10", start=dates("hsgt_top10")[0])
    add("财经日历（事件，没有代码）", "eco_cal", start=dates("eco_cal")[-1])
    add("日线：截断到 100 行", "daily", start=d[0], end=d[0], limit=100, expect_truncated=True)
    return cases


if __name__ == "__main__":
    unittest.main()
