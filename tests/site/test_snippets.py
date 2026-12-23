"""S5 验收（第二版计划 4.3「试运行的边界」、十四节第 3 项）：页面给的 Python 抽 20 张表实跑，与页面结果逐值相同；
导出的 CSV 读回与结果相同。

1. Node（snippets.mjs）用看板网页自己的代码，经真正的看板服务（eaqs serve）分段读：详情页的 Trial
   （打开页面时的默认取法、改条件、勾选字段、取数、三种写法、导出 CSV）。20 张表、7 种形态、25 个取法。
2. 页面给的 Python 原样运行：新开一个 Python，在包根目录（写法第一行就这么要求），数据根与看板相同，
   取出它算出的 df。结果超过 20,000 行时页面给的是 export，读它导出的 CSV，前 20,000 行与页面相同。
3. 页面给的 SQL 用 eaqs_api.query(sql, limit=20000) 运行（写法第一行的注释就这么写），也在那个新开的 Python 里。
4. 逐值比较列名、行数、行序和每个值：
   - 64 位整数：页面是 BigInt，Python 是 int（pandas 里带空值的整数列是小数，按小数比）；
   - 小数：位级相同（-0 与 0 不同，NaN 与 NaN 相同）；
   - 空值：页面是 null；pandas 的小数列里是 NaN，文字列里是 None 或 pd.NA（按文件里记的 pandas 类型还原）；
     SQL 结果里非有限小数也写成 None；
   - 文字：逐字相同。
5. 页面导出的 CSV（与「导出 CSV」按钮同一个函数）去掉 BOM 读回：列名、行数、每个格子与页面结果相同。
   CSV 是文字，数按数值比（-0 与 0 相同），空格子是空值。
没有 Node 时跳过；设 EAQS_REQUIRE_NODE=1 时判失败（GitHub 上的自动验证这样设）。
"""
import csv
from decimal import Decimal
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
HOME = HERE.parents[1]
sys.path.insert(0, str(HERE))
import servers  # noqa: E402

DATA = Path(os.environ.get("EAQS_DB_DIR") or HOME / "data")
NODE = os.environ.get("EAQS_NODE") or shutil.which("node")
REQUIRE = os.environ.get("EAQS_REQUIRE_NODE") == "1"
LIMIT = 20000
SHAPES = {"panel", "series", "wide", "report", "period", "event", "snapshot"}

# 在新开的 Python 里原样运行页面给的写法（从标准输入读这段程序，所以包根目录在导入路径上，与用户的用法一样）
DRIVER = r'''# -*- coding: utf-8 -*-
import contextlib, io, json, sys

def tag(v):
    if v is None or isinstance(v, (bool, str)):
        return v
    if isinstance(v, int):
        return {"i": str(v)}
    if isinstance(v, float):
        return {"d": repr(v)}
    if type(v).__name__ in ("NAType", "NaTType"):
        return None  # pandas 的缺失值（文字列按文件里记的 pandas 类型还原时是 pd.NA）
    return {"x": type(v).__name__ + ":" + repr(v)}

def run(case):
    item = {}
    ns = {"__name__": "__main__"}
    printed = io.StringIO()
    try:
        with contextlib.redirect_stdout(printed):
            exec(compile(case["python"], "<snippet " + case["id"] + ">", "exec"), ns)
    except Exception as exc:
        item["error"] = type(exc).__name__ + ": " + str(exc)
    else:
        item["printed"] = bool(printed.getvalue().strip())
        if "df" in ns:
            df = ns["df"]
            item["frame"] = {"columns": [str(c) for c in df.columns], "rows": len(df),
                             "data": [[tag(v) for v in df[c].tolist()] for c in df.columns],
                             "total_rows": df.attrs.get("total_rows"), "truncated": df.attrs.get("truncated")}
        elif "info" in ns:
            item["export"] = ns["info"]
        else:
            item["error"] = "no df or info"
    if case.get("sql"):
        import eaqs_api
        try:
            res = eaqs_api.query(case["sql"], limit=LIMIT)
        except Exception as exc:
            item["sql"] = {"error": type(exc).__name__ + ": " + str(exc)}
        else:
            item["sql"] = {"columns": res["columns"], "total_rows": res["total_rows"], "truncated": res["truncated"],
                           "message": res.get("message"),
                           "rows": [[tag(r[c]) for c in res["columns"]] for r in res["rows"]]}
    return item

LIMIT = int(sys.argv[3])
with open(sys.argv[1], encoding="utf-8") as f:
    cases = json.load(f)
with open(sys.argv[2], "w", encoding="utf-8") as f:
    json.dump([run(c) for c in cases], f, ensure_ascii=False)
'''


def decode(v):
    if isinstance(v, dict):
        if "i" in v:
            return int(v["i"])
        if "d" in v:
            return float(v["d"])
        raise AssertionError(f"对账不支持的取值：{v}")
    return v


def same_float(a, b):
    return (math.isnan(a) and math.isnan(b)) or struct.pack("<d", a) == struct.pack("<d", b)


def frame_cell(kind, want, got):
    """页面的值 want 与页面给的 Python（get_data，pandas）算出的值 got。"""
    if want is None:
        return got is None or (type(got) is float and math.isnan(got))
    if kind == "S":
        return type(got) is str and got == want
    if kind == "I":
        if type(got) is int:
            return got == want
        return type(got) is float and got == float(want)  # 带空值的整数列在 pandas 里是小数
    if kind == "D":
        return type(got) is float and same_float(got, want)
    raise AssertionError(f"对账不支持的类型：{kind}")


def sql_cell(kind, want, got):
    """页面的值 want 与 eaqs_api.query 的值 got。"""
    if want is None:
        return got is None
    if kind == "S":
        return type(got) is str and got == want
    if kind == "I":
        return type(got) is int and got == want
    if kind == "D":
        if not math.isfinite(want):
            return got is None  # query 的结果要能写成 JSON，非有限小数写成 None
        return type(got) is float and same_float(got, want)
    raise AssertionError(f"对账不支持的类型：{kind}")


def csv_cell(kind, want, cell):
    """页面的值 want 与 CSV 读回的一格 cell（文字）。"""
    if want is None:
        return cell == ""
    if kind == "S":
        return cell == want
    if kind == "I":
        return cell != "" and Decimal(cell) == want
    if kind == "D":
        if cell == "":
            return math.isnan(want)  # pandas 导出时 NaN 也写成空格子
        got = float(cell)
        return (math.isnan(got) and math.isnan(want)) or got == want
    raise AssertionError(f"对账不支持的类型：{kind}")


def mismatches(columns, kinds, want_cols, got_cols, cell, limit=5):
    bad = []
    for name, want, got in zip(columns, want_cols, got_cols):
        for i, (w, g) in enumerate(zip(want, got)):
            if not cell(kinds[name], w, g):
                bad.append(f"第 {i + 1} 行 {name}：页面 {w!r}，这边 {g!r}")
                if len(bad) >= limit:
                    return bad
    return bad


def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    return rows[0], rows[1:]


def page_columns(case):
    rows = [[decode(v) for v in row] for row in case["rows"]]
    return [list(col) for col in zip(*rows)] if rows else [[] for _ in case["columns"]]


def cases(root):
    """25 个取法（我定）：20 张表、7 种形态。没写的条件保持打开页面时的默认，日期照页面上的写法。
    代码取这张表最新文件里排在前面的；日期取这张表里实际有的。"""
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    def detail(api):
        return json.loads((root / "_site/tables" / f"{api}.json").read_text("utf-8"))

    def values(api, column):
        d = detail(api)
        f = [f for f in d["files"] if f["rows"]][-1]
        col = pq.read_table(root / f["path"], columns=[column]).column(column)
        return sorted(v for v in pc.unique(col).to_pylist() if v is not None)

    def codes(api, n=2):
        return values(api, detail(api)["shape"]["code"])[:n]

    def dates(api):
        return values(api, detail(api)["shape"]["date"])

    def page(v):  # 库里的写法 → 页面上的写法
        return f"{v[:4]}-{v[4:6]}-{v[6:]}" if len(v) == 8 else v

    out = []

    def add(label, api, **change):
        out.append(dict(label=label, id=api, **change))

    d = dates("daily")
    add("日线：打开页面时的默认（最近一天、全部股票、全部字段）", "daily")
    add("日线：一只股票、全部日子", "daily", codes=codes("daily", 1), start=page(d[0]), end=page(d[-1]))
    add("日线：两只股票、中间三天、五个字段", "daily", codes=codes("daily"), start=page(d[1]), end=page(d[3]),
        fields=["open", "high", "low", "close", "vol"])
    add("日线：清空字段（只带日期和代码）", "daily", codes=codes("daily"), fields=[])
    add("日线：全市场全周（超过 20,000 行，页面给 export）", "daily", codes=[], start=page(d[0]), end=page(d[-1]))
    add("交易日历：代码列是交易所", "trade_cal", codes=["SSE"])
    fh = dates("fut_holding")[-1]
    add("期货持仓排名：代码列是 symbol、最后一天", "fut_holding", codes=codes("fut_holding", 1),
        start=page(fh), end=page(fh))
    add("沪深股通十大成交股：日期列是分区列（默认）", "hsgt_top10")
    add("东方财富 10 年国债：默认（近 1 年）", "eastmoney.cn_bond_10y")
    add("东方财富 10 年国债：两年、两个文件", "eastmoney.cn_bond_10y", start="2020-01-01", end="2021-12-31")
    add("VIX 指数：默认", "vix_index")
    add("美国国债收益率曲线：默认", "us_tycr")
    add("Shibor：只限起点、三个期限（on、1w 在 SQL 里要加引号）", "shibor", start=page(dates("shibor")[2]), end="",
        fields=["on", "1w", "1y"])
    add("利润表：默认（最近一期、全部公司）", "income_vip")
    add("财务指标：两只股票、三个字段", "fina_indicator_vip", codes=codes("fina_indicator_vip"),
        fields=["eps", "dt_eps", "gross_margin"])
    add("分红送股：默认（近 30 天）", "dividend")
    hd = dates("stk_holdertrade")
    add("股东增减持：公告日前半段", "stk_holdertrade", start=page(hd[0]), end=page(hd[len(hd) // 2]))
    add("财经日历：默认（没有代码列）", "eco_cal")
    add("券商每月荐股：默认（月度，month 列在 SQL 里要加引号）", "broker_recommend")
    add("国内生产总值：默认（季度，quarter 列在 SQL 里要加引号）", "cn_gdp")
    add("国家统计局发布日程：默认（月度、没有代码列）", "cn_schedule")
    add("股票列表：两只股票", "stock_basic", codes=codes("stock_basic"))
    add("游资名录：默认（代码列是中文名，desc 列在 SQL 里要加引号）", "hm_list")
    add("指数行业分类：两个代码", "index_classify", codes=codes("index_classify"))
    add("同花顺概念板块成分：默认（超过 20,000 行，页面给 export）", "ths_member")
    return out


@unittest.skipUnless(NODE or REQUIRE, "没有 Node（设 EAQS_REQUIRE_NODE=1 时不许跳过）")
class Snippets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not NODE:
            raise AssertionError("EAQS_REQUIRE_NODE=1 但找不到 Node")
        if not (DATA / "_site/index.json").is_file():
            raise AssertionError(f"数据根里没有站点数据（{DATA.name}/_site）：先运行 eaqs site build 或 eaqs publish")
        cls.tmp = Path(tempfile.mkdtemp(prefix="site-snippets-"))
        cls.cases = cases(DATA)
        src = cls.tmp / "cases.json"
        src.write_text(json.dumps(cls.cases, ensure_ascii=False), "utf-8")
        cls.pages = cls.tmp / "page"
        with servers.eaqs(HOME / "site", DATA) as base:
            r = subprocess.run([NODE, str(HERE / "snippets.mjs"), base, str(src), str(cls.pages)], capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=1800)
        if r.returncode:
            raise AssertionError(f"Node 一侧失败：{(r.stderr or r.stdout)[-2000:]}")
        cls.page = json.loads((cls.pages / "cases.json").read_text("utf-8"))
        # 页面给的 Python 和 SQL：新开一个 Python，在包根目录，数据根与看板相同；导出、审计日志写到临时目录
        cls.exports = cls.tmp / "exports"
        env = dict(os.environ, EAQS_DB_DIR=str(DATA), EAQS_DB_EXPORT_DIR=str(cls.exports),
                   EAQS_DB_API_LOG_DIR=str(cls.tmp / "logs"), PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
        todo, done = cls.tmp / "run.json", cls.tmp / "ran.json"
        todo.write_text(json.dumps([{"id": p["id"], "python": p["python"], "sql": p["sql"]} for p in cls.page],
                                   ensure_ascii=False), "utf-8")
        r = subprocess.run([sys.executable, "-", str(todo), str(done), str(LIMIT)], input=DRIVER, cwd=HOME, env=env,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1800)
        if r.returncode:
            raise AssertionError(f"运行页面给的写法失败：{(r.stderr or r.stdout)[-2000:]}")
        cls.ran = json.loads(done.read_text("utf-8"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_cover(self):
        """抽样覆盖：至少 20 张表、7 种形态都有；有超过 20,000 行改用 export 的；SQL 里有要加引号的字段名。"""
        self.assertEqual(len(self.page), len(self.cases))
        self.assertGreaterEqual(len({p["id"] for p in self.page}), 20)
        self.assertEqual({p["shape"] for p in self.page}, SHAPES)
        self.assertGreaterEqual(sum(p["whole"] for p in self.page), 2)
        sql = "\n".join(p["sql"] or "" for p in self.page)
        for quoted in ('"on"', '"1w"', '"month"', '"quarter"', '"desc"'):
            self.assertIn(quoted, sql)
        for p in self.page:
            self.assertFalse(p["tooBig"], p["label"])
            self.assertGreater(p["total"], 0, f"{p['label']}：取法应该取到数据")
        print(f"\n  抽样：{len(self.page)} 个取法、{len({p['id'] for p in self.page})} 张表、7 种形态；"
              f"共 {sum(len(p['rows']) for p in self.page):,} 行", flush=True)

    def test_python(self):
        """页面给的 Python 原样运行，与页面结果逐值相同（超过 20,000 行时读 export 导出的文件，前 20,000 行相同）。"""
        for p, got in zip(self.page, self.ran):
            with self.subTest(case=p["label"]):
                self.assertNotIn("error", got, got.get("error"))
                self.assertTrue(got["printed"], "页面给的 Python 最后会打印结果")
                want = page_columns(p)
                if p["whole"]:
                    self.assertIn("eaqs_api.export(", p["python"])
                    info = got["export"]
                    self.assertEqual(info["rows"], p["total"])
                    head, rows = read_csv(self.exports / info["filename"])
                    self.assertEqual(head, p["columns"])
                    self.assertEqual(len(rows), p["total"])
                    cols = [list(c) for c in zip(*rows[:len(p["rows"])])]
                    bad = mismatches(p["columns"], p["kinds"], want, cols, csv_cell)
                else:
                    self.assertIn("eaqs_api.get_data(", p["python"])
                    frame = got["frame"]
                    self.assertEqual(frame["columns"], p["columns"])
                    self.assertEqual(frame["rows"], len(p["rows"]))
                    self.assertEqual((frame["total_rows"], frame["truncated"]), (p["total"], False))
                    cols = [[decode(v) for v in col] for col in frame["data"]]
                    bad = mismatches(p["columns"], p["kinds"], want, cols, frame_cell)
                self.assertEqual(bad, [], "\n".join(bad))

    def test_sql(self):
        """页面给的 SQL 用 eaqs_api.query(sql, limit=20000) 运行，与页面结果逐值相同（超过上限时不返回行，并说明）。"""
        ran = 0
        for p, got in zip(self.page, self.ran):
            with self.subTest(case=p["label"]):
                if p["sql"] is None:
                    # 只有分区辅助列（_p_ 开头）在结果里时写不出 SQL
                    self.assertTrue(any(c.startswith("_") for c in p["columns"]), "这个取法应该写得出 SQL")
                    continue
                self.assertTrue(p["sql"].startswith(f"-- 用 eaqs_api.query(sql, limit={LIMIT})"))
                res = got["sql"]
                self.assertNotIn("error", res, res.get("error"))
                if p["whole"]:
                    self.assertTrue(res["truncated"])
                    self.assertEqual(res["rows"], [])
                    self.assertIn("未返回任何行", res["message"])
                    continue
                self.assertEqual(res["columns"], p["columns"])
                self.assertEqual((res["total_rows"], res["truncated"]), (p["total"], False))
                self.assertEqual(len(res["rows"]), len(p["rows"]))
                rows = [[decode(v) for v in row] for row in res["rows"]]
                cols = [list(c) for c in zip(*rows)] if rows else [[] for _ in p["columns"]]
                bad = mismatches(p["columns"], p["kinds"], page_columns(p), cols, sql_cell)
                self.assertEqual(bad, [], "\n".join(bad))
                ran += 1
        self.assertGreaterEqual(ran, 18)

    def test_csv(self):
        """页面导出的 CSV 读回：列名、行数、每个格子与页面结果相同；文件名写明区间，截断的写明「前20000行」。"""
        for p in self.page:
            with self.subTest(case=p["label"]):
                raw = (self.pages / p["csv"]).read_bytes()
                self.assertTrue(raw.startswith(b"\xef\xbb\xbf"), "带 BOM，Excel 才认得是 UTF-8")
                head, rows = read_csv(self.pages / p["csv"])
                self.assertEqual(head, p["columns"])
                self.assertEqual(len(rows), len(p["rows"]))
                self.assertTrue(all(len(r) == len(head) for r in rows))
                cols = [list(c) for c in zip(*rows)] if rows else [[] for _ in head]
                bad = mismatches(p["columns"], p["kinds"], page_columns(p), cols, csv_cell)
                self.assertEqual(bad, [], "\n".join(bad))
                self.assertTrue(p["exportName"].startswith(p["id"] + "_") and p["exportName"].endswith(".csv"))
                self.assertEqual("_前20000行" in p["exportName"], p["truncated"])


if __name__ == "__main__":
    unittest.main()
