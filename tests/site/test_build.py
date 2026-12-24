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
from unittest import mock

HERE = Path(__file__).resolve().parent
HOME = HERE.parents[1]
DATA = Path(os.environ.get("EAQS_DB_DIR") or HOME / "data")

from eaqs_db import files, finder  # noqa: E402
from eaqs_db.site import _entries, _issues, _named, _runs, _unsure, _window, _years, _zeros, build, shape_of  # noqa: E402


def tree_bytes(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def changed(old, new):
    """哪几个文件不同。不把两份几 MB 的内容交给 assertEqual 逐字比：不同的时候十几分钟才报出来，像卡死。"""
    return [k for k in sorted(old.keys() | new.keys()) if old.get(k) != new.get(k)]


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
        self.assertEqual(changed(tree_bytes(self.out), tree_bytes(again)), [])

    def test_matches_bundled(self):
        """数据根里存的 _site/ 就是现在的程序生成的（发布或更新后没有漏生成）。"""
        stored = DATA / "_site"
        if not stored.is_dir():
            self.skipTest("数据根里还没有站点数据")
        self.assertEqual(changed(tree_bytes(stored), tree_bytes(self.out)), [], "这几个文件和现在的程序生成的不一样，要重新生成站点数据")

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

    def test_daily_rows(self):
        """recent（最近 14 天每天几行）、years（每年几行）与数据文件自己数的相同，不是拿首尾两天连成的。"""
        import pyarrow.parquet as pq
        window = self.index["summary"]["window"]
        self.assertEqual((len(window), window[-1]), (14, self.index["summary"]["data_end"]))
        seen = 0
        for t in self.index["tables"]:
            if t["id"] not in ("daily", "st", "weekly", "dividend", "shibor", "trade_cal"):
                continue
            d = self.detail(t["id"])
            days = [str(v) for f in d["files"] for v in pq.read_table(DATA / f["path"], columns=[d["shape"]["date"]]).column(0).to_pylist()]
            self.assertEqual(t["recent"], [days.count(w) for w in window], t["id"])
            self.assertEqual(sum(n for _, n in t["years"]), t["rows"], t["id"])
            seen += 1
        self.assertGreater(seen, 3)

    def test_issue_rules(self):
        """原因归类（独立验收查出的几处）：合并过的摘要要换回逐条，不能拿条数当行数；中间缺的交易日和晚到分开；同一天分字段记几条取最大的。"""
        window = _window("20261221")
        zero = [dict(level="WARN", rule="取值范围", period=f"202612{d:02d}", reason="零价待核，不能当成交价，零价 9 行", field="open", n=9) for d in range(7, 19)]
        merged = [dict(level="WARN", rule="取值范围", period="20261207 至 20261218", reason="取值范围 共 12 条", field="open", n=12)]
        got = _issues(_entries({"issues": merged}, {"取值范围": zero}), window, "20261221")
        self.assertEqual([(i["kind"], i["n"], i["k"]) for i in got], [("零价", 108, 12)])
        self.assertEqual(got[0]["days"][0][0], "20261208")  # 逐日的只留最近 14 天
        gap = [dict(level="WARN", rule="交易日齐全", period="20261210", reason="没有行", n=None)]
        self.assertEqual(_issues(gap, window, "20261221")[0]["kind"], "缺交易日")
        self.assertEqual(_issues([dict(gap[0], period="20261221")], window, "20261218")[0]["kind"], "没到最后一天")
        twice = [dict(zero[0], field="open", n=3), dict(zero[0], field="close", n=5)]
        self.assertEqual([(i["n"], i["fields"]) for i in _issues(twice, window, "20261221")], [(5, ["open", "close"])])
        self.assertEqual(_zeros([dict(zero[0], level="OK", reason="E18 无成交，仅有参考价，零价 7 行", n=7), zero[1]]), 7)
        known = dict(zero[0], reason="E15 中信未披露的开高低和量均为零，共 26 行，不能当成交价", n=26)
        self.assertEqual(_issues([known], window, "20261221")[0]["kind"], "没披露")  # 原因已知的不说成「待核」
        self.assertEqual(_window(None), [])
        self.assertIsNone(_years([dict(rows=3, first="20251201", last="20260105")]))  # 跨年的文件数不出每年几行
        one = _unsure([], dict(freq="月", first_date="202611", last_date="202611"))
        self.assertEqual([u["rule"] for u in one], ["期数连续"])
        self.assertEqual(_unsure([], dict(freq="日", first_date="20261217", last_date="20261217")), [])

    def test_named_units(self):
        """名字、单位、说明用核过的（config/site/names.csv）；登记的原文留在 meaning。单位写库里现在的样子，不写换算以后的样子。"""
        f = {x["field"]: x for x in self.detail("ci_daily")["fields"]}
        self.assertEqual((f["amount"]["name"], f["amount"]["unit"]), ("成交额", "千元"))  # 登记写「万元」，和全 A 日线对过是千元
        f = {x["field"]: x for x in self.detail("fut_settle")["fields"]}
        self.assertEqual(f["long_margin_rate"]["unit"], "随行单位")  # 六家交易所两种写法，库里没有统一
        self.assertIn("0.07 就是 7%", f["long_margin_rate"]["note"])
        f = {x["field"]: x for x in self.detail("index_daily")["fields"]}
        self.assertEqual(f["pct_chg"]["unit"], "%")
        self.assertIn("南华", f["pct_chg"]["note"])
        self.assertEqual({x[2] for rows in self.index["fields"].values() for x in rows if not x[0].startswith("_")} & {"未注明", "待核"}, set())

    def test_text_has_no_unit(self):
        """没核到的字段照登记写；日期、代码、名称不写「未注明」；存成文字的数照写。"""
        f = lambda field, kind, meaning: dict(field=field, type=kind, meaning=meaning, unit="未注明")  # noqa: E731
        got = _named([f("a", "str", "股票代码"), f("b", "str", "今值"), f("c", "float", "收盘价")], None)
        self.assertEqual([x["unit"] for x in got], ["—", "未注明", "未注明"])

    def test_run_revisions(self):
        """每次更新改了几处旧数，和「来源改过旧数的表」同一个口径：加起来相等。"""
        self.assertEqual(sum(r["old"] for r in self.index["runs"]), sum(t.get("revised", 0) for t in self.index["tables"]))
        self.assertEqual([r["old"] for r in _runs(DATA, [{"utc": "2026-01-02"}, {"utc": "2026-01-05"}], ["2026-01-01", "2026-01-03", "2026-01-05", "2026-01-09"])], [1, 2])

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
        self.assertIn(["close", "收盘价", "元"], self.index["fields"]["daily"])


class Last(unittest.TestCase):
    def test_index_written_last(self):
        """首页的数算到一半出错：总目录不许先换成新的。"""
        saved = []
        with mock.patch.object(files, "save", lambda path, value: saved.append(Path(path).name)), \
                mock.patch.object(finder, "build", side_effect=RuntimeError("算到一半")):
            with self.assertRaisesRegex(RuntimeError, "算到一半"):
                build(DATA)
        self.assertTrue(saved)
        self.assertNotIn("index.json", saved)


if __name__ == "__main__":
    sys.exit(unittest.main())
