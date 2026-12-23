"""「全部股票」的取数代码（site/js/many-code.js）：生成的 Python 原样跑，结果和页面、和数据文件逐值相同。

1. Node（many_code.mjs）按每个条件生成代码。
2. 每段代码新开的 Python 里原样跑（工作目录里有 runtime/exports，和人用的时候一样）。改日期的几个，是把跑通的代码里
   那一处日期换掉再跑：改完还得对，这是写法本身要保证的。
3. 标准答案有两份，都不经过取数函数：最近一天的看 _site/market/<表>.json（页面左边那张表就是它）；
   所有日期的直接从数据文件算（truth）。行数、行序、列名、每一格都比，小数按位比，没有数的必须是空的。
没有 Node 或者站点数据里还没有 market/ 时跳过；EAQS_REQUIRE_NODE=1 时判失败。
设 EAQS_MANY_OUT=目录 时，把每段代码和提示词存一份。
"""
from concurrent.futures import ThreadPoolExecutor
import csv
import json
import os
from pathlib import Path
import pickle
import shutil
import subprocess
import sys
import tempfile
import unittest
from functools import lru_cache

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
HOME = HERE.parents[1]
DATA = Path(os.environ.get("EAQS_DB_DIR") or HOME / "data").resolve()
SITE = next((d for d in (DATA / "_site", HOME / "data/_site") if (d / "market").is_dir()), None)
NODE = os.environ.get("EAQS_NODE") or shutil.which("node")
REQUIRE = os.environ.get("EAQS_REQUIRE_NODE") == "1"
WORKERS = 6

DRIVER = r'''
import contextlib, io, json, os, pickle, sys, warnings
warnings.simplefilter("error", FutureWarning)
out = {}
for n, code in enumerate(json.load(open(sys.argv[1], encoding="utf-8"))):
    try:  # 几个 Python 一起跑，谁空谁领下一段
        os.close(os.open(f"../claim-{n}", os.O_CREAT | os.O_EXCL))
    except FileExistsError:
        continue
    ns, printed = {"__name__": "__main__"}, io.StringIO()
    try:
        with contextlib.redirect_stdout(printed):
            exec(compile(code, "<many-code>", "exec"), ns)
        out[n] = ns["df"], printed.getvalue()
    except Exception as exc:
        out[n] = f"{type(exc).__name__}: {exc}"
pickle.dump(out, open(sys.argv[2], "wb"))
'''


@lru_cache(maxsize=None)
def site(name):
    return json.loads((SITE / name).read_text("utf-8"))


def raw(table, columns=None):
    folder = DATA / "raw/tushare" / table
    return pd.concat([pd.read_parquet(p, columns=columns) for p in sorted(folder.glob("*.parquet"))], ignore_index=True)


def days(table):
    """这张表最近几期，从早到晚。"""
    return [d for d, _ in site(f"market/{table}.json")["days"]]


def cases():
    """[名字, 条件, 改日期]。日期都从站点数据里现取，数据更新了测试不用改。"""
    d, f = days("daily_basic"), days("income_vip")
    one, three, nine, quarter = (d[-1], d[-1]), (d[-3], d[-1]), (d[0], d[-1]), (f[-1], f[-1])
    pe, pb, up = ["daily_basic", "pe_ttm"], ["daily_basic", "pb"], ["daily", "pct_chg"]
    roe, sales, profit = ["fina_indicator_vip", "roe"], ["income_vip", "revenue"], ["income_vip", "n_income_attr_p"]
    sw = site("market/sw_daily.json")
    first = [c for c, t in zip(sw["codes"], sw["tags"]) if t == "一级行业"]
    three_codes = ["600519.SH", "000001.SZ", "300750.SZ"]
    words = site("words.json")
    out = []

    def add(name, when, columns, scope="stocks", edit=None, **more):
        table = columns[0][0]
        out.append(dict(name=name, scope=scope, start=when[0], end=when[1], columns=columns, edit=edit,
                        perDay=site(f"market/{table}.json")["rows"], **more))
        return out[-1]

    add("01_市盈率_一天", one, [pe])
    add("02_市盈率_三天", three, [pe])
    add("03_市盈率_九天", nine, [pe])
    add("04_市盈率加市净率", one, [pe, pb])
    add("05_市盈率加涨跌幅", one, [pe, up])
    add("06_市盈率加净资产收益率", one, [pe, pb, up, roe])
    add("07_利润表_一期", quarter, [sales, profit])
    add("08_利润表_两期", (f[-2], f[-1]), [sales, profit])
    add("09_市盈率_只要银行", one, [pe], industry="银行", shown=words["sw"].count("银行"))
    add("10_我贴的三只_九天", nine, [pe, up], "list", codes=three_codes)
    add("11_融资余额_去掉ETF", one, [["margin_detail", "rzye"]])
    add("12_基金净值", (days("fund_nav")[-1],) * 2, [["fund_nav", "unit_nav"]], "group")
    add("13_申万一级行业涨跌幅", one, [["sw_daily", "pct_change"]], "group", codes=first, tag="一级行业")
    add("14_市盈率_宽表_九天", nine, [pe], wide=True)
    add("15_市盈率加涨跌幅_九天", nine, [pe, up])
    add("16_营业收入加净资产收益率_两期", (f[-2], f[-1]), [sales, roe])
    add("17_净资产收益率加市盈率", quarter, [roe, pe])
    add("18_指数收盘", one, [["index_daily", "close"]], "group")
    add("19_人民币中间价", one, [["fx_midrate", "mid_rate"]], "group")
    add("20_期货收盘_只写代码", one, [["fut_daily", "close"]], "group", codes=site("market/fut_daily.json")["codes"][:20])
    add("21_ETF规模加收盘价", one, [["etf_share_size", "total_size"], ["fund_daily", "close"]], "group")
    add("22_涨停价_去掉B股", one, [["stk_limit", "up_limit"]])
    add("23_资金流_去掉退市和B股", one, [["moneyflow_dc", "net_amount"]])
    add("24_银行_宽表", three, [pe], industry="银行", wide=True)
    # 库里只有最近几天，把「最早一天」改早，逼它写成一年一段、一个月一段
    old = [dict(rows=1, first=f"{int(d[-1][:4]) - 3}0101", last=d[-1])]
    add("25_很多年_一年一段", (f"{int(d[-1][:4]) - 3}0101", d[-1]), [pe], meta=dict(files=old))
    add("26_基金很多年_一月一段", (f"{d[-1][:4]}0101", d[-1]), [["fund_nav", "unit_nav"]], "group",
        meta=dict(files=[dict(rows=1, first=f"{int(d[-1][:4]) - 1}0101", last=d[-1])]))
    away = dict(failover=dict(notice="tushare 自 2026-12-14 起不可用，2026-12-14 起为备用源 x.daily（临时）", **{"from": "20261214"}, standby="x.daily"))
    add("27_换源期间", three, [pe], meta=away)
    # 只换日期再跑
    add("改_一天换一天", one, [pe, up], edit=[(d[-1], d[-4])])
    add("改_三天换九天", three, [pe], edit=[(d[-3], d[0])])
    add("改_一期换一期", quarter, [sales], edit=[(f[-1], f[-2])])
    add("改_三只换长", three, [pe], "list", codes=three_codes, edit=[(d[-3], d[0])])
    return out


def label(case, table, field, at=""):
    item = next(i for i in site("finder.json")["items"] if (i["table"], i["field"]) == (table, field))
    name, unit = item["name"], item["unit"]
    if case["scope"] == "group" and field in ("close", "mid_rate") and item["all"].get("measure"):
        name = item["all"]["measure"]
        unit = next(x["unit"] for x in site(f"tables/{table}.json")["fields"] if x["field"] == field)
    note = "，".join(x for x in ("" if unit.startswith("随") else unit, at) if x)
    return f"{name}（{note}）" if note else name


NEWEST = ["f_ann_date", "ann_date", "update_flag"]


@lru_cache(maxsize=None)
def one_table(table, columns):
    """直接读数据文件；财报的表按 代码＋报告期 留最后公告的一版。"""
    shape = site(f"tables/{table}.json")["shape"]
    date = shape["date"]
    have = {x["field"] for x in site(f"tables/{table}.json")["fields"]}
    newest = [c for c in NEWEST if c in have] if shape["kind"] == "report" else []
    df = raw(table, list(dict.fromkeys([date, "ts_code", *columns, *newest])))
    if newest:
        # 不用代码里的写法：逐行比，没填的当成空字符串（最早）
        best = {}
        for i, key in enumerate(zip(df["ts_code"], df[date], *(df[c].fillna("").astype(str) for c in newest))):
            old = best.get(key[:2])
            if old is None or key[2:] >= old[0]:
                best[key[:2]] = (key[2:], i)
        df = df.loc[sorted(i for _, i in best.values())]
    return df.rename(columns={date: "日期", "ts_code": "代码"})[["日期", "代码", *columns]], shape["kind"] == "report"


def truth(case):
    """标准答案：只用数据文件和页面的名单算，不经过取数函数。"""
    swaps = dict(case["edit"] or [])
    start, end = (swaps.get(case[k], case[k]) for k in ("start", "end"))
    tables = {}
    for t, c in case["columns"]:
        tables.setdefault(t, []).append(c)
    df, lead_report, heads = None, None, {}
    for t, cols in tables.items():
        part, report = one_table(t, tuple(cols))
        at = ""
        if df is None:
            lead_report = report
            df = part[part["日期"].between(start, end)]
        elif report != lead_report:
            day = site(f"market/{t}.json")["day"]
            at = f"{day[:4]} 年三季报" if report and day.endswith("0930") else day if report else f"{day[:4]}-{day[4:6]}-{day[6:]}"
            part = part[part["日期"] == day].drop(columns="日期")
        heads.update({(t, c): label(case, t, c, at) for c in cols})
        part = part.rename(columns={c: heads[t, c] for c in cols})
        df = (df.rename(columns={c: heads[t, c] for c in cols}) if part is None or t == case["columns"][0][0]
              else df.merge(part, on=[c for c in ("日期", "代码") if c in part], how="left"))
    order = ["日期", "代码", "名称"]
    if case["scope"] == "group":
        m = site(f"market/{case['columns'][0][0]}.json")
        info = pd.DataFrame({"代码": m["codes"], "名称": m["names"], **({m["tag"]: m["tags"]} if m.get("tag") else {})})
        df = df.merge(info, on="代码", how="left")
        if case.get("codes"):
            df = df[df["代码"].isin(case["codes"])]
        order += [m["tag"]] if m.get("tag") else []
    else:
        words = site("words.json")
        info = pd.DataFrame({"代码": [s[0] for s in words["stocks"]], "名称": [s[1] for s in words["stocks"]], "申万一级行业": words["sw"]})
        df = df.merge(info, on="代码")
        if case.get("codes"):
            df = df[df["代码"].isin(case["codes"])]
        if case.get("industry"):
            df = df[df["申万一级行业"] == case["industry"]]
        order.append("申万一级行业")
    order += list(dict.fromkeys(heads[t, c] for t, c in case["columns"]))
    df = df.sort_values(["日期", "代码"], ignore_index=True)[order]
    if case.get("wide"):
        return df.pivot(index="日期", columns="代码", values=order[-1])
    return df


def differs(got, want):
    """一列里不一样的头几处。没有数、没有名字都算空；小数按位（-0 和 0 不同）。"""
    if len(got) != len(want):
        return [("行数", len(got), len(want))]
    if got.dtype == want.dtype == "float64":
        a, b = got.to_numpy(), want.to_numpy()
        bad = (a.view("int64") != b.view("int64")) & ~(np.isnan(a) & np.isnan(b))
        return [(int(n), a[n], b[n]) for n in np.flatnonzero(bad)[:5]]
    return [(n, a, b) for n, (a, b) in enumerate(zip(cells(got), cells(want))) if a != b][:5]


def cells(s):
    """一列 → 可以逐个比的值：没有数、没有名字都算 None，小数按位。"""
    return [None if v is None or v is pd.NA or v == "" or (isinstance(v, float) and v != v)
            else float(v).hex() if isinstance(v, (int, float)) else v for v in s.tolist()]


@unittest.skipUnless((NODE and SITE) or REQUIRE, "没有 Node 或站点数据里没有 market/")
class ManyCode(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (NODE and SITE):
            raise AssertionError("EAQS_REQUIRE_NODE=1 但找不到 Node，或站点数据里没有 market/（先 eaqs site build）")
        cls.tmp = Path(tempfile.mkdtemp(prefix="many-code-")).resolve()
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        cls.cases = cases()
        made = cls.node(cls.cases)
        cls.made, cls.groups, cls.tags = made["cases"], made["groups"], made["tags"]
        texts = []
        for c, m in zip(cls.cases, cls.made):
            if "error" in m:
                raise AssertionError(f"{c['name']}：{m['error']}")
            text = m["python"]
            for a, b in c["edit"] or []:
                if text.count(f'"{a}"') < 1:
                    raise AssertionError(f"{c['name']}：代码里没有 {a}")
                text = text.replace(f'"{a}"', f'"{b}"', 1)   # 只改最上面那一处，和人改的时候一样
            texts.append(text)
        if keep := os.environ.get("EAQS_MANY_OUT"):
            Path(keep).mkdir(parents=True, exist_ok=True)
            for c, m in zip(cls.cases, cls.made):
                if not c["edit"]:
                    (Path(keep) / f"{c['name']}.py").write_text(m["python"], "utf-8")
                    (Path(keep) / f"{c['name']}_提示词.txt").write_text(m["prompt"], "utf-8")
        (cls.tmp / "in.json").write_text(json.dumps(texts), "utf-8")
        ran = {}
        with ThreadPoolExecutor(WORKERS) as pool:
            jobs = [pool.submit(cls.run_python, n) for n in range(WORKERS)]
            cls.want = [truth(c) for c in cls.cases]   # 等的时候把标准答案算好
            for job in jobs:
                ran.update(job.result())
        cls.ran = [ran[n] for n in range(len(texts))]

    @classmethod
    def node(cls, specs):
        source = cls.tmp / "specs.json"
        source.write_text(json.dumps(specs, ensure_ascii=False), "utf-8")
        r = subprocess.run([NODE, str(HERE / "many_code.mjs"), str(SITE), str(source)], capture_output=True, text=True,
                           encoding="utf-8", timeout=120)
        if r.returncode:
            raise AssertionError(r.stderr[-2000:])
        return json.loads(r.stdout)

    @classmethod
    def run_python(cls, n):
        home = cls.tmp / f"run{n}"
        (home / "runtime/exports").mkdir(parents=True)
        env = dict(os.environ, EAQS_DB_DIR=str(DATA), EAQS_DB_EXPORT_DIR=str(home / "runtime/exports"),
                   EAQS_DB_API_LOG_DIR=str(home / "logs"), PYTHONPATH=str(HOME), PYTHONUTF8="1")
        r = subprocess.run([sys.executable, "-c", DRIVER, "../in.json", "out.pkl"], cwd=home, env=env, capture_output=True,
                           text=True, encoding="utf-8", timeout=600)
        if r.returncode:
            raise AssertionError(r.stderr[-2000:])
        return pickle.loads((home / "out.pkl").read_bytes())

    def each(self, check):
        for c, m, r, want in zip(self.cases, self.made, self.ran, self.want):
            with self.subTest(case=c["name"]):
                self.assertNotIsInstance(r, str, r)
                self.assertTrue(r[1].strip(), "最后会打印")
                check(c, m, r[0], want)


    def test_same_as_files(self):
        """每段代码跑出来的表，和直接从数据文件算的一样：列名、行数、行序、每一格。"""
        def check(c, m, df, want):
            self.assertGreater(len(want), 0)
            if c.get("wide"):
                self.assertEqual((df.index.name, df.columns.name), ("日期", "代码"))
                self.assertEqual(df.index.tolist(), want.index.tolist())
            columns = [x for x in df.columns if x != "_src"]
            self.assertEqual(columns, list(want.columns))
            self.assertEqual(len(df), len(want))
            for x in columns:
                got, right = df[x], want[x]
                if x in ("名称", "类型") and c["scope"] == "group":   # 页面的名单只有最近一天的；那天没有的，名称和类型没有标准答案
                    known = set(site(f"market/{c['columns'][0][0]}.json")["codes"])
                    keep = df["代码"].isin(known).to_numpy()
                    got, right = got[keep], right[keep]
                self.assertEqual(differs(got, right), [], x)
        self.each(check)

    def test_same_as_page(self):
        """只取最近一期的：和页面左边那张表（_site/market）逐个相同，页面上没有数的，代码里也没有。"""
        seen = []
        def check(c, m, df, want):
            t, _ = c["columns"][0]
            lead = site(f"market/{t}.json")
            if c["edit"] or c.get("wide") or not c["start"] == c["end"] == lead["day"]:
                return
            seen.append(c["name"])
            stock = [s[0] for s in site("words.json")["stocks"]]
            if not c.get("codes") and not c.get("industry"):
                self.assertEqual(len(df), lead["rows"])
            for (table, field), x in zip(c["columns"], df.columns[-len(c["columns"]):]):
                page = site(f"market/{table}.json")
                value = dict(zip(page.get("codes") or stock, page["cols"][field]))
                got = dict(zip(df["代码"], cells(df[x])))
                right = {k: None if value.get(k) is None else float(value[k]).hex() for k in got}
                self.assertEqual([(k, got[k], right[k]) for k in got if got[k] != right[k]][:5], [], x)
                if table == t and not c.get("codes") and not c.get("industry"):   # 页面上有数的，一个都没漏
                    self.assertEqual({k for k, v in value.items() if v is not None} - set(got), set())
        self.each(check)
        self.assertGreaterEqual(len(seen), 12)

    def test_how_and_rows(self):
        """用哪种取法、估计的行数。"""
        def check(c, m, df, want):
            name = c["name"]
            if c["edit"] or name[:2] in ("25", "26"):
                return
            how = "export" if name[:2] in ("03", "08", "12", "14", "15", "16") else "get_data"
            self.assertEqual(m["how"], how)
            if m["rows"] is not None:
                self.assertLess(abs(m["rows"] - len(df)), 0.02 * len(df) + 1, f"{m['rows']} 和 {len(df)}")
        self.each(check)
        made = {c["name"][:2]: m for c, m in zip(self.cases, self.made)}
        self.assertIn('freq="Y"', made["25"]["python"])
        self.assertIn('freq="M"', made["26"]["python"])

    def test_readable(self):
        """短；最后打印；提示词写了行数、没有让 AI 把几千行列出来。"""
        def check(c, m, df, want):
            lines = m["python"].splitlines()
            self.assertLessEqual(len(lines), 50)
            self.assertLessEqual(max(map(len, lines)), 150)
            self.assertEqual(lines[-1], "print(df)")
            if c["scope"] != "stocks" and m["rows"] <= 200:   # 几十行的，列成表格就行
                self.assertIn("列成表格", m["prompt"])
                return
            self.assertIn("export", m["prompt"])
            self.assertIn("不要把每一行都列在回答里", m["prompt"])
            if m["rows"] is not None:
                self.assertIn(f"{m['rows']:,} 行", m["prompt"])
        self.each(check)

    def test_failover(self):
        """换源期间：代码和提示词写明，每行带来源标记。"""
        n = next(i for i, c in enumerate(self.cases) if c["name"].startswith("27"))
        for text in (self.made[n]["python"], self.made[n]["prompt"]):
            self.assertIn("起为备用源 x.daily（临时）", text)
            self.assertIn("_src", text)
        self.assertEqual(set(self.ran[n][0]["_src"]), {"tushare/daily_basic"})

    def test_refuses(self):
        """不该给的直接说，不给一段会错的代码。"""
        pe, roe, d = ["daily_basic", "pe_ttm"], ["fina_indicator_vip", "roe"], days("daily_basic")
        base = dict(scope="stocks", start=d[0], end=d[-1], perDay=5000)
        got = self.node([dict(base, columns=[pe, roe]), dict(base, columns=[pe, ["daily_basic", "pb"]], wide=True),
                         dict(base, columns=[pe], scope="list", codes=[])])["cases"]
        self.assertEqual([g.get("error") for g in got],
                         ["每天的数和财报的数放在一起，只能取一天", "日期往下、股票往右时只能放一个数", "还没有代码"])

    def test_codes_stay_data(self):
        """贴进来的代码只当文字：里面带引号、换行也跑不出别的东西。"""
        bad = ['600519.SH', '000001.SZ', 'x"""\nopened = 1\n"""', "a' b", 'c"d', '300750.SZ']
        d = days("daily_basic")[-1]
        got = self.node([dict(scope="list", start=d, end=d, perDay=5000, columns=[["daily_basic", "pe_ttm"]], codes=bad)])["cases"][0]
        head = got["python"].split("day =")[0].split("import eaqs_api")[1]
        ns = {}
        exec(head, ns)
        self.assertEqual(ns["codes"], bad)
        self.assertNotIn("opened", ns)

    def test_lists_in_step(self):
        """名称、类别从哪来，和 config/site 里的两份清单一致。"""
        with open(HOME / "config/site/groups.csv", encoding="utf-8-sig", newline="") as f:
            want = {r["table"]: {k: v for k, v in (("names", r["names"]), ("tag", r["tag"]), ("label", r["tag_name"])) if v}
                    for r in csv.DictReader(f)}
        self.assertEqual(self.groups, want)
        used = {tuple(g["tag"].rsplit(".", 2)[::2]) for g in want.values() if g.get("tag")}
        with open(HOME / "config/site/values.csv", encoding="utf-8-sig", newline="") as f:
            rows = list(csv.reader(f))
        words = {}
        for table, field, value, name in (r[:4] for r in rows):
            if (table, field) in used:
                words.setdefault(table, {})[value] = name
        self.assertEqual(self.tags, words)


if __name__ == "__main__":
    unittest.main()
