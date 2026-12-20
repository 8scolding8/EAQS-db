"""模拟时钟两周回放（第二版计划第八节；S7 验收「模拟时钟两周回放全部符合预期」）。

2026-12-21（周一）至 2027-01-03（周日），每天北京时间 08:30 晨档、20:00 晚档、23:00 补档各叫一次 eaqs job，
不联网（假 tushare，见 fakes.py）。起点库的数据到 12-18（周五）。两周里安排的事和预期（先写预期，再跑）：

  12-21 一      平常的一天：三档都 EAQS OK，没有提醒
  12-22 二      A股日线晚出（22:00 才有）：晚档提醒迟到（E140）；补档取到，没有提醒
  12-23 三      晚档时 Shibor 网络不通（3 次调用都失败）：10 分钟后整轮再试取到，结论正常，记下 E120
  12-24 至 26   机器关着，9 次作业都没叫
  12-27 日      10:00 开机，三个定时器各补跑一次（作业锁让它们一个接一个）：
                第一个记下漏叫（E520 提醒）并补齐 12-24、12-25；另两个只记休市；当晚两档也只记休市
  12-28 一      Shibor 从 12-28 起停更，到 12-29 21:00 才恢复：晚档、补档、12-29 晨档都提醒迟到（E140）
  12-29 二      晚档：Shibor 超过发布滞后再加 1 个交易日，找人（E140）；同时融资融券 19:00 至 22:00
                返回多一列（E130）也找人：最后一行报 E130，另有 1 条。补档续上没完成的更新、取到 Shibor，没有提醒
  12-30 三      A股日线晚档额度用完（E111）：晚档、补档、次日晨档都只提醒（额度停用 24 小时）
  12-31 四      A股日线晚档又额度用完：连续 2 个交易日的晚档，找人（E111）；补档只提醒
  01-01 五      元旦休市：晨档补跑 12-30、12-31，额度还停着，没完成，提醒；晚档额度恢复，补齐；补档只记休市
  01-02、01-03  周末，只记休市
最后：数据截至 12-31，四张表都到 12-31（融资融券也到 12-31），校验没有提醒和失败；health、diagnose 都 EAQS OK。

设环境变量 EAQS_REPLAY_LOG（绝对路径）时，把每次作业的结论写成一张表（S7 核验记录用）。
"""
import datetime as dt
import json
import os
from pathlib import Path
import unittest

import fakes
from fakes import World, bj

AT = {"morning": (8, 30), "evening": (20, 0), "late": (23, 0)}
NAME = {"morning": "晨档", "evening": "晚档", "late": "补档"}
OFF = (dt.datetime(2026, 12, 24), dt.datetime(2026, 12, 27, 10, 0))  # 关机
BOOT = [("morning", (2026, 12, 27, 10, 0)), ("evening", (2026, 12, 27, 10, 1)), ("late", (2026, 12, 27, 10, 2))]

OK = (0, None)
# (档, 日期) → (退出码, 最后一行要含的字)；没列的是 (0, None)：EAQS OK 且没有提醒
EXPECT = {
    ("evening", "20261222"): (0, "提醒 1 条：E140"),
    ("evening", "20261228"): (0, "提醒 1 条：E140"),
    ("late", "20261228"): (0, "提醒 1 条：E140"),
    ("morning", "20261229"): (0, "提醒 1 条：E140"),
    ("evening", "20261229"): (4, "EAQS HUMAN: E130 margin_detail"),
    ("evening", "20261230"): (0, "提醒 1 条：E111"),
    ("late", "20261230"): (0, "提醒 1 条：E111"),
    ("morning", "20261231"): (0, "提醒 1 条：E111"),
    ("evening", "20261231"): (4, "EAQS HUMAN: E111 daily"),
    ("late", "20261231"): (0, "提醒 1 条：E111"),
    ("morning", "20270101"): (0, "补跑漏掉的交易日没完成（提醒 1 条：E111）"),
    ("evening", "20270101"): (0, "今天休市，补上了漏跑的交易日（20261230、20261231）"),
}
CLOSED = {"20261227", "20270101", "20270102", "20270103"}  # 休市日（01-01 的晨档、晚档另列在 EXPECT 里）


def schedule():
    out = []
    day = dt.date(2026, 12, 21)
    while day <= dt.date(2027, 1, 3):
        for slot in ("morning", "evening", "late"):
            when = dt.datetime(day.year, day.month, day.day, *AT[slot])
            if not OFF[0] <= when < OFF[1]:
                out.append((slot, (day.year, day.month, day.day, *AT[slot])))
        day += dt.timedelta(days=1)
    return sorted(out + BOOT, key=lambda x: x[1])


class Replay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = fakes.fresh_root(cls.addClassCleanup)
        cls.world = World(cls.root)
        f = cls.world.fake
        f.release[("daily", "20261222")] = bj(2026, 12, 22, 22, 0)
        f.inject("shibor", "network", times=3, since=bj(2026, 12, 23, 19, 0), until=bj(2026, 12, 24))
        for day in ("20261228", "20261229"):
            f.release[("shibor", day)] = bj(2026, 12, 29, 21, 0)
        f.inject("margin_detail", "extra_column", since=bj(2026, 12, 29, 19, 0), until=bj(2026, 12, 29, 22, 0))
        f.inject("daily", "quota", since=bj(2026, 12, 30, 19, 0), until=bj(2026, 12, 30, 21, 0))
        f.inject("daily", "quota", since=bj(2026, 12, 31, 19, 0), until=bj(2026, 12, 31, 21, 0))
        cls.results = []
        with cls.world as w:
            for slot, when in schedule():
                r = w.job(slot, *when)
                cls.results.append((slot, when, r))
            w.at(2027, 1, 3, 23, 30)
            cls.health = w.command("health")
            cls.diagnose = w.command("diagnose")
            cls.records = w.jobs()
        cls.write_log()

    @classmethod
    def write_log(cls):
        target = os.environ.get("EAQS_REPLAY_LOG")
        if not target or not os.path.isabs(target):
            return
        lines = ["| 北京时间 | 档 | 退出码 | 最后一行 |", "|---|---|---|---|"]
        for slot, when, r in cls.results:
            lines.append(f"| {dt.datetime(*when):%m-%d %H:%M} | {NAME[slot]} | {r.code} | {r.last} |")
        lines += ["", f"health：{cls.health.last}", f"diagnose：{cls.diagnose.last}"]
        Path(target).write_text("\n".join(lines) + "\n", encoding="utf-8")

    def find(self, slot, day):
        hits = [(s, w, r) for s, w, r in self.results if s == slot and f"{w[0]:04}{w[1]:02}{w[2]:02}" == day]
        self.assertTrue(hits, f"没跑 {slot} {day}")
        return hits

    def test_every_job_matches_expectation(self):
        self.assertEqual(len(self.results), 14 * 3 - 10 + 3)  # 两周 42 次，关机少 10 次，开机补跑 3 次
        for slot, when, r in self.results:
            day = f"{when[0]:04}{when[1]:02}{when[2]:02}"
            code, words = EXPECT.get((slot, day), OK)
            with self.subTest(job=f"{day} {slot} {when[3]:02}:{when[4]:02}", last=r.last):
                self.assertEqual(r.code, code, r.text[-3000:])
                if words:
                    self.assertIn(words, r.last)
                elif day in CLOSED:
                    self.assertTrue(r.last.startswith(f"EAQS OK {NAME[slot]}：今天休市"), r.last)
                elif (slot, when) not in BOOT:
                    self.assertEqual(r.last, f"EAQS OK {NAME[slot]}完成", r.text[-3000:])
                today = r.today.splitlines()
                self.assertEqual(len(today), 3)
                self.assertEqual(today[2], r.last)

    def test_E140_late_daily_recovered_by_late_slot(self):
        (_, _, evening), = self.find("evening", "20261222")
        self.assertIn("daily", evening.text)
        rec = next(x for x in self.records if x["slot"] == "evening" and x["date"] == "20261222")
        self.assertEqual(rec["late"]["daily"]["due"], "20261222")
        rec = next(x for x in self.records if x["slot"] == "late" and x["date"] == "20261222")
        self.assertEqual(rec["late"], {})
        self.assertTrue(any("迟到的表再取" in s["step"] for s in rec["steps"]))

    def test_E120_network_retry_after_ten_minutes(self):
        rec = next(x for x in self.records if x["slot"] == "evening" and x["date"] == "20261223")
        labels = [s["step"] for s in rec["steps"]]
        self.assertTrue(any("10 分钟后再试" in x for x in labels), labels)
        self.assertEqual(rec["problems"], {})
        self.assertIn("E120", [f["code"] for f in rec["findings"] if f["level"] == "info"])

    def test_E520_boot_catch_up(self):
        first = [r for s, w, r in self.results if w == BOOT[0][1]][0]
        self.assertIn("今天休市，补上了漏跑的交易日（20261224、20261225）", first.last)
        self.assertIn("提醒 1 条：E520", first.last)
        rec = next(x for x in self.records if x["started"].startswith("2026-12-27T10:00"))
        self.assertEqual([f["code"] for f in rec["findings"]], ["E520"])
        self.assertIn("漏了 10 次", rec["findings"][0]["text"])
        for _, when in BOOT[1:]:
            r = [r for s, w, r in self.results if w == when][0]
            self.assertIn("今天休市，没有更新", r.last)

    def test_E130_E140_two_humans_on_1229(self):
        (_, _, r), = self.find("evening", "20261229")
        self.assertIn("另有 1 条要人处理", r.last)
        rec = next(x for x in self.records if x["slot"] == "evening" and x["date"] == "20261229")
        humans = {(f["code"], tuple(f["tables"])) for f in rec["findings"] if f["level"] == "human"}
        self.assertEqual(humans, {("E130", ("margin_detail",)), ("E140", ("shibor",))})
        self.assertIn("返回列不符", json.dumps(rec["findings"], ensure_ascii=False))

    def test_E111_quota_escalates_only_on_second_evening(self):
        levels = {}
        for x in self.records:
            for f in x["findings"]:
                if f["code"] == "E111":
                    levels[(x["date"], x["slot"])] = f["level"]
        self.assertEqual(levels, {("20261230", "evening"): "warn", ("20261230", "late"): "warn",
                                  ("20261231", "morning"): "warn", ("20261231", "evening"): "human",
                                  ("20261231", "late"): "warn", ("20270101", "morning"): "warn"})

    def test_final_state(self):
        import pyarrow.parquet as pq
        from eaqs_db.files import load
        status = load(self.root / "_status/status.json")
        self.assertEqual(status["last_update"]["end"], "20261231")
        last = {t["api"]: t["last_date"] for t in status["tables"] if t.get("last_date")}
        for api in ("daily", "shibor", "margin_detail"):
            self.assertEqual(last[api], "20261231", api)
        checks = load(self.root / "_log/checks.json")
        self.assertEqual({k: v["level"] for k, v in checks.items() if k in fakes.TABLES},
                         {k: "OK" for k in fakes.TABLES})
        rows = pq.read_table(self.root / "raw/tushare/daily").num_rows
        self.assertEqual(rows, len(fakes.CODES) * len(fakes.open_days(dt.date(2026, 12, 14), dt.date(2026, 12, 31))))
        self.assertTrue(self.health.last.startswith("EAQS OK"), self.health.text)
        self.assertTrue(self.diagnose.last.startswith("EAQS OK"), self.diagnose.text)

    def test_job_records_are_complete(self):
        self.assertEqual(len(self.records), len(self.results))
        for x in self.records:
            for key in ("slot", "started", "started_utc", "finished_utc", "date", "trading", "ending", "line",
                        "verdict", "findings", "log"):
                self.assertIn(key, x)
            self.assertTrue((self.root / x["log"]).is_file(), x["log"])


if __name__ == "__main__":
    unittest.main()
