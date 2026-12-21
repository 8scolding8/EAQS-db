"""S2 来源规则（第二版计划第三节）：登记闸门、文件型来源、入库、来源纯度、换源、取数包读非 tushare 数据集。

全部用临时目录和临时登记表，不联网，不碰工作库。
"""
import io
import json
import os
from contextlib import redirect_stdout
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd
pd.set_option("compute.use_numexpr", False)
import pyarrow.parquet as pq

import sources
from sources import base as registry_base
from sources.localfile import FileSourceError, read as read_file
from eaqs_db.catalog import SPECS
from eaqs_db.files import load, sha
from eaqs_db.store import normalize, publish

REPO = Path(__file__).resolve().parents[2]
TEXT = (REPO / "sources/registry.toml").read_text("utf-8")
DAYS = ["20261207", "20261208", "20261209", "20261210", "20261211"]
CODES = ["000001.SZ", "000002.SZ", "600000.SH"]
OLD_COLUMNS = ["api", "name", "group", "availability", "source", "mode", "key", "date", "freq", "release", "lag",
               "hhmm", "start", "first_date", "last_date", "history", "rows", "fields", "business_fields", "files",
               "bytes", "updated_utc", "checked_utc", "primary", "backup", "seam", "evidence", "note"]

SUBSTITUTE = """
[datasets."{ident}"]
name = "测试序列"
role = "替代源"
visibility = "public"
group = "债券专题"
freq = "日"
tushare_api = "{tapi}"
why_not_tushare = "测试"
evidence = "测试"
decided_by = "测试"
review_on = "2027-01-01"
origin = "测试"
key = ["trade_date"]
date = "trade_date"
file = {{ paths = ["x/{part}.csv"], format = "csv" }}
fields = [
  {{ name = "trade_date", from = "日期", type = "str", convert = "date8", meaning = "交易日期", unit = "YYYYMMDD" }},
  {{ name = "value", from = "数值", type = "float", meaning = "数值", unit = "%" }},
]
"""

STANDBY = """
[sources.tencent]
name = "腾讯财经"

[datasets."tencent.daily"]
name = "A股日线（腾讯，备用）"
role = "备用源"
group = "股票数据 / 行情数据"
freq = "日"
tushare_api = "daily"
backs = "daily"
origin = "测试用的腾讯日线导出"
key = ["ts_code", "trade_date"]
date = "trade_date"
file = {{ paths = ["tencent/daily.csv"], format = "csv" }}
fields = [
  {{ name = "ts_code", from = "代码", type = "str", meaning = "代码", unit = "—" }},
  {{ name = "trade_date", from = "日期", type = "str", convert = "date8", meaning = "交易日期", unit = "YYYYMMDD" }},
  {{ name = "{price}", from = "收盘", type = "float", meaning = "收盘价", unit = "元" }},
  {{ name = "vol", from = "成交量", type = "float", meaning = "成交量", unit = "手" }},
]
"""

# 本机登记表（数据根里的 registry.local.toml）里的用户上传数据集，名称是中性的测试名
UPLOAD = """
[datasets."{ident}"]
name = "测试指数"
role = "用户上传"
visibility = "{visibility}"
group = "指数专题"
freq = "日"
tushare_api = "无"
tushare_note = "测试用的自编指数，tushare 没有"
origin = "测试文件"
key = ["ts_code", "trade_date"]
date = "trade_date"
fetched = "ingest"
file = {{ paths = ["user/demo_index/a.csv", "user/demo_index/b.csv"], format = "csv", encoding = "utf-8-sig" }}
fields = [
  {{ name = "ts_code", from = "代码", type = "str", meaning = "指数代码", unit = "—" }},
  {{ name = "close", from = "收盘", type = "float", meaning = "收盘点位", unit = "点" }},
  {{ name = "trade_date", from = "日期", type = "str", convert = "date8", meaning = "交易日期", unit = "YYYYMMDD" }},
]
"""


def write_registry(folder, extra):
    path = Path(folder) / "registry.toml"
    path.write_text(TEXT + "\n" + extra, encoding="utf-8")
    return path


def write_local(root, extra, head="version = 1\n"):
    path = Path(root) / sources.LOCAL
    path.write_text(head + extra, encoding="utf-8")
    return path


class Gate(unittest.TestCase):
    """七条里的第 1～3 条：登记闸门。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name

    def problems(self, extra):
        with self.assertRaises(sources.RegistryError) as caught:
            registry_base.load(write_registry(self.dir, extra))
        return "；".join(caught.exception.problems)

    def test_repository_registry_passes(self):
        # 仓库里那份单独就要通过（全新机器上没有本机登记表），而且只登记公开的数据集
        reg = sources.check()
        self.assertEqual(reg.summary(), dict(tushare=190, substitute=1, upload=0, standby=0))
        self.assertEqual(reg.local, frozenset())
        self.assertEqual({v["visibility"] for v in reg.datasets.values()}, {"public"})
        self.assertEqual(len(sources.available()), 249)
        self.assertTrue(set(SPECS) <= sources.available())

    def test_local_registry_merged(self):
        write_local(self.dir, UPLOAD.format(ident="user.demo_index", visibility="internal")
                    + "\n[sources.private]\nname = \"测试来源\"\n"
                    + UPLOAD.format(ident="private.demo_series", visibility="restricted"))
        reg = sources.check(root=self.dir)
        self.assertEqual(reg.summary(), dict(tushare=190, substitute=1, upload=2, standby=0))
        self.assertEqual(reg.local, {"user.demo_index", "private.demo_series"})
        self.assertEqual(reg.active(), ["eastmoney.cn_bond_10y", "private.demo_series", "user.demo_index"])
        self.assertEqual(reg.source_name("private"), "测试来源")
        # 登记内容与写在哪一份无关：挪到另一份，登记摘要不变（入库不用重做）
        moved = registry_base.load(write_registry(self.dir, UPLOAD.format(ident="user.demo_index",
                                                                         visibility="internal")))
        self.assertEqual(moved.get("user.demo_index")["spec_sha256"], reg.get("user.demo_index")["spec_sha256"])
        # 不给数据根就只读仓库里那份
        self.assertEqual(sources.check().active(), ["eastmoney.cn_bond_10y"])

    def test_local_registry_rules(self):
        def problems(extra, head="version = 1\n"):
            write_local(self.dir, extra, head)
            with self.assertRaises(sources.RegistryError) as caught:
                sources.check(root=self.dir)
            return "；".join(caught.exception.problems)
        # 公开的数据集不许登记在本机登记表
        self.assertIn("本机登记表只放 internal、restricted 的",
                      problems(UPLOAD.format(ident="user.demo_index", visibility="public")))
        # 已在仓库那份登记的数据集、来源不能再登记
        text = problems(SUBSTITUTE.format(ident="eastmoney.cn_bond_10y", tapi="无", part="cn_bond_10y")
                        .replace('visibility = "public"', 'visibility = "internal"'))
        self.assertIn("已在 sources/registry.toml 登记，一个数据集只登记一次", text)
        self.assertIn("来源 eastmoney 已在 sources/registry.toml 登记",
                      problems("[sources.eastmoney]\nname = \"东方财富\"\n"))
        # 规则 1 两份合起来算：同一名称的在用来源只能有一个
        text = problems(UPLOAD.format(ident="user.cn_bond_10y", visibility="internal"))
        self.assertIn("在用来源只能有一个", text)
        # 本机那份里的数据集同样过闸门，问题写明出自本机登记表
        text = problems(SUBSTITUTE.format(ident="eastmoney.shibor_copy", tapi="shibor", part="shibor_copy")
                        .replace('visibility = "public"', 'visibility = "internal"'))
        self.assertIn("本机登记表 registry.local.toml：eastmoney.shibor_copy：tushare 能取 shibor", text)
        self.assertIn("要写 version = 1", problems("", head=""))
        self.assertIn("读不了", problems("[datasets", head=""))

    def test_tushare_table_cannot_be_registered(self):
        extra = SUBSTITUTE.format(ident="daily", tapi="无", part="daily").replace('"daily"', "daily", 1)
        self.assertIn("tushare 的表不用登记", self.problems(extra))

    def test_tushare_table_with_other_source_rejected(self):
        text = self.problems(SUBSTITUTE.format(ident="eastmoney.daily", tapi="daily", part="daily"))
        self.assertIn("在用来源只能是 tushare，不许登记别的来源", text)
        self.assertIn("只能登记为备用源", text)

    def test_tushare_available_api_rejected(self):
        text = self.problems(SUBSTITUTE.format(ident="eastmoney.shibor_copy", tapi="shibor", part="shibor_copy"))
        self.assertIn("tushare 能取 shibor", text)

    def test_substitute_needs_four_items(self):
        extra = SUBSTITUTE.format(ident="eastmoney.series_x", tapi="无", part="series_x")
        extra = extra.replace('why_not_tushare = "测试"\n', "").replace('review_on = "2027-01-01"\n', "")
        text = self.problems(extra)
        self.assertIn("替代源必须写 why_not_tushare", text)
        self.assertIn("替代源必须写 review_on", text)

    def test_one_active_source_per_dataset(self):
        extra = "\n[sources.sina]\nname = \"新浪\"\n" + SUBSTITUTE.format(
            ident="sina.cn_bond_10y", tapi="无", part="cn_bond_10y")
        self.assertIn("在用来源只能有一个", self.problems(extra))

    def test_standby_fields_follow_contract(self):
        self.assertIn("不是 tushare daily 的字段", self.problems(STANDBY.format(price="last_price")))
        reg = registry_base.load(write_registry(self.dir, STANDBY.format(price="close")))
        self.assertEqual(reg.standby("daily"), ["tencent.daily"])
        self.assertEqual(reg.active(), sources.check().active())

    def test_E206_cli_stops_on_bad_registry(self):
        from eaqs_db.__main__ import main
        bad = sources.RegistryError(["测试：不合规"])
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, EAQS_DB_DIR=root), \
                patch.object(sources, "check", side_effect=bad):
            for argv in (["ingest", "--all"], ["update"], ["failover", "status"], ["sources"]):
                out = io.StringIO()
                with redirect_stdout(out):
                    self.assertEqual(main(argv), 4, argv)
                self.assertTrue(out.getvalue().strip().endswith("改好之前不更新、不入库、不换源"), argv)
                self.assertIn("EAQS HUMAN: E206", out.getvalue())


class LocalFile(unittest.TestCase):
    """文件型来源：日期统一成 8 位文本，数值不改，空行去掉，主键缺失或重复报错。"""

    def item(self, fields, key, date, fmt="csv", **file):
        return dict(id="eastmoney.t", source="eastmoney", part="t", fields=fields, key=key, date=date,
                    fetched="ingest", file=dict(paths=["a"], format=fmt, **file))

    def test_dates_numbers_and_blank_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.csv"
            path.write_text("日期,数值,月份\n2026-12-07,1.5,2026-10\n2026/12/8,0.1,2026-11-30\n,,\n20261209,,202612\n",
                            encoding="utf-8-sig")
            fields = [dict(name="trade_date", **{"from": "日期"}, type="str", convert="date8"),
                      dict(name="value", **{"from": "数值"}, type="float"),
                      dict(name="month", **{"from": "月份"}, type="str", convert="month6")]
            df, stats = read_file(self.item(fields, ["trade_date"], "trade_date"), [path], "2026-12-19T00:00:00.000+00:00")
        self.assertEqual(df.trade_date.tolist(), ["20261207", "20261208", "20261209"])
        self.assertEqual(df.month.tolist(), ["202610", "202611", "202612"])
        self.assertEqual(df.value.tolist()[:2], [1.5, 0.1])
        self.assertTrue(pd.isna(df.value.iloc[2]))
        self.assertEqual(df._src.unique().tolist(), ["eastmoney/t"])
        self.assertEqual(stats["blank_rows"], 1)
        self.assertEqual(list(df.columns), ["trade_date", "value", "month", "_src", "_fetched_utc"])

    def test_duplicate_key_and_time_of_day_rejected(self):
        fields = [dict(name="trade_date", **{"from": "日期"}, type="str", convert="date8"),
                  dict(name="value", **{"from": "数值"}, type="float")]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.csv"
            path.write_text("日期,数值\n2026-12-07,1\n20261207,2\n", encoding="utf-8")
            with self.assertRaisesRegex(FileSourceError, "重复"):
                read_file(self.item(fields, ["trade_date"], "trade_date"), [path], "x")
            path.write_text("日期,数值\n2026-12-07 15:00:00,1\n", encoding="utf-8")
            with self.assertRaisesRegex(FileSourceError, "不是日期"):
                read_file(self.item(fields, ["trade_date"], "trade_date"), [path], "x")


class Pipeline(unittest.TestCase):
    """入库 → 数据目录 → 校验 → 状态 → 取数；来源纯度；换源和恢复。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "db"
        self.root.mkdir()
        self.incoming = Path(tmp.name) / "incoming"
        env = patch.dict(os.environ, EAQS_DB_DIR=str(self.root), EAQS_DB_API_LOG_DIR="",
                         EAQS_DB_EXPORT_DIR=str(Path(tmp.name) / "exports"))
        env.start()
        self.addCleanup(env.stop)
        calendar = [dict(exchange="SSE", cal_date=d, is_open="1", pretrade_date=p)
                    for p, d in zip(["20261204", *DAYS], DAYS)]
        self.put("trade_cal", calendar)
        self.put("daily", self.prices(DAYS[:4]))

    def put(self, api, rows, update=False):
        # update=True 与每日更新一样合并进年分区；不带时整年分区重写（只在建库时用）
        s = SPECS[api]
        publish(self.root, s, normalize(s, pd.DataFrame(rows), {}, "2026-12-11T14:30:00+00:00"), update=update)

    @staticmethod
    def prices(days, bump=0.0):
        return [dict(ts_code=c, trade_date=d, open=10 + i, high=11 + i, low=9 + i, close=10.5 + i + bump,
                     vol=100.0 * (i + 1), amount=1000.0 * (i + 1)) for d in days for i, c in enumerate(CODES)]

    def bond_file(self):
        folder = self.incoming / "eastmoney"
        folder.mkdir(parents=True, exist_ok=True)
        frame = pd.DataFrame({"日期": ["2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10"],
                              "中国国债收益率10年": [1.84, 1.8312345678901234, None, 1.79],
                              "美国国债收益率10年": [4.1, 4.2, 4.3, 4.4],
                              "_fetched_utc": ["2026-12-10T08:00:00+00:00"] * 4})
        frame.to_parquet(folder / "bond_zh_us_rate.parquet", index=False)
        return frame

    def refresh(self):
        from eaqs_db.failover import refresh_all
        refresh_all(self.root)

    def test_ingest_catalog_checks_and_reads(self):
        import eaqs_api as api
        from eaqs_db.ingest import run
        frame = self.bond_file()
        self.refresh()
        before = pd.read_parquet(self.root / "catalog/tables.parquet")
        checks_before = load(self.root / "_log/checks.json")
        self.assertEqual(len(before), 190)
        reg = sources.check()
        done, errors = run(self.root, reg, ["eastmoney.cn_bond_10y"], self.incoming)
        self.assertEqual(errors, [])
        self.assertEqual((done[0]["state"], done[0]["rows"]), ("written", 3))
        part = self.root / "raw/eastmoney/cn_bond_10y/cn_bond_10y_2026.parquet"
        kept = self.root / "files/eastmoney/cn_bond_10y/bond_zh_us_rate.parquet"
        self.assertEqual(sha(kept), sha(self.incoming / "eastmoney/bond_zh_us_rate.parquet"))
        receipt = (self.root / "_log/ingest/eastmoney.cn_bond_10y.json").read_text("utf-8")
        self.assertNotIn(str(self.incoming), receipt)
        self.assertNotIn(str(self.root), receipt)
        # 入库的值与原文件逐值相同（日期改成 8 位文本，空值行按登记去掉）
        stored = pq.read_table(part).to_pandas()
        source = frame.dropna(subset=["中国国债收益率10年"])
        self.assertEqual(stored.trade_date.tolist(), [d.replace("-", "") for d in source["日期"]])
        self.assertEqual(stored.yield_10y.tolist(), source["中国国债收益率10年"].tolist())
        self.assertEqual(stored._src.unique().tolist(), ["eastmoney/cn_bond_10y"])
        # 数据目录：tushare 各行原 28 列不变，新数据集排在后面并标明来源
        after = pd.read_parquet(self.root / "catalog/tables.parquet")
        self.assertEqual(len(after), 191)
        pd.testing.assert_frame_equal(after[OLD_COLUMNS].iloc[:190], before[OLD_COLUMNS])
        row = after.set_index("api").loc["eastmoney.cn_bond_10y"]
        self.assertEqual((row.role, row.source_id, row.tushare_api, row.review_on, row.visibility),
                         ("替代源", "eastmoney", "yc_cb", "2027-06-30", "public"))
        self.assertEqual(row.primary, "eastmoney/cn_bond_10y")
        self.assertEqual(json.loads(row.original_files)[0]["name"], "bond_zh_us_rate.parquet")
        fields = pd.read_parquet(self.root / "catalog/fields.parquet")
        mine = fields[fields.api == "eastmoney.cn_bond_10y"].set_index("field")
        self.assertEqual(mine.loc["yield_10y", "source_field"], "中国国债收益率10年")
        # 校验：tushare 各表的结果不变；新数据集有一条；纯度为 0
        checks = load(self.root / "_log/checks.json")
        self.assertEqual({k: checks[k] for k in SPECS}, checks_before)
        self.assertIn(checks["eastmoney.cn_bond_10y"]["level"], ("OK", "WARN"))
        purity = load(self.root / "_log/check-run.json")["purity"]
        self.assertEqual((purity["tushare_foreign_rows"], purity["foreign_rows"], purity["unregistered"]), (0, 0, []))
        status = load(self.root / "_status/status.json")
        self.assertEqual(status["purity"]["tushare_foreign_rows"], 0)
        self.assertIn("eastmoney.cn_bond_10y", [t["api"] for t in status["tables"]])
        # 重复入库：没变化就跳过；强制重写逐字节相同
        self.assertEqual(run(self.root, reg, ["eastmoney.cn_bond_10y"])[0][0]["state"], "unchanged")
        digest = sha(part)
        self.assertEqual(run(self.root, reg, ["eastmoney.cn_bond_10y"], force=True)[0][0]["state"], "written")
        self.assertEqual(sha(part), digest)
        # 取数包：编号写成「来源.名称」，SQL 写 来源.名称
        got = api.get_data("eastmoney.cn_bond_10y")
        self.assertEqual([r["yield_10y"] for r in got["rows"]], source["中国国债收益率10年"].tolist())
        n = api.query("SELECT count(*) AS n FROM eastmoney.cn_bond_10y")["rows"][0]["n"]
        self.assertEqual(n, 3)
        listing = {r["api"]: r for r in api.list_tables()["rows"]}
        self.assertEqual(listing["eastmoney.cn_bond_10y"]["role"], "替代源")
        self.assertEqual(listing["daily"]["role"], "主源")
        self.assertEqual(api.data_status()["purity"]["tushare_foreign_rows"], 0)

    def test_upload_keeps_first_receipt_time(self):
        import eaqs_api as api
        from eaqs_db.ingest import run
        # 用户上传登记在数据根的本机登记表里：入库、数据目录、校验、取数都按合并后的登记
        write_local(self.root, UPLOAD.format(ident="user.demo_index", visibility="internal"))
        folder = self.incoming / "user/demo_index"
        folder.mkdir(parents=True)
        (folder / "a.csv").write_text("代码,收盘,日期\nDEMO1,100.5,2026-12-08\n", encoding="utf-8-sig")
        (folder / "b.csv").write_text("代码,收盘,日期\nDEMO2,200.25,2026-12-08\n", encoding="utf-8-sig")
        reg = sources.check(root=self.root)
        run(self.root, reg, ["user.demo_index"], self.incoming)
        part = self.root / "raw/user/demo_index/demo_index_2026.parquet"
        first = pq.read_table(part).to_pandas()
        run(self.root, reg, ["user.demo_index"], force=True)
        again = pq.read_table(part).to_pandas()
        pd.testing.assert_frame_equal(first, again)
        self.assertEqual(again.close.tolist(), [100.5, 200.25])
        row = pd.read_parquet(self.root / "catalog/tables.parquet").set_index("api").loc["user.demo_index"]
        self.assertEqual((row.role, row.visibility, row.evidence), ("用户上传", "internal", "本机登记表 registry.local.toml"))
        checks = load(self.root / "_log/checks.json")
        self.assertEqual(checks["user.demo_index"]["level"], "OK")
        purity = load(self.root / "_log/check-run.json")["purity"]
        self.assertEqual((purity["foreign_rows"], purity["unregistered"]), (0, []))
        got = api.query('SELECT ts_code, close FROM "user".demo_index ORDER BY ts_code')["rows"]
        self.assertEqual(got, [dict(ts_code="DEMO1", close=100.5), dict(ts_code="DEMO2", close=200.25)])
        # user 在 DuckDB 2.0.1 里不是保留字，不加引号也一样
        self.assertEqual(api.query("SELECT ts_code, close FROM user.demo_index ORDER BY ts_code")["rows"], got)

    def test_E205_purity_failures(self):
        from eaqs_db.overview import manifest, status
        from eaqs_db.checks import check
        target = next((self.root / "raw/tushare/daily").glob("*.parquet"))
        frame = pd.read_parquet(target)
        frame["_src"] = frame["_src"].astype("string")
        frame.loc[0, "_src"] = "tencent/daily"
        frame.to_parquet(target, index=False)
        manifest(self.root)
        results = check(self.root, "20261211")
        self.assertEqual(results["daily"]["level"], "FAIL")
        self.assertIn("来源纯度", [i["rule"] for i in results["daily"]["issues"]])
        purity = load(self.root / "_log/check-run.json")["purity"]
        self.assertEqual((purity["tushare_foreign_rows"], purity["tushare"]), (1, {"daily": 1}))
        self.assertEqual(status(self.root)["purity"]["tushare_foreign_rows"], 1)
        stray = self.root / "raw/foo/bar"
        stray.mkdir(parents=True)
        pd.DataFrame({"x": [1]}).to_parquet(stray / "bar_2026.parquet")
        pd.DataFrame({"x": [1]}).to_parquet(self.root / "raw/loose.parquet")
        manifest(self.root)
        check(self.root, "20261211")
        purity = load(self.root / "_log/check-run.json")["purity"]
        self.assertEqual(purity["unregistered"], ["raw/foo/bar"])
        self.assertEqual(purity["stray"], ["raw/loose.parquet"])

    def test_failover_open_read_close(self):
        import eaqs_api as api
        from eaqs_db.failover import FailoverError, close_switch, open_switch, state
        from eaqs_db.ingest import run
        from eaqs_db.overview import manifest
        reg = registry_base.load(write_registry(self.incoming.parent, STANDBY.format(price="close")))
        folder = self.incoming / "tencent"
        folder.mkdir(parents=True)
        rows = ["代码,日期,收盘,成交量"] + [f"{c},{d},{10.5 + i + 0.01},{100.0 * (i + 1)}"
                                       for d in DAYS[2:] for i, c in enumerate(CODES)]
        (folder / "daily.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
        with patch.object(sources, "load", return_value=reg), patch.object(sources, "check", return_value=reg):
            done, errors = run(self.root, reg, ["tencent.daily"], self.incoming)
            self.assertEqual((errors, done[0]["rows"]), ([], 9))
            self.assertTrue((self.root / "standby/tencent/daily/daily_2026.parquet").is_file())
            # 没有批准：tushare 缺的那天就是缺，不会自动用备用源补
            plain = api.get_data("daily")
            self.assertEqual(plain["total_rows"], 12)
            self.assertNotIn(DAYS[4], {r["trade_date"] for r in plain["rows"]})
            self.assertNotIn("_src", plain["columns"])
            catalog = pd.read_parquet(self.root / "catalog/tables.parquet")
            self.assertNotIn("tencent.daily", catalog.api.tolist())
            with self.assertRaisesRegex(FailoverError, "没有在来源登记表登记"):
                open_switch(self.root, reg, "daily", "sina", DAYS[4], "测试", "测试人")
            out = open_switch(self.root, reg, "daily", "tencent", DAYS[4], "tushare 当天没出数", "测试人")
            self.assertEqual(out["standby_days"], 1)
            self.refresh()
            row = pd.read_parquet(self.root / "catalog/tables.parquet").set_index("api").loc["daily"]
            self.assertEqual((row.seam, row.failover_to), (DAYS[4], "tencent.daily"))
            checks = load(self.root / "_log/checks.json")
            self.assertIn("换源中", [i["rule"] for i in checks["daily"]["issues"]])
            detail = api.describe_table("daily")
            self.assertIn("备用源 tencent.daily（临时）", detail["notice"])
            # 看板：换源后站点数据马上跟着变（refresh_all 重建），提示与取数函数、MCP 逐字相同（S9 换源演练查出两处）
            site = load(self.root / "_site/tables/daily.json")
            self.assertEqual((site["failover"]["notice"], site["failover"]["from"]), (detail["notice"], DAYS[4]))
            index = load(self.root / "_site/index.json")
            self.assertEqual(index["summary"]["failover"], [detail["notice"]])
            self.assertEqual([t["id"] for t in index["tables"] if t["failover"]], ["daily"])
            # 「来源一览」页的备用源（不进数据目录）：登记、入库了的列出来，换源中
            self.assertEqual([(b["id"], b["backs"], b["state"], b["rows"]) for b in index["summary"]["standby"]],
                             [("tencent.daily", "daily", "换源中", 9)])
            got = api.get_data("daily")
            self.assertEqual(got["total_rows"], 15)
            self.assertIn("备用源", got["notice"])
            sources_by_day = {(r["trade_date"], r["_src"]) for r in got["rows"]}
            self.assertEqual({s for d, s in sources_by_day if d < DAYS[4]}, {"tushare/daily"})
            self.assertEqual({s for d, s in sources_by_day if d == DAYS[4]}, {"tencent/daily"})
            sql = api.query("SELECT _src, count(*) AS n FROM tushare.daily GROUP BY 1 ORDER BY 1")
            self.assertEqual(sql["rows"], [dict(_src="tencent/daily", n=3), dict(_src="tushare/daily", n=12)])
            self.assertIn("备用源", sql["notice"])
            # 看板给的 Python 写法换源期间带 fields=[…, "_src"]（tests/site/test_failover_page.py）：取数函数认这一列
            picked = api.get_data("daily", fields=["trade_date", "ts_code", "close", "_src"])
            self.assertEqual(picked["columns"], ["trade_date", "ts_code", "close", "_src"])
            self.assertEqual({r["_src"] for r in picked["rows"] if r["trade_date"] == DAYS[4]}, {"tencent/daily"})
            # 恢复：tushare 没补回来就停下，并给出补取命令
            with self.assertRaises(FailoverError) as caught:
                close_switch(self.root, "daily", "测试人")
            self.assertEqual(caught.exception.next, f"update --apis daily --start {DAYS[4]}")
            self.put("daily", self.prices(DAYS[4:]), update=True)
            manifest(self.root)
            summary = close_switch(self.root, "daily", "测试人")
            self.assertEqual((summary["matched_keys"], summary["only_tushare"], summary["only_standby"]), (3, 0, 0))
            self.assertEqual(summary["fields"]["close"]["differ"], 3)
            self.assertAlmostEqual(summary["fields"]["close"]["max_abs_diff"], 0.01, places=9)
            self.assertEqual(summary["fields"]["vol"]["equal"], 3)
            self.assertTrue((self.root / summary["csv"]).is_file())
            self.assertEqual(state(self.root), {})
            history = (self.root / "_log/failover-history.jsonl").read_text("utf-8").splitlines()
            self.assertEqual([json.loads(x)["event"] for x in history], ["open", "close"])
            self.refresh()
            self.assertIsNone(load(self.root / "_site/tables/daily.json")["failover"])
            self.assertEqual(load(self.root / "_site/index.json")["summary"]["failover"], [])
            self.assertEqual([b["state"] for b in load(self.root / "_site/index.json")["summary"]["standby"]], ["待命"])
            back = api.get_data("daily")
            self.assertEqual(back["total_rows"], 15)
            self.assertNotIn("_src", back["columns"])
            self.assertNotIn("notice", back)
            self.assertTrue((self.root / "standby/tencent/daily/daily_2026.parquet").is_file())
