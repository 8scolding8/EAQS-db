"""每张表的行踪（eaqs_db/track.py）：先用自带的一周真数据逐条对，再用手造的小记录测刁钻情况。只读数据根，手造的写到临时目录。"""
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
HOME = HERE.parents[1]
DATA = Path(os.environ.get("EAQS_DB_DIR") or HOME / "data")

import pyarrow as pa  # noqa: E402
import pyarrow.parquet as pq  # noqa: E402

from eaqs_db.site import _entries, _issues, build  # noqa: E402
from eaqs_db.track import NAMES, Tracker, when  # noqa: E402

STAMP = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")


def read(path):
    return json.loads(path.read_text("utf-8"))


class Real(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.meta = {t["api"]: t for t in pq.read_table(DATA / "catalog/tables.parquet").to_pylist()}
        cls.checks = read(DATA / "_log/checks.json")
        details = read(DATA / "_log/check-details.json")
        files = {}
        for m in pq.read_table(DATA / "_manifest/manifest.parquet").to_pylist():
            files.setdefault(m["api"], []).append(m)
        cls.tracker = Tracker(DATA)
        cls.entry, cls.track = {}, {}
        for api, meta in cls.meta.items():
            found = _entries(cls.checks[api], details.get(api))
            cls.entry[api], cls.track[api] = cls.tracker.table(api, meta, files.get(api, []), cls.checks[api], found, _issues(found, []))

    def result(self, api, name):
        return next(c for c in self.track[api]["checks"] if c["name"] == name)

    def test_income(self):
        """利润表：12-18 那轮没轮到，上次真的去取是 12-17，不是整轮更新的 12-18 02:45。"""
        e = self.entry["income_vip"]
        self.assertEqual((e["asked"], e["changed"]), ("2026-12-17T12:00:00Z",) * 2)
        self.assertEqual(e["moved"], dict(add=40871, edit=0, drop=0))
        self.assertIn("12-18 那轮没轮到它", e["skip"])
        self.assertEqual((e["due"], e["late"]), ("2026Q3", False))
        self.assertEqual(sum(v["add"] for v in self.track["income_vip"]["visits"]), self.meta["income_vip"]["rows"])

    def test_gdp(self):
        """GDP：12-18 的回执写 done，但一次都没调用来源，不算去取过。"""
        receipt = read(DATA / "_log/updates/1797561921205095100/cn_gdp.json")
        self.assertEqual((receipt["state"], receipt["units"]), ("done", {}))
        e = self.entry["cn_gdp"]
        self.assertEqual((e["asked"], e["changed"]), ("2026-12-17T11:57:42Z", "2026-12-17T08:02:50Z"))
        self.assertEqual(e["moved"], dict(add=0, edit=0, drop=0))
        self.assertIn("没有新的一期要取", e["skip"])
        self.assertEqual(self.result("cn_gdp", "中间有没有缺哪个季度")["result"], "unsure")

    def test_daily(self):
        """日线：12-18 去取了、一个数都没变，所以「有变化」停在 12-17。"""
        e = self.entry["daily"]
        self.assertEqual((e["asked"], e["changed"]), ("2026-12-18T02:45:44Z", "2026-12-17T11:53:56Z"))
        self.assertEqual((e["moved"], e["due"], e["late"], e["skip"]), (dict(add=0, edit=0, drop=0), "20261217", False, ""))
        day = pq.read_table(DATA / "raw/tushare/daily/daily_2026.parquet", columns=["trade_date"]).column(0).to_pylist()
        self.assertEqual(self.track["daily"]["visits"][1]["add"], day.count("20261217"))  # 那次新增的正好是 12-17 全天
        self.assertIsNone(self.track["daily"]["visits"][2]["add"])  # 老回执没记、也推不准的写 null

    def test_bond(self):
        """10 年国债：12-10 采的，12-19 才入库，两个时间都在；采集时间原来只到日，不补时分。"""
        e = self.entry["eastmoney.cn_bond_10y"]
        self.assertEqual((e["asked"], e["changed"], e["via"], e["late"]), ("2026-12-10", "2026-12-19T08:58:05Z", "文件入库", True))
        self.assertEqual(self.track["eastmoney.cn_bond_10y"]["visits"],
                         [dict(utc="2026-12-10", got="取到了", add=6228, edit=0, drop=0, stored="2026-12-19T08:58:05Z")])
        self.assertEqual(self.result("eastmoney.cn_bond_10y", "到没到最新一天")["result"], "bad")

    def test_stock_list(self):
        e = self.entry["stock_basic"]
        self.assertEqual((e["asked"], e["changed"]), ("2026-12-17T11:44:40Z",) * 2)
        self.assertEqual((e["moved"], e["due"], e["late"]), (dict(add=0, edit=8, drop=0), None, False))
        self.assertIn("一周取一次", e["skip"])
        self.assertEqual(self.result("stock_basic", "数合不合理")["result"], "na")

    def test_no_data(self):
        """没去取过的，和去取过、来源是空的，不是一回事。"""
        e = self.entry["stk_rewards"]
        self.assertEqual((e["asked"], e["changed"], e["moved"], e["via"]), (None, None, None, ""))
        self.assertEqual(self.track["stk_rewards"], dict(visits=[], checks=[]))
        e = self.entry["cn_cpi"]
        self.assertEqual((e["asked"], e["changed"], e["moved"]), ("2026-12-17T07:00:26Z", None, dict(add=0, edit=0, drop=0)))
        self.assertEqual(self.track["cn_cpi"]["visits"][0]["got"], "来源是空的")

    def test_asked_all(self):
        """191 张表：最近去取的时间，和直接从回执里把真调用过的单位全翻一遍取最晚的相同。"""
        self.assertEqual(len(self.entry), 191)
        for api, e in self.entry.items():
            if e["via"] == "文件入库":
                continue
            paths = [DATA / "_log/backfill" / f"{api}.json", *(DATA / "_log/updates").glob(f"*/{api}.json")]
            times = [u["utc"] for p in paths if p.is_file() for u in read(p)["units"].values() if u["calls"]]
            self.assertEqual(e["asked"], when(max(times, default=None)), api)

    def test_changed_all(self):
        """有数的表都有变化时间；变化不会比最后一次写进来的行还早。只改了「计算截至日」的三张表除外。"""
        clock = {"stk_weekly_monthly", "stk_week_month_adj", "fut_weekly_monthly"}
        for api, e in self.entry.items():
            self.assertEqual(bool(self.meta[api]["rows"]), e["changed"] is not None, api)
            if e["changed"] and e["via"] == "来源" and api not in clock:
                self.assertGreaterEqual(e["changed"][:16], when(self.meta[api]["updated_utc"])[:16], api)

    def test_last_round(self):
        """最近一轮去取了的，变化数和那轮报告逐张相同；没去取的都写了原因。"""
        report = max((read(p) for p in (DATA / "_log/reports").glob("*.json")), key=lambda r: r["utc"])
        took = {a for a, t in report["tables"].items() if t["calls"]}
        for api, e in self.entry.items():
            self.assertEqual(e["skip"] == "", api in took, api)
            if api in took:
                t = report["tables"][api]
                self.assertEqual(e["moved"], dict(add=t["added"], edit=t["changed"], drop=t["withdrawn"]), api)

    def test_late(self):
        """该到没到的正好 3 张，和自己拿末日比出来的一样。"""
        late = {a for a, e in self.entry.items() if e["late"]}
        self.assertEqual(late, {"margin_coll", "wz_index", "eastmoney.cn_bond_10y"})

        def key(text):  # 都换成能比先后的：报告期末 20260930 和 2026Q3 是同一期
            return text if "Q" not in text else f"{text[:4]}{int(text[5]) * 3:02}"
        for api, e in self.entry.items():
            if e["due"]:
                due, last = key(e["due"]), key(self.meta[api]["last_date"])
                self.assertEqual(last[:len(due)] < due, e["late"], api)

    def test_checks(self):
        """有提醒的表一定有没过的项，通过的一定没有；名字都是大白话，没露出程序里的规则名。"""
        for api, t in self.track.items():
            self.assertEqual(self.checks[api]["level"] in ("WARN", "FAIL"), any(c["result"] == "bad" for c in t["checks"]), api)
            names = [c["name"] for c in t["checks"]]
            self.assertEqual(len(names), len(set(names)), api)
            self.assertFalse(set(names) & set(NAMES), api)
            for c in t["checks"]:
                self.assertIn(c["result"], ("ok", "bad", "unsure", "na"))
                self.assertTrue(c["say"] or c["result"] == "ok", (api, c))

    def test_format(self):
        for api, e in self.entry.items():
            for t in (e["asked"], e["changed"], *(v["utc"] for v in self.track[api]["visits"])):
                self.assertTrue(t is None or STAMP.fullmatch(t) or api == "eastmoney.cn_bond_10y", (api, t))
            self.assertLessEqual(len(self.track[api]["visits"]), 8)


class Made(unittest.TestCase):
    """手造的记录。表名借用真的，规则照登记的走。"""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="track-"))
        self.addCleanup(shutil.rmtree, self.root, True)

    def put(self, rel, obj):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(obj, ensure_ascii=False), "utf-8")

    def receipt(self, tag, day, units, *, api="daily", state="done", rows=None, **stats):
        """units：[(状态, 时分, 调用次数)]；rows 给了就记成写完以后的总行数。"""
        full = dict(stats, rows=rows, files=1) if rows is not None else stats
        self.put(f"_log/{tag}/{api}.json", dict(
            api=api, state=state, started_utc=f"2026-01-{day}T00:00:00.000+00:00", finished_utc=f"2026-01-{day}T23:00:00.000+00:00",
            units={str(i): dict(state=s, utc=f"2026-01-{day}T{t}:09.999+00:00", calls=n) for i, (s, t, n) in enumerate(units)},
            stats=full, published=["daily_2026.parquet"], **({"tier": "每日回看"} if tag > "updates/5" else {})))

    def rows(self, stamps):
        """数据文件：每行的采集时间。"""
        path = self.root / "raw/tushare/daily/daily_2026.parquet"
        path.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(pa.table({"_fetched_utc": pa.array(stamps, pa.string())}), path)
        return [dict(path="raw/tushare/daily/daily_2026.parquet", rows=len(stamps))]

    def revisions(self, *rows):
        names = ("api", "utc", "kind", "key", "field")
        (self.root / "_log").mkdir(exist_ok=True)
        pq.write_table(pa.table({n: [r[i] for r in rows] for i, n in enumerate(names)}), self.root / "_log/revisions.parquet")

    def run_one(self, api="daily", files=(), check=None, **meta):
        return Tracker(self.root).table(api, dict(dict(rows=1, freq="日", date="trade_date"), **meta), list(files), check or {}, (check or {}).get("issues", []), [])

    def test_nothing(self):
        e, t = self.run_one(rows=None)
        self.assertEqual(e, dict(asked=None, via="", changed=None, moved=None, due=None, late=False, skip="还没去取过"))
        self.assertEqual(t, dict(visits=[], checks=[]))

    def test_failed(self):
        """最近一次没成：列在次数里，但不算「最近取到」，变化数也不拿它的。"""
        self.receipt("updates/6", "06", [("merged", "01:00", 1)], added=5, changed=2, withdrawn=1, rows=9)
        self.receipt("updates/7", "07", [("ready", "01:00", 1), ("failed", "02:00", 3)], state="failed")
        e, t = self.run_one()
        self.assertEqual((e["asked"], e["changed"]), ("2026-01-06T01:00:09Z",) * 2)
        self.assertEqual(e["moved"], dict(add=5, edit=2, drop=1))
        self.assertEqual(t["visits"][0], dict(utc="2026-01-07T02:00:09Z", got="没成", add=None, edit=None, drop=None))

    def test_only_failed(self):
        self.receipt("backfill", "02", [("failed", "01:00", 3)], state="failed")
        e, t = self.run_one(rows=None)
        self.assertEqual((e["asked"], e["via"], e["changed"], e["moved"]), (None, "", None, None))
        self.assertEqual([v["got"] for v in t["visits"]], ["没成"])

    def test_empty(self):
        """来源明确回了空：算去取过，库里没变。"""
        self.receipt("updates/6", "06", [("merged", "01:00", 1)], added=5, rows=5)
        self.receipt("updates/7", "07", [("empty", "03:00", 1)])
        e, t = self.run_one()
        self.assertEqual((e["asked"], e["changed"]), ("2026-01-07T03:00:09Z", "2026-01-06T01:00:09Z"))
        self.assertEqual((t["visits"][0]["got"], e["moved"]), ("来源是空的", dict(add=0, edit=0, drop=0)))

    def test_partly_empty(self):
        self.receipt("updates/7", "07", [("empty", "03:00", 1), ("merged", "02:00", 1)], added=1, rows=1)
        self.assertEqual(self.run_one()[1]["visits"][0]["got"], "取到了")

    def test_backfill_only(self):
        """只有补数、没有更新：第一次整批下载，全是新增。"""
        self.receipt("backfill", "02", [("merged", "01:00", 1)], rows=7, revisions=0)
        e, _ = self.run_one()
        self.assertEqual((e["asked"], e["changed"], e["moved"]), ("2026-01-02T01:00:09Z", "2026-01-02T01:00:09Z", dict(add=7, edit=0, drop=0)))

    def test_not_called(self):
        """回执写 done，但没有单位、或单位一次都没调用来源：都不算去取过。"""
        self.receipt("backfill", "02", [("merged", "01:00", 1)], rows=7)
        self.receipt("updates/6", "06", [])
        self.receipt("updates/7", "07", [("ready", "01:00", 0)])
        self.assertEqual(self.run_one()[0]["asked"], "2026-01-02T01:00:09Z")

    def test_old_receipt(self):
        """老回执没记新增：从每行的采集时间和修订记录算。3 行是这次写的，其中 1 行是改过的（改了两格），所以新增 2、撤 1。"""
        self.receipt("backfill", "02", [("merged", "01:00", 1)], rows=9, revisions=0)
        self.receipt("updates/3", "03", [("merged", "01:00", 1)], rows=10, revisions=2)
        self.revisions(*(("daily", "2026-01-03T02:00:00.000+00:00", "changed", "k1", f) for f in ("open", "close")))
        files = self.rows(["2026-01-02T01:00:00.000+00:00"] * 7 + ["2026-01-03T01:00:00.000+00:00"] * 3)
        self.assertEqual(self.run_one(files=files)[0]["moved"], dict(add=2, edit=2, drop=1))

    def test_old_receipt_unsure(self):
        """修订记录的条数和回执对不上：不猜，写 null；但确实写进来过新行，时间照样给。"""
        self.receipt("updates/3", "03", [("merged", "01:00", 1)], rows=10, revisions=5)
        files = self.rows(["2026-01-03T01:00:00.000+00:00"] * 3)
        e, t = self.run_one(files=files)
        self.assertEqual((e["moved"], e["changed"]), (None, "2026-01-03T01:00:09Z"))

    def test_clock_only(self):
        """每天跟着变的「计算截至日」不算改数。"""
        api = "stk_weekly_monthly"
        self.receipt("backfill", "02", [("merged", "01:00", 1)], api=api, rows=2, revisions=0)
        self.receipt("updates/3", "03", [("merged", "01:00", 1)], api=api, rows=2, revisions=2)
        self.revisions(*((api, "2026-01-03T02:00:00.000+00:00", "changed", k, "end_date") for k in "ab"))
        e, _ = self.run_one(api, files=self.rows(["2026-01-03T01:00:00.000+00:00"] * 2))
        self.assertEqual((e["asked"], e["changed"]), ("2026-01-03T01:00:09Z", "2026-01-02T01:00:09Z"))
        self.assertEqual(e["moved"], dict(add=0, edit=0, drop=0))

    def test_removed_only(self):
        """只撤了行，也是变化（数据里的采集时间看不出来）。"""
        self.receipt("backfill", "02", [("merged", "01:00", 1)], rows=7)
        self.receipt("updates/6", "06", [("merged", "01:00", 1)], withdrawn=2, rows=5)
        self.assertEqual(self.run_one()[0]["changed"], "2026-01-06T01:00:09Z")

    def test_keep_eight(self):
        for i in range(10, 22):
            self.receipt(f"updates/9{i}", str(i), [("merged", "01:00", 1)], rows=1)
        visits = self.run_one()[1]["visits"]
        self.assertEqual((len(visits), visits[0]["utc"][:10], visits[-1]["utc"][:10]), (8, "2026-01-21", "2026-01-14"))

    def test_ingest(self):
        """文件入库：采集时间在数据里，入库时间在回执里。换过一次文件的，没记差多少，写 null。"""
        api = "eastmoney.cn_bond_10y"
        self.put(f"_log/ingest/{api}.json", dict(dataset=api, utc="2026-01-09T08:00:00.500+00:00", rows=3))
        runs = self.root / "_log/runs.jsonl"
        runs.write_text(json.dumps(dict(written=[api])) + "\n" + json.dumps(dict(written=[])) + "\n{写到一半", "utf-8")
        files = self.rows(["2026-01-05"] * 3)
        e, _ = self.run_one(api, files=files)
        self.assertEqual((e["asked"], e["changed"], e["via"]), ("2026-01-05", "2026-01-09T08:00:00Z", "文件入库"))
        self.assertEqual(e["moved"], dict(add=3, edit=0, drop=0))
        runs.write_text((json.dumps(dict(written=[api])) + "\n") * 2, "utf-8")
        self.assertIsNone(self.run_one(api, files=files)[0]["moved"])

    def test_skip(self):
        """最近一轮没去取的原因。"""
        self.receipt("backfill", "02", [("merged", "01:00", 1)], rows=7)
        for item, want in ((dict(state="skipped", reason="未到重取日，上次 20260101"), "没轮到它"), (dict(state="done", reason=""), "没有新的一期要取"),
                           (dict(state="failed", reason="依赖失败"), "那张没取成"), (dict(state="paused", reason="按时限断点退出"), "就停了"),
                           (None, "没安排它")):
            self.put("_log/reports/7.json", dict(utc="2026-01-07T00:00:00.000+00:00", tag="updates/7", tables={"daily": item} if item else {}))
            skip = self.run_one()[0]["skip"]
            self.assertIn(want, skip)
            self.assertTrue(skip.startswith("01-07 那轮") and skip.endswith("上次去取是 01-02"), skip)

    def test_checks_say_why(self):
        """没查成的不写通过：程序出错、列对不上时，其余各项都是「没法判」。"""
        crash = dict(level="FAIL", rule="读取与校验", period="20260107", reason="校验异常 KeyError", field="", n=None)
        checks = self.run_one(check=dict(level="FAIL", issues=[crash]))[1]["checks"]
        self.assertEqual({c["result"] for c in checks if c["name"] != "读取与校验"}, {"unsure"})
        broken = dict(level="FAIL", rule="列与登记一致", period="20260107", reason="daily_2026.parquet 列或类型不符 close", field="close", n=None)
        checks = {c["name"]: c["result"] for c in self.run_one(check=dict(level="FAIL", issues=[broken]))[1]["checks"]}
        self.assertEqual((checks["列全不全"], checks["有没有重复的行"]), ("bad", "unsure"))

    def test_estimate(self):
        """发布时间是估的、库里已经比估的新：该到哪期说不准，写 null。"""
        check = dict(level="OK", expected_last="202601", issues=[])
        self.assertIsNone(self.run_one("cn_schedule", check=check, release="估算，滞后 1 个月", last_date="202602")[0]["due"])
        self.assertEqual(self.run_one("cn_schedule", check=check, release="估算，滞后 1 个月", last_date="202601")[0]["due"], "202601")

    def test_site(self):
        """site.py 接上了：列表和详情都带这几项，生成两次逐字节相同。"""
        self.receipt("backfill", "02", [("merged", "01:00", 1)], rows=2)
        files = self.rows(["2026-01-02T01:00:00.000+00:00"] * 2)
        for d in ("catalog", "_manifest"):
            (self.root / d).mkdir()
        pq.write_table(pa.Table.from_pylist([dict(api="daily", name="日线", group="股票", rows=2, date="无", key="ts_code", mode="by_day", freq="日")]), self.root / "catalog/tables.parquet")
        pq.write_table(pa.Table.from_pylist([dict(api="daily", ordinal=1, field="_fetched_utc", type="str", meaning="", unit="—")]), self.root / "catalog/fields.parquet")
        pq.write_table(pa.Table.from_pylist([dict(files[0], api="daily", bytes=1, first_date=None, last_date=None, sha256="0")]), self.root / "_manifest/manifest.parquet")
        self.put("_status/status.json", {})
        self.put("_log/checks.json", dict(daily=dict(level="OK", issues=[])))
        got = []
        for name in ("a", "b"):
            with mock.patch("eaqs_db.finder.build", return_value=({}, {}, {}, {})):
                build(self.root, self.root / name)
            got.append([(self.root / name / p).read_bytes() for p in ("index.json", "tables/daily.json")])
        self.assertEqual(got[0], got[1])
        entry, detail = json.loads(got[0][0])["tables"][0], json.loads(got[0][1])
        self.assertEqual((entry["asked"], entry["moved"], entry["via"]), ("2026-01-02T01:00:09Z", dict(add=2, edit=0, drop=0), "来源"))
        self.assertEqual(detail["track"]["visits"][0]["add"], 2)
        self.assertTrue(detail["track"]["checks"])


if __name__ == "__main__":
    unittest.main()
