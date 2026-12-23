"""「只要一部分行」的数（涨停股票只要涨停的，同一张表里还有跌停、炸板）：单张表那一页的「取一段」。

筛选和勾不勾那一列无关：去掉那一列、取的区间很长（超过一次两万行），表格、行数、CSV、Python、SQL、提示词都照样只有那一部分；
标准答案直接从数据文件算。小数按数值比（逐位对账在 test_reader）。要 Node；EAQS_REQUIRE_NODE=1 时没有就判失败。
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import pandas as pd

HERE = Path(__file__).resolve().parent
HOME = HERE.parents[1]
sys.path.insert(0, str(HERE))
import servers  # noqa: E402

DATA = Path(os.environ.get("EAQS_DB_DIR") or HOME / "data").resolve()
NODE = os.environ.get("EAQS_NODE") or shutil.which("node")
REQUIRE = os.environ.get("EAQS_REQUIRE_NODE") == "1"
RUN = r'''
import contextlib, io, json, sys
out = []
for code in json.load(open(sys.argv[1], encoding="utf-8")):
    ns = {}
    with contextlib.redirect_stdout(io.StringIO()):
        exec(compile(code, "<page>", "exec"), ns)
    df = ns["df"]
    out.append([list(df.columns), json.loads(df.to_json(orient="values", double_precision=15))])
json.dump(out, open(sys.argv[2], "w", encoding="utf-8"))
'''


def same(a, b):
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) <= 1e-9 * max(1.0, abs(a), abs(b))
    return a == b


@unittest.skipUnless(NODE or REQUIRE, "没有 Node")
class Part(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not NODE:
            raise AssertionError("EAQS_REQUIRE_NODE=1 但找不到 Node")
        cls.tmp = Path(tempfile.mkdtemp(prefix="part-")).resolve()
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        items = [i for i in json.loads((DATA / "_site/finder.json").read_text("utf-8"))["items"] if i.get("only")]
        cls.names = [i["name"] for i in items]
        cls.cases, cls.want = [], []
        for i in items:
            shape = json.loads((DATA / f"_site/tables/{i['table']}.json").read_text("utf-8"))["shape"]
            df = pd.concat([pd.read_parquet(p) for p in sorted((DATA / "raw/tushare" / i["table"]).rglob("*.parquet"))], ignore_index=True)
            first, last = df[shape["date"]].min(), df[shape["date"]].max()
            cols = list(i["only"])
            for more in ({"start": last}, {"start": last, "drop": cols}, {"start": first, "drop": cols}, {"start": last, "off": True}):
                part = df[df[shape["date"]] >= more["start"]]
                whole = len(part)
                for c, v in ({} if more.get("off") else i["only"]).items():
                    part = part[~part[c].isin(v["not"])] if isinstance(v, dict) else part[part[c] == v]
                cls.cases.append(dict(name=i["name"], id=i["table"], only=i["only"], end=last, **more))
                cls.want.append((whole, part.sort_values(shape["key"], kind="stable")))
        (cls.tmp / "in.json").write_text(json.dumps(cls.cases, ensure_ascii=False), "utf-8")
        with servers.eaqs(HOME / "site", DATA) as base:
            r = subprocess.run([NODE, str(HERE / "part.mjs"), base, str(cls.tmp / "in.json")], capture_output=True, text=True,
                               encoding="utf-8", timeout=300)
        if r.returncode:
            raise AssertionError(r.stderr[-2000:])
        cls.got = json.loads(r.stdout)

    def each(self):
        for c, (whole, want), g in zip(self.cases, self.want, self.got, strict=True):
            with self.subTest(name=c["name"], start=c["start"], drop=c.get("drop"), off=c.get("off")):
                yield c, whole, want, g

    def test_page_rows(self):
        """页面的行数、每一格、CSV 的行数都和数据文件里那一部分一样；去掉的列不在结果里。"""
        self.assertGreaterEqual(len(self.names), 8)
        for c, whole, want, g in self.each():
            self.assertEqual((g["total"], g["raw"], g["truncated"]), (len(want), whole, len(want) > 20000))
            self.assertEqual((g["rows"], g["lines"]), (min(len(want), 20000),) * 2)
            self.assertFalse(set(c.get("drop", [])) & set(g["columns"]))
            self.assertEqual(c["name"] in g["csv"], not c.get("off"))
            if not c.get("off"):
                self.assertLess(g["total"], whole, "这张表里本来还有别的行")
            head = json.loads(want[g["columns"]].head(20000).to_json(orient="values", double_precision=15))
            bad = [(n, a, b) for n, (a, b) in enumerate(zip(g["cells"], head)) if not all(map(same, a, b))]
            self.assertEqual(bad[:2], [])

    def test_code_says_it(self):
        """三种写法都带着筛选，没运行过的代码也带；不筛的时候一处都没有。"""
        for c, whole, want, g in self.each():
            for col, v in c["only"].items():
                first = v["not"][0] if isinstance(v, dict) else v
                no = isinstance(v, dict)
                kept = f"只留 {col} {'不' * no}是 {first}"   # 整份存成文件的，写在注释里
                code = f'~df["{col}"].isin(["{first}"' if no else f'df["{col}"] == "{first}"'
                for text, says in ((g["python"], kept if g["whole"] else code), (g["cold"], code),
                                   (g["sql"], f"IN ('{first}'"), (g["prompt"], f"只要 {col} {'不' * no}是 {first}")):
                    self.assertEqual(says in text, not c.get("off"), text)
            self.assertEqual(g["whole"], whole > 20000, "取数函数的上限按筛之前的行数算")
            self.assertEqual("eaqs_api.export(" in g["python"], whole > 20000)

    def test_python_runs(self):
        """页面给的 Python 原样跑，列、行数、每一格和页面一样（没超过两万行的）。"""
        todo = [(c, g) for c, g in zip(self.cases, self.got) if not g["whole"]]
        self.assertGreater(len(todo), 20)
        (self.tmp / "code.json").write_text(json.dumps([g["python"] for _, g in todo]), "utf-8")
        env = dict(os.environ, EAQS_DB_DIR=str(DATA), EAQS_DB_EXPORT_DIR=str(self.tmp / "exports"),
                   EAQS_DB_API_LOG_DIR=str(self.tmp / "logs"), PYTHONPATH=str(HOME), PYTHONUTF8="1")
        r = subprocess.run([sys.executable, "-c", RUN, "code.json", "out.json"], cwd=self.tmp, env=env, capture_output=True,
                           text=True, encoding="utf-8", timeout=300)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        for (c, g), (columns, rows) in zip(todo, json.loads((self.tmp / "out.json").read_text("utf-8")), strict=True):
            with self.subTest(name=c["name"], start=c["start"], drop=c.get("drop"), off=c.get("off")):
                self.assertEqual((columns, len(rows)), (g["columns"], g["total"]))
                self.assertEqual([(a, b) for a, b in zip(rows, g["cells"]) if not all(map(same, a, b))][:2], [])


if __name__ == "__main__":
    unittest.main()
