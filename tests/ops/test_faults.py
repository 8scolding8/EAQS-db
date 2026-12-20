"""故障注入测试：故障码表（ops/errors.toml）里每个码至少一个（第二版计划第十节；S7 验收「每个故障码至少一个注入测试」）。

测试名以 test_E<码> 开头，一个测试管几个码就连写几个；tests/ops/test_errors_table.py 据此核对每个码都有。
不联网：假 tushare 和模拟时钟见 fakes.py；起点库是四张表 2026-12-14 至 12-18 的一周库。
互不干扰的几种故障放进同一次作业里注入，省时间。

别处也有的：两周回放（test_replay.py）里的 E111、E120、E130、E140、E520；
E205、E206 在 tests/engine/test_sources.py；E510 在 tests/site/test_serve.py；
E600、E601、E602、E603 在 tests/ops/test_publish.py；E401 在 tests/ops/test_entry.py。
"""
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import pandas as pd

import fakes
from fakes import World, bj, quiet

from eaqs_db import paths
from eaqs_db.files import load, save
from ops import faults
from ops.protocol import launcher

EVENING = (2026, 12, 21, 20, 0)


def found(rec):
    """作业记录里的判断 → {(码, 级别): 表}。"""
    return {(f["code"], f["level"]): f["tables"] for f in rec["findings"]}


def last_dates(root):
    return {t["api"]: t.get("last_date") for t in load(root / "_status/status.json")["tables"] if t.get("last_date")}


class SourceRefusals(unittest.TestCase):
    """一次晚档里：Shibor 没有权限（E102），融资融券返回多一列（E130）；A股日线照常。"""

    @classmethod
    def setUpClass(cls):
        cls.root = fakes.fresh_root(cls.addClassCleanup)
        with World(cls.root) as w:
            w.fake.inject("shibor", "denied")
            w.fake.inject("margin_detail", "extra_column")
            cls.r = w.job("evening", *EVENING)
            cls.rec = w.jobs()[-1]

    def test_E102_denied_table_stops_others_continue(self):
        self.assertEqual(self.r.code, 4, self.r.text[-2000:])
        self.assertTrue(self.r.last.startswith("EAQS HUMAN: E102 shibor："), self.r.last)
        self.assertIn("您没有访问该接口的权限", self.r.last)
        self.assertEqual(found(self.rec)[("E102", "human")], ["shibor"])
        self.assertEqual(last_dates(self.root)["daily"], "20261221")  # 其余表照常更新

    def test_E130_extra_column_not_stored(self):
        self.assertEqual(found(self.rec)[("E130", "human")], ["margin_detail"])
        self.assertIn("另有 1 条要人处理", self.r.last)
        self.assertIn("surprise", str(self.rec["findings"]))
        self.assertEqual(last_dates(self.root)["margin_detail"], "20261218")  # 该表不入库


class LateData(unittest.TestCase):
    """A股日线晚出（22:00 才有）：晚档只提醒迟到（E140），校验因此判的「有交易日没有数据」不另报 E200；
    诊断里记下请求过、来源为空（E141）；补档取到，没有提醒。"""

    @classmethod
    def setUpClass(cls):
        cls.root = fakes.fresh_root(cls.addClassCleanup)
        with World(cls.root) as w:
            w.fake.release[("daily", "20261221")] = bj(2026, 12, 21, 22, 0)
            cls.evening = w.job("evening", *EVENING)
            cls.checks = load(cls.root / "_log/checks.json")
            from ops import diagnose
            cls.diagnosed = diagnose.assess(cls.root, w.clock.now_bj())[1]
            cls.late = w.job("late", 2026, 12, 21, 23, 0)

    def test_E140_late_table_is_a_reminder(self):
        self.assertEqual(self.evening.last, "EAQS OK 晚档完成（提醒 1 条：E140）")
        self.assertEqual(self.checks["daily"]["level"], "FAIL")  # 校验结果本身不改
        self.assertEqual(self.late.last, "EAQS OK 补档完成")

    def test_E141_empty_response_recorded(self):
        empty = [f for f in self.diagnosed if f.code == "E141"]
        self.assertEqual(len(empty), 1)
        self.assertEqual(empty[0].level, "info")
        self.assertIn("daily", empty[0].tables)
        self.assertEqual({f.code for f in self.diagnosed if f.level != "info"}, {"E140"})


class TransientFaults(unittest.TestCase):
    """融资融券网络一直不通（E120）、Shibor 服务端一直报错（E121）、A股日线晚档头两次调用限流（E110）。
    限流等 61 秒后取到，只记下；另两张表每次作业都 10 分钟后整轮再试，仍不行先提醒，
    连续 3 次作业（晚档、补档、次日晨档）都没取成就找人。"""

    @classmethod
    def setUpClass(cls):
        cls.root = fakes.fresh_root(cls.addClassCleanup)
        with World(cls.root) as w:
            w.fake.inject("margin_detail", "network")
            w.fake.inject("shibor", "server")
            w.fake.inject("daily", "minute", times=2, since=bj(2026, 12, 21, 19, 0))
            cls.runs = [w.job("evening", *EVENING), w.job("late", 2026, 12, 21, 23, 0),
                        w.job("morning", 2026, 12, 22, 8, 30)]
            cls.recs = w.jobs()

    def test_E110_minute_limit_waits_and_recovers(self):
        info = [f for f in self.recs[0]["findings"] if f["code"] == "E110"]
        self.assertEqual([f["level"] for f in info], ["info"])
        self.assertIn("限流 2 次", info[0]["text"])
        self.assertEqual(last_dates(self.root)["daily"], "20261221")

    def test_E120_E121_reminder_then_human_on_third_job(self):
        self.assertEqual(self.runs[0].last, "EAQS OK 晚档完成（提醒 2 条：E120、E121）")
        for rec in self.recs[:2]:
            self.assertEqual(found(rec).get(("E120", "warn")), ["margin_detail"])
            self.assertEqual(found(rec).get(("E121", "warn")), ["shibor"])
            self.assertTrue(any("10 分钟后再试" in s["step"] for s in rec["steps"]), rec["steps"])
        third = found(self.recs[2])
        self.assertEqual(third.get(("E120", "human")), ["margin_detail"])
        self.assertEqual(third.get(("E121", "human")), ["shibor"])
        self.assertTrue(self.runs[2].last.startswith("EAQS HUMAN: E120 margin_detail："), self.runs[2].last)
        self.assertIn("服务器内部错误", str(self.recs[2]["findings"]))


class IntegrityGuard(unittest.TestCase):
    """A股日线翻页时来源声明还有下一页却给空页：取数完整性保护拦下、不入库（E131），连续 2 次作业就找人。"""

    @classmethod
    def setUpClass(cls):
        cls.root = fakes.fresh_root(cls.addClassCleanup)
        with World(cls.root) as w:
            w.fake.inject("daily", "more_empty", since=bj(2026, 12, 21, 19, 0))
            cls.runs = [w.job("evening", *EVENING), w.job("late", 2026, 12, 21, 23, 0)]

    def test_E131_twice_in_a_row(self):
        self.assertEqual(self.runs[0].last, "EAQS OK 晚档完成（提醒 1 条：E131）")
        self.assertTrue(self.runs[1].last.startswith("EAQS HUMAN: E131 daily："), self.runs[1].last)
        self.assertIn("声明有下一页", self.runs[1].last)
        self.assertEqual(last_dates(self.root)["daily"], "20261218")


class RevisionsAndBadValues(unittest.TestCase):
    """来源改了 12-18 的A股日线（E150，阈值临时调成 1 格）；12-21 的收盘价是负数（校验失败 E200）。"""

    @classmethod
    def setUpClass(cls):
        cls.root = fakes.fresh_root(cls.addClassCleanup)
        with World(cls.root) as w, mock.patch.dict(faults.REVISION_LIMITS, changed=1, withdrawn=1):
            w.fake.revised[("daily", "20261218")] = 1.05
            w.fake.revised[("daily", "20261221")] = -1.0
            cls.r = w.job("evening", *EVENING)
            cls.rec = w.jobs()[-1]

    def test_E150_revisions_over_limit(self):
        f = next(x for x in self.rec["findings"] if x["code"] == "E150")
        self.assertEqual((f["level"], f["tables"]), ("human", ["daily"]))
        self.assertRegex(f["text"], r"改了 \d+ 格")
        self.assertTrue(self.r.last.startswith("EAQS HUMAN: E150 daily："), self.r.last)

    def test_E200_check_failure_needs_a_person(self):
        self.assertEqual(found(self.rec).get(("E200", "human")), ["daily"])
        self.assertEqual(load(self.root / "_log/checks.json")["daily"]["level"], "FAIL")
        self.assertEqual(last_dates(self.root)["daily"], "20261221")  # 数据保留，只标红


class CheckAttribution(unittest.TestCase):
    """迟到的表：只有「末尾缺的交易日」算在迟到里；中间缺天、盘上丢了的照常是校验失败（E200）。"""

    def test_E200_only_trailing_gaps_count_as_late(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        behind = dict(level="WARN", rule="最新日期不落后", period="20261221", reason="末日 20261218 早于期望 20261221")

        def gap(period, reason="开市日缺行，未见对应单日空响应"):
            return dict(level="FAIL", rule="交易日齐全", period=period, reason=reason)

        checks = {
            "trailing": dict(level="FAIL", reason="…", expected_last="20261221", issues=[gap("20261221"), behind]),
            "interior": dict(level="FAIL", reason="…", expected_last="20261221", issues=[gap("20261216"), behind]),
            "lost": dict(level="FAIL", reason="…", expected_last="20261221",
                         issues=[gap("20261221", "取数记录有行，盘上缺失"), behind]),
            "merged": dict(level="FAIL", reason="…", expected_last="20261221",
                           issues=[gap("20261219 至 20261221"), behind]),
            "current": dict(level="FAIL", reason="…", expected_last="20261218", issues=[gap("20261221")]),
        }
        save(root / "_log/checks.json", checks)
        save(root / "_log/check-details.json", {"merged": {"交易日齐全": [gap("20261219"), gap("20261221")]}})
        save(root / "_status/status.json", {"tables": [dict(api=k, last_date="20261218") for k in checks]})
        late, fails, warns, _ = faults.check_problems(root)
        self.assertEqual(sorted(late), ["interior", "lost", "merged", "trailing"])
        self.assertEqual(sorted(fails), ["current", "interior", "lost"])
        self.assertEqual(warns, {})


class Purity(unittest.TestCase):
    def test_E205_unregistered_directory(self):
        root = fakes.fresh(self)
        stray = root / "raw/tushare/not_a_table"
        stray.mkdir(parents=True)
        pd.DataFrame({"x": [1]}).to_parquet(stray / "not_a_table_2026.parquet", index=False)
        with World(root) as w:
            r = w.job("evening", *EVENING)
            d = w.command("doctor")
        self.assertEqual(r.code, 4, r.text[-2000:])
        self.assertTrue(r.last.startswith("EAQS HUMAN: E205"), r.last)
        self.assertTrue(d.last.startswith("EAQS HUMAN: E205"), d.text)
        self.assertIn("raw/tushare/not_a_table", d.text)


class Preflight(unittest.TestCase):
    """跑前检查就停下的几种：一次都不向 tushare 取数。"""

    def job(self, root, **world):
        with World(root, **world) as w:
            r = w.job("evening", *EVENING)
            calls = list(w.fake.calls)
        return r, calls

    def test_E101_no_token(self):
        root = fakes.fresh(self)
        with World(root) as w:
            os.environ.pop("TUSHARE_TOKEN")
            r = w.job("evening", *EVENING)
            calls = list(w.fake.calls)
        self.assertEqual(r.code, 4)
        self.assertTrue(r.last.startswith("EAQS HUMAN: E101 没有 tushare token"), r.last)
        self.assertEqual(calls, [])

    def test_E206_bad_local_registry(self):
        root = fakes.fresh(self)
        (root / "registry.local.toml").write_text("version = \n", encoding="utf-8")
        r, calls = self.job(root)
        self.assertEqual(r.code, 4)
        self.assertTrue(r.last.startswith("EAQS HUMAN: E206"), r.text[-2000:])
        self.assertEqual(calls, [])

    def test_E310_disk_below_stop_line(self):
        root = fakes.fresh(self)
        r, calls = self.job(root, stop_gb="99999")
        self.assertTrue(r.last.startswith("EAQS HUMAN: E310"), r.text[-2000:])
        self.assertEqual(calls, [])
        with World(root, stop_gb="99999") as w:
            h = w.command("health")
        self.assertTrue(h.last.startswith("EAQS HUMAN: E310"), h.text)

    def test_E320_changed_data_file(self):
        root = fakes.fresh(self)
        target = sorted((root / "raw/tushare/daily").glob("*.parquet"))[0]
        data = bytearray(target.read_bytes())
        data[len(data) // 2] ^= 0xFF  # 改一个字节，大小不变：只有 verify（算摘要）看得出
        target.write_bytes(bytes(data))
        with World(root) as w:
            v = w.command("verify")
            d = w.command("doctor")
        self.assertEqual(v.code, 4)
        self.assertTrue(v.last.startswith("EAQS HUMAN: E320"), v.text)
        self.assertIn(target.relative_to(root).as_posix(), v.text)
        self.assertTrue(d.last.startswith("EAQS OK"), d.text)
        with target.open("ab") as h:
            h.write(b"\0")  # 大小也变了：doctor 和作业都停下
        r, calls = self.job(root)
        self.assertTrue(r.last.startswith("EAQS HUMAN: E320"), r.text[-2000:])
        self.assertEqual(calls, [])

    def test_E400_dependencies_differ(self):
        root = fakes.fresh(self)
        with mock.patch("ops.setup.problems", return_value=["pandas 是 0.0，requirements.lock 要 2.3.3"]):
            r, calls = self.job(root)
        self.assertEqual(r.code, 3)
        self.assertEqual(r.last, f"EAQS NEXT: {launcher()} setup")
        self.assertEqual(calls, [])

    def test_E401_bad_data_root(self):
        from ops import job
        for value, words in (("relative/db", "须为绝对路径"), (str(paths.HOME / "data"), "自带的一周库")):
            with self.subTest(value=value), mock.patch.dict(os.environ, EAQS_DB_DIR=value):
                buf = io.StringIO()
                code = job.run("evening", now=bj(*EVENING), out=buf)
                last = buf.getvalue().strip().splitlines()[-1]
                self.assertEqual(code, 4)
                self.assertTrue(last.startswith("EAQS HUMAN: E401"), last)
                self.assertIn(words, last)


class Locks(unittest.TestCase):
    def test_E300_write_lock_and_job_lock_busy(self):
        from eaqs_db.files import Lock
        from ops.job import job_lock
        root = fakes.fresh(self)
        with World(root) as w:
            with Lock(root):
                writer = w.job("evening", *EVENING, lock_wait=1)
            with job_lock(root, 0):
                other = w.job("late", 2026, 12, 21, 23, 0, lock_wait=1)
            calls = list(w.fake.calls)
        self.assertEqual(writer.code, 4)
        self.assertTrue(writer.last.startswith("EAQS HUMAN: E300 写锁被占"), writer.last)
        self.assertIn(f"占锁进程 {os.getpid()}", writer.last)
        self.assertTrue(other.last.startswith("EAQS HUMAN: E300 另一个定时作业还在跑"), other.last)
        self.assertEqual(calls, [])


class Interrupted(unittest.TestCase):
    def test_E301_update_killed_midway_then_resumed(self):
        """写入 Shibor 时进程被停掉（模拟断电、被杀）：留下没完成的更新。health 让续跑；下一次作业从检查点接着做完。"""
        from eaqs_db import runner
        root = fakes.fresh(self)
        real = runner.commit

        def killed(where, s, *a, **k):
            if s["api"] == "shibor":
                raise KeyboardInterrupt("模拟：写入 Shibor 时进程被停掉")
            return real(where, s, *a, **k)

        with World(root) as w:
            w.at(*EVENING)
            with mock.patch.object(runner, "commit", killed), self.assertRaises(KeyboardInterrupt):
                w.engine("update")
            pending = (root / "_log/pending-update.json").is_file()
            h = w.command("health")
            r = w.job("evening", 2026, 12, 21, 20, 5)
        self.assertTrue(pending)
        self.assertEqual(h.last, f"EAQS NEXT: {launcher()} update")
        self.assertIn("E301", r.text)
        self.assertEqual(r.last, "EAQS OK 晚档完成", r.text[-2000:])
        self.assertFalse((root / "_log/pending-update.json").exists())
        self.assertEqual(last_dates(root)["shibor"], "20261221")

    def test_E301_only_when_killed_not_when_a_table_failed(self):
        """更新跑完了、只是 Shibor 没取成（来源报错）：检查点记下「跑完了」，health 不让重跑（那张表的码由作业报，
        下一档接着取），doctor 通过并提一句。之后续跑到一半又被停掉：这次没跑完，health 给 E301 让续跑；补档做完。"""
        from eaqs_db import runner
        root = fakes.fresh(self)
        real = runner.commit

        def killed(where, s, *a, **k):
            if s["api"] == "shibor":
                raise KeyboardInterrupt("模拟：续跑写入 Shibor 时进程被停掉")
            return real(where, s, *a, **k)

        with World(root) as w:
            w.fake.inject("shibor", "server", until=bj(2026, 12, 21, 20, 30))
            w.at(*EVENING)
            w.engine("update")
            first = load(root / "_log/pending-update.json", {})
            ended = w.command("health"), w.command("doctor")
            w.at(2026, 12, 21, 21, 0)
            with mock.patch.object(runner, "commit", killed), self.assertRaises(KeyboardInterrupt):
                w.engine("update")
            second = load(root / "_log/pending-update.json", {})
            again = w.command("health")
            r = w.job("late", 2026, 12, 21, 23, 0)
        self.assertEqual((first.get("state"), first.get("fails")), ("failed", ["shibor"]), first)
        self.assertTrue(first.get("ended"))
        health, doctor = ended
        self.assertFalse(health.last.startswith("EAQS NEXT"), health.text)
        self.assertNotIn("E301", health.text)
        self.assertTrue(doctor.last.startswith("EAQS OK doctor 自检通过（上次更新 1 张表没取成"), doctor.text)
        self.assertEqual(second.get("tag"), first.get("tag"))
        self.assertNotIn("ended", second)
        self.assertEqual(again.last, f"EAQS NEXT: {launcher()} update")
        self.assertTrue(r.last.startswith("EAQS OK"), r.text[-2000:])
        self.assertFalse((root / "_log/pending-update.json").exists())
        self.assertEqual(last_dates(root)["shibor"], "20261221")


class SiteAndTimer(unittest.TestCase):
    def test_E500_site_rebuild_fails_then_health_asks(self):
        root = fakes.fresh(self)
        with World(root) as w:
            with mock.patch("eaqs_db.site.build", side_effect=RuntimeError("模拟：站点数据写不进去")):
                r = w.job("evening", *EVENING)
            h = w.command("health")
        self.assertTrue(r.last.startswith("EAQS HUMAN: E500 看板没刷新"), r.text[-2000:])
        self.assertTrue((root / "_log/dashboard-warnings.jsonl").is_file())  # 更新收尾时那次重建也记了警告
        self.assertEqual(h.last, f"EAQS NEXT: {launcher()} site build")

    def test_E520_missed_timer_runs(self):
        root = fakes.fresh(self)
        with World(root) as w:
            w.job("morning", 2026, 12, 21, 8, 30)
            one = w.at(2026, 12, 21, 21, 0).command("health")
            three = w.at(2026, 12, 22, 9, 30).command("health")
        self.assertEqual(one.code, 0, one.text)
        self.assertTrue(one.last.endswith("（提醒 1 条：E520）"), one.last)
        self.assertTrue(three.last.startswith("EAQS HUMAN: E520 定时作业漏了 3 次"), three.last)


class Unexpected(unittest.TestCase):
    def test_E900_unexpected_error_in_one_table(self):
        from eaqs_db import store
        root = fakes.fresh(self)
        real = store.normalize

        def broken(s, *a, **k):
            if s["api"] == "daily":
                raise ZeroDivisionError("模拟：程序没预料的错误")
            return real(s, *a, **k)

        with World(root) as w, mock.patch.object(store, "normalize", broken):
            r = w.job("evening", *EVENING)
        self.assertEqual(r.last, "EAQS HUMAN: E900 daily：程序没认出的错误（ZeroDivisionError）", r.text[-2000:])
        self.assertEqual(last_dates(root)["shibor"], "20261221")  # 其余表照常


class EngineCommands(unittest.TestCase):
    """采集程序自己的两条命令：文件型来源入库（E207）、换源（E208）。"""

    def main(self, root, *argv):
        from eaqs_db.__main__ import main
        with mock.patch.dict(os.environ, EAQS_DB_DIR=str(root)):
            code, text = quiet(main, list(argv))
        return code, text.strip().splitlines()

    def test_E207_file_source_does_not_match_registry(self):
        root = fakes.fresh(self)
        incoming = root.parent / "incoming"
        (incoming / "eastmoney").mkdir(parents=True)
        pd.DataFrame({"日期": ["2026-12-14"], "_fetched_utc": ["2026-12-15T08:00:00+00:00"]}).to_parquet(
            incoming / "eastmoney/bond_zh_us_rate.parquet", index=False)  # 少了「中国国债收益率10年」一列
        code, lines = self.main(root, "ingest", "eastmoney.cn_bond_10y", "--from", str(incoming))
        self.assertEqual(code, 4)
        self.assertTrue(lines[-1].startswith("EAQS HUMAN: E207 1 个数据集入库失败"), lines)
        self.assertEqual(list((root / "raw").glob("eastmoney/*/*.parquet")), [])

    def test_E208_failover_refused(self):
        root = fakes.fresh(self)
        for argv in (["failover", "close", "daily"],
                     ["failover", "open", "daily", "--to", "tencent", "--from", "20261221", "--reason", "演练",
                      "--approved-by", " "]):
            with self.subTest(argv=argv[1]):
                code, lines = self.main(root, *argv)
                self.assertEqual(code, 4)
                self.assertEqual(lines[-1], "EAQS HUMAN: E208 换源命令没有执行（见上一行）")
        self.assertFalse((root / "_log/failover.json").exists())


class CiLocal(unittest.TestCase):
    def test_E530_stops_at_failing_step(self):
        from ops import cilocal
        seen = []

        def step(argv, env):
            seen.append(" ".join(argv[6:]))  # 去掉解释器、它的参数和脚本
            self.assertNotIn("TUSHARE_TOKEN", env)
            self.assertEqual((env["EAQS_STOP_GB"], env["EAQS_REQUIRE_NODE"]), ("1", "1"))
            if argv[5].endswith("zero_agent.py"):
                return 1, "ZERO-AGENT HANDOFF: 按第 1 条（EAQS HUMAN）交给负责人，用时 9 秒"
            return 0, "EAQS OK setup 当前 Python 满足 requirements.lock（9 个包）"

        with mock.patch.object(cilocal, "run", step):
            code, text = quiet(cilocal.main, [])
        self.assertEqual(code, 4)
        self.assertEqual(seen, ["setup --check", "docs/HANDOVER.md --block fresh"])
        self.assertTrue(text.strip().splitlines()[-1].startswith(
            "EAQS HUMAN: E530 ci-local：照 docs/HANDOVER.md 原样执行 没通过"), text)


class EscalationRules(unittest.TestCase):
    """升级规则（ops/faults.py 的 escalated）用最小的作业记录核对；真实作业里的效果见 test_replay.py。"""

    @staticmethod
    def rec(slot, date, problems=None, late=None):
        return dict(slot=slot, date=date, trading=True, attempted=True, problems=problems or {}, late=late or {})

    def test_E111_quota_on_two_trading_evenings(self):
        hit = {"daily": ["E111"]}
        past = [self.rec("evening", "20261230", hit), self.rec("late", "20261230", hit), self.rec("morning", "20261231", hit)]
        self.assertTrue(faults.escalated("E111", "daily", self.rec("evening", "20261231"), past))
        self.assertFalse(faults.escalated("E111", "daily", self.rec("late", "20261231"), past))
        past[0] = self.rec("evening", "20261230")
        self.assertFalse(faults.escalated("E111", "daily", self.rec("evening", "20261231"), past))

    def test_E140_due_not_reached_by_next_evening(self):
        prev = self.rec("evening", "20261228", late={"shibor": dict(due="20261228", last="20261225")})
        still = self.rec("evening", "20261229", late={"shibor": dict(due="20261229", last="20261225")})
        caught_up = self.rec("evening", "20261229", late={"shibor": dict(due="20261229", last="20261228")})
        self.assertTrue(faults.escalated("E140", "shibor", still, [prev]))
        self.assertFalse(faults.escalated("E140", "shibor", caught_up, [prev]))
        self.assertFalse(faults.escalated("E140", "shibor", dict(still, slot="late"), [prev]))


if __name__ == "__main__":
    unittest.main()
