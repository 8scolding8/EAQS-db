"""站点数据（eaqs site build，eaqs_db/site.py）：逐字节可复现、与自带的一周库里存的相同、形态规则、
只写相对路径、样例与数据文件一致、旧文件会删。只读数据根，生成到临时目录。"""
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
HOME = HERE.parents[1]
DATA = Path(os.environ.get("EAQS_DB_DIR") or HOME / "data")

from eaqs_db.site import build, shape_of  # noqa: E402


def tree_bytes(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


class Build(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="site-build-"))
        cls.out = cls.tmp / "a"
        cls.summary = build(DATA, cls.out)
        cls.index = json.loads((cls.out / "index.json").read_text("utf-8"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def detail(self, api):
        return json.loads((self.out / "tables" / f"{api}.json").read_text("utf-8"))

    def test_reproducible(self):
        """同样的输入生成两次，逐字节相同（时间取自状态和运行记录，不取当前时间）。"""
        again = self.tmp / "b"
        build(DATA, again)
        self.assertEqual(tree_bytes(self.out), tree_bytes(again))

    def test_matches_bundled(self):
        """数据根里存的 _site/ 就是现在的程序生成的（发布或更新后没有漏生成）。"""
        stored = DATA / "_site"
        if not stored.is_dir():
            self.skipTest("数据根里还没有站点数据")
        self.assertEqual(tree_bytes(stored), tree_bytes(self.out))

    def test_every_table(self):
        import pyarrow.parquet as pq
        tables = pq.read_table(DATA / "catalog/tables.parquet").to_pylist()
        self.assertEqual([t["id"] for t in self.index["tables"]], [t["api"] for t in tables])
        for t in tables:
            d = self.detail(t["api"])
            self.assertEqual(d["id"], t["api"])
            has_sample = (self.out / "samples" / f"{t['api']}.json").is_file()
            self.assertEqual(has_sample, bool(t["rows"]), t["api"])
        counted = sum(n["count"] for n in self.index["tree"])
        self.assertEqual(counted, len(tables))
        self.assertEqual(self.index["summary"]["tables"], len(tables))

    def test_relative_paths_only(self):
        """生成物里没有盘符、家目录、反斜杠路径；文件路径都是数据根里的相对路径，且文件存在。"""
        # 盘符的写法与隐私扫描（ops/privacy.py）相同：前面是字母的不算（https:// 里的 s:/ 不是盘符）
        bad = re.compile(r"(?<![A-Za-z\\])[A-Za-z]:[\\/]|/home/|/Users/|\\\\")
        for rel, raw in tree_bytes(self.out).items():
            if rel.startswith("samples/"):
                continue  # 样例是来源数据的摘录，由隐私扫描按来源数据扫
            self.assertIsNone(bad.search(raw.decode("utf-8")), rel)
        for entry in self.index["tables"]:
            for f in self.detail(entry["id"])["files"]:
                self.assertFalse(f["path"].startswith("/") or ".." in f["path"].split("/"), f["path"])
                self.assertTrue((DATA / f["path"]).is_file(), f["path"])

    def test_shapes(self):
        """形态规则（我定，见 eaqs_db/site.py）在有代表性的表上。"""
        expect = {
            "daily": ("panel", "trade_date", "ts_code"), "margin": ("panel", "trade_date", "exchange_id"),
            "trade_cal": ("panel", "cal_date", "exchange"), "eastmoney.cn_bond_10y": ("series", "trade_date", None),
            "us_trltr": ("series", "date", None), "us_tycr": ("wide", "date", None), "shibor": ("wide", "date", None),
            "income_vip": ("report", "end_date", "ts_code"), "top10_holders": ("report", "end_date", "ts_code"),
            "dividend": ("event", "ann_date", "ts_code"), "eco_cal": ("event", "date", None),
            "broker_recommend": ("period", "month", "ts_code"), "cn_gdp": ("period", "quarter", None),
            "stock_basic": ("snapshot", None, "ts_code"), "ths_member": ("snapshot", None, "ts_code"),
            "hsgt_top10": ("panel", "_p_trade_date", "ts_code"),
        }
        for api, (kind, date, code) in expect.items():
            with self.subTest(api=api):
                s = self.detail(api)["shape"]
                self.assertEqual((s["kind"], s["date"]), (kind, date))
                if kind != "snapshot":
                    self.assertEqual(s["code"], code)
        self.assertEqual(self.detail("daily")["shape"]["chart"]["ohlc"], ["open", "high", "low", "close"])
        self.assertEqual(self.detail("cn_gdp")["shape"]["date_kind"], "quarter")
        self.assertEqual(self.detail("broker_recommend")["shape"]["date_kind"], "month")
        kinds = {e["kind"] for e in self.index["tables"]}
        self.assertEqual(kinds, {"panel", "series", "wide", "report", "event", "period", "snapshot"})

    def test_shape_rules_unit(self):
        f = lambda *names: [{"field": n, "type": "float" if n.startswith("v") else "str"} for n in names]  # noqa: E731
        self.assertEqual(shape_of({"mode": "snapshot", "key": "ts_code", "date": "list_date"},
                                  f("ts_code", "list_date"))["kind"], "snapshot")
        self.assertEqual(shape_of({"mode": "by_range", "key": "date", "date": "date", "freq": "日"},
                                  f("date", "v1", "v2"))["kind"], "series")
        self.assertEqual(shape_of({"mode": "by_range", "key": "date", "date": "date", "freq": "日"},
                                  f("date", "v1", "v2", "v3"))["kind"], "wide")
        self.assertEqual(shape_of({"mode": "by_day", "key": "x + d", "date": "d", "freq": "日"},
                                  f("x", "d", "v1"))["code"], None)  # 主键里的别的列不在代码列表里：没有代码控件

    def test_sample(self):
        """样例：daily 取最新一天的前 10 行，按代码排序；与数据文件里的值相同。"""
        import pyarrow.compute as pc
        import pyarrow.parquet as pq
        s = json.loads((self.out / "samples/daily.json").read_text("utf-8"))
        d = self.detail("daily")
        last = max(f["last"] for f in d["files"])
        t = pq.read_table(DATA / s["files"][0])
        t = t.filter(pc.equal(t["trade_date"], last))
        t = t.take(pc.sort_indices(t, sort_keys=[("ts_code", "ascending")])).slice(0, 10)
        self.assertEqual(s["columns"], t.column_names)
        want = [[r[c] for c in t.column_names] for r in t.to_pylist()]
        self.assertEqual(s["rows"], want)
        self.assertEqual(len(s["rows"]), 10)

    def test_stale_files_removed(self):
        out = self.tmp / "c"
        build(DATA, out)
        (out / "tables" / "gone.json").write_text("{}", "utf-8")
        (out / "samples" / "gone.json").write_text("{}", "utf-8")
        summary = build(DATA, out)
        self.assertEqual(summary["removed"], 2)
        self.assertFalse((out / "tables" / "gone.json").exists())

    def test_doc_links(self):
        """tushare 表的详情带官网文档链接（编号取自 sources/tushare_docs.json，190 张都有）；其他来源的没有。"""
        docs = json.loads((HOME / "sources/tushare_docs.json").read_text("utf-8"))["doc_id"]
        self.assertEqual(self.detail("daily")["doc"], "https://tushare.pro/document/2?doc_id=27")
        tushare = 0
        for entry in self.index["tables"]:
            d = self.detail(entry["id"])
            if entry["source_id"] == "tushare":
                tushare += 1
                self.assertIn(entry["id"], docs, entry["id"])
                self.assertEqual(d["doc"], f"https://tushare.pro/document/2?doc_id={docs[entry['id']]}")
            else:
                self.assertIsNone(d["doc"], entry["id"])
        self.assertEqual(tushare, 190)

    def test_why_and_backup(self):
        """目录行上的 why（提醒、失败的原因原文，与详情里的相同）和 backup（登记的备用源，「无」不写）。"""
        import pyarrow.parquet as pq
        catalog = {t["api"]: t for t in pq.read_table(DATA / "catalog/tables.parquet").to_pylist()}
        for entry in self.index["tables"]:
            with self.subTest(api=entry["id"]):
                reason = self.detail(entry["id"])["check"]["reason"]
                if entry["check"] in ("OK", "未下载") or not reason:
                    self.assertNotIn("why", entry)
                else:
                    self.assertEqual(entry["why"], reason)
                backup = catalog[entry["id"]].get("backup")
                if backup and backup != "无":
                    self.assertEqual(entry["backup"], backup)
                else:
                    self.assertNotIn("backup", entry)
        warned = [e for e in self.index["tables"] if e["check"] not in ("OK", "未下载")]
        self.assertTrue(warned and all(e.get("why") for e in warned), "提醒、失败的表都要写原因")

    def test_summary(self):
        s = self.index["summary"]
        self.assertEqual(s["with_data"], sum(1 for t in self.index["tables"] if t["rows"]))
        self.assertEqual(sum(s["levels"].values()), s["tables"])
        self.assertEqual(s["purity"]["tushare_foreign_rows"], 0)
        self.assertTrue(self.index["fields"]["daily"])
        self.assertIn(["close", "收盘价"], self.index["fields"]["daily"])


if __name__ == "__main__":
    sys.exit(unittest.main())
