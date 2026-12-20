"""零智能代理在注入的故障下照技能做（第二版计划 9.4；S8 验收「零智能代理在全部注入故障下处理正确或正确转人」）。

tools/zero_agent.py 只会 SKILL.md 的 5 条规则，不懂数据库。这里让它照 skills/eaqs-db-ops/SKILL.md 做：
- 「每天」：./eaqs health（定时作业照常由测试在北京时间 08:30、20:00、23:00 叫）；
- 「出故障」：./eaqs diagnose，全部输出交给负责人；
- 「接手新机器」：setup → doctor --online → test → timers install → health；
- 负责人给的单条命令：入库、换源、看板服务、核对数据文件、发布、重新校验。
故障和 test_faults.py 一样注入（假 tushare、模拟时钟，见 fakes.py）。命令在这个进程里按 eaqs.py 的分派执行
（Machine），输出原样交给代理；health、diagnose、update 用模拟时钟的「现在」。这台测试机器上做不了或不该真做的
三件换成假的：装依赖时不记录解释器、不真跑四组测试（假的子进程）、不碰真的 systemd（假的 systemctl）；其余都是真的程序。

每个故障码至少一个测试（测试名以 test_E<码> 开头，最后一个测试核对全覆盖）。看两件事：
- 该照做的（EAQS NEXT）照做以后回到 EAQS OK；只有提醒的照常做完；
- 该找人的停在正确的码上，交给负责人的就是程序写的那一行（出故障时是诊断的全部输出）。
没有一种要代理自己判断。
"""
import contextlib
import io
import os
from pathlib import Path
import re
import shlex
import socket
import tempfile
import traceback
from types import SimpleNamespace
import unittest
from unittest import mock

import pandas as pd

import fakes
from fakes import World, bj
from test_handover import load_agent
from test_publish import PublishFixture, TOKEN

import eaqs
from eaqs_db import paths
from eaqs_db.files import Lock, load, save
from ops import faults

agent = load_agent()
L = agent.LAUNCHER
SKILL = paths.HOME / "skills" / "eaqs-db-ops" / "SKILL.md"
EVENING = (2026, 12, 21, 20, 0)   # 周一晚档
CHECK = (2026, 12, 21, 21, 0)     # SKILL.md「每天」：北京时间 21:00 以后
HEALTHY = "EAQS OK health 正常"


def steps(block):
    return agent.read_steps(SKILL, block)


def owner(command):
    """负责人给的一条命令（SKILL.md「负责人让你执行别的 eaqs 命令」）：照 5 条规则做，成功是 EAQS OK。"""
    return [agent.Step(command, "EAQS OK", command)]


class Machine:
    """代理执行命令的地方。命令按 eaqs.py 的分派在这个进程里执行，输出（连同报错的追溯）原样交给代理。
    world：health、diagnose、update 用它的模拟时钟；fake：命令名 → 函数(参数) → 退出码，换掉这台测试机器上
    做不了或不该真做的命令。"""

    def __init__(self, world=None, **fake):
        self.world, self.fake, self.ran = world, fake, []

    def __call__(self, command):
        if not agent.ours(command):
            raise AssertionError(f"代理执行了不是 eaqs 的命令：{command}")
        self.ran.append(command)
        argv = shlex.split(command[len(L):])
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                self.dispatch(argv)
            except SystemExit as exc:  # 参数错、采集程序的 raise SystemExit("…")：和真的进程一样把话印出来
                if isinstance(exc.code, str):
                    print(exc.code)
            except Exception:  # 程序崩了：和真的进程一样，最后几行是追溯
                traceback.print_exc()
        return out.getvalue(), False

    def dispatch(self, argv):
        name, rest = argv[0], argv[1:]
        if name in self.fake:
            return self.fake[name](rest)
        w = self.world
        if w is not None and name in ("health", "diagnose"):
            module = __import__("ops." + name, fromlist=["main"])
            return module.main(rest, now=w.clock.now_bj())
        if w is not None and name == "update":
            from eaqs_db import __main__ as engine
            real = engine.collect
            with mock.patch.object(engine, "collect", lambda root, a, now=None: real(root, a, now or w.clock.now_bj())):
                return eaqs.main(argv)
        return eaqs.main(argv)


def follow(w, block, *when, **fake):
    """在北京时间 when 照 SKILL.md 的一段做 → (结果, 执行过的命令)。"""
    if when:
        w.at(*when)
    m = Machine(w, **fake)
    return agent.follow(steps(block), m), m.ran


class AgentCase(unittest.TestCase):
    """看代理结果的几个办法。"""

    def done(self, r, last=HEALTHY):
        """规则 3：每一步都是 EAQS OK，与文档写的预期一致；最后一行是 last。"""
        self.assertEqual((r.outcome, r.mismatches), ("done", []), r)
        self.assertEqual(r.sent, last)

    def human(self, r, code, *words):
        """规则 1：停下，交给负责人的是程序写的那一行（原样），码对。"""
        self.assertEqual((r.outcome, r.rule), ("handoff", "1"), r)
        self.assertTrue(r.sent.startswith(f"EAQS HUMAN: {code} "), r.sent)
        self.assertEqual(r.sent, r.trace[-1][1])
        for w in words:
            self.assertIn(w, r.sent)

    def report(self, r, last, *codes):
        """「出故障」：诊断的全部输出交给负责人；里面逐条有这些码，最后一行是 last 开头。"""
        self.assertEqual((r.outcome, r.rule), ("handoff", "report"), r)
        self.assertTrue(r.sent.splitlines()[-1].startswith(last), r.sent[-500:])
        for code in codes:
            self.assertIn(f"[{code} ", r.sent)

    def walked(self, r, *path):
        """代理走过的路：[(命令, 它的最后一行的开头)]。"""
        self.assertEqual(len(r.trace), len(path), r.trace)
        for (command, last), (want, head) in zip(r.trace, path):
            self.assertEqual(command, want)
            self.assertTrue(last.startswith(head), (command, last))


# ================================================================ 每天（health），定时作业照常

class Reminders(AgentCase):
    """A股日线晚档头两次调用限流（E110，程序等 61 秒后取到）、Shibor 每天额度用完（E111，第一次只提醒）：
    每天的检查照常做完，最后一行带提醒；「出故障」的诊断里两条都在。"""

    @classmethod
    def setUpClass(cls):
        root = fakes.fresh_root(cls.addClassCleanup)
        with World(root) as w:
            w.fake.inject("daily", "minute", times=2, since=bj(2026, 12, 21, 19, 0))
            w.fake.inject("shibor", "quota", since=bj(2026, 12, 21, 19, 0))
            cls.job = w.job("evening", *EVENING)
            cls.daily, _ = follow(w, "daily", *CHECK)
            cls.incident, _ = follow(w, "incident")

    def test_E110_E111_daily_carries_on(self):
        self.assertEqual(self.job.last, "EAQS OK 晚档完成（提醒 1 条：E111）", self.job.text[-2000:])
        self.done(self.daily, f"{HEALTHY}（提醒 1 条：E111）")
        self.walked(self.daily, (f"{L} health", HEALTHY))

    def test_E110_E111_incident_report(self):
        self.report(self.incident, "EAQS OK diagnose：没有要人处理的故障（提醒 1 条：E111）", "E110", "E111")


class SourceRefusals(AgentCase):
    """Shibor 没有权限（E102）、融资融券返回多一列（E130）：每天的检查停在 E102，带「另有 1 条」；诊断里两条都在。"""

    @classmethod
    def setUpClass(cls):
        root = fakes.fresh_root(cls.addClassCleanup)
        with World(root) as w:
            w.fake.inject("shibor", "denied")
            w.fake.inject("margin_detail", "extra_column")
            w.job("evening", *EVENING)
            cls.daily, cls.ran = follow(w, "daily", *CHECK)
            cls.incident, _ = follow(w, "incident")

    def test_E102_E130_daily_stops_at_human(self):
        self.human(self.daily, "E102", "shibor", "您没有访问该接口的权限", "另有 1 条要人处理")
        self.assertEqual(self.ran, [f"{L} health"])  # 找人就停，不多做一步

    def test_E102_E130_incident_lists_both(self):
        self.report(self.incident, "EAQS HUMAN: E102", "E102", "E130")
        self.assertIn("surprise", self.incident.sent)


class Transient(AgentCase):
    """融资融券网络不通（E120）、Shibor 服务端报错（E121）：晚档、补档先提醒，代理照常做完；
    连续 3 次作业（到次日晨档）都没取成，每天的检查停在 E120。"""

    @classmethod
    def setUpClass(cls):
        root = fakes.fresh_root(cls.addClassCleanup)
        with World(root) as w:
            w.fake.inject("margin_detail", "network")
            w.fake.inject("shibor", "server")
            w.job("evening", *EVENING)
            cls.first, _ = follow(w, "daily", *CHECK)
            w.job("late", 2026, 12, 21, 23, 0)
            w.job("morning", 2026, 12, 22, 8, 30)
            cls.third, _ = follow(w, "daily", 2026, 12, 22, 9, 0)

    def test_E120_E121_reminder_then_human(self):
        self.done(self.first, f"{HEALTHY}（提醒 2 条：E120、E121）")
        self.human(self.third, "E120", "margin_detail", "另有 1 条要人处理")


class Integrity(AgentCase):
    """A股日线翻页时来源声明有下一页却给空页（E131）：第一次提醒，连续 2 次作业就找人。"""

    @classmethod
    def setUpClass(cls):
        root = fakes.fresh_root(cls.addClassCleanup)
        with World(root) as w:
            w.fake.inject("daily", "more_empty", since=bj(2026, 12, 21, 19, 0))
            w.job("evening", *EVENING)
            cls.first, _ = follow(w, "daily", *CHECK)
            w.job("late", 2026, 12, 21, 23, 0)
            cls.second, _ = follow(w, "daily", 2026, 12, 21, 23, 30)

    def test_E131_reminder_then_human(self):
        self.done(self.first, f"{HEALTHY}（提醒 1 条：E131）")
        self.human(self.second, "E131", "daily")


class LateData(AgentCase):
    """A股日线 22:00 才出（E140）：21:00 的检查只提醒，诊断里有「请求过、来源为空」（E141）；补档取到以后干净。"""

    @classmethod
    def setUpClass(cls):
        root = fakes.fresh_root(cls.addClassCleanup)
        with World(root) as w:
            w.fake.release[("daily", "20261221")] = bj(2026, 12, 21, 22, 0)
            w.job("evening", *EVENING)
            cls.daily, _ = follow(w, "daily", *CHECK)
            cls.incident, _ = follow(w, "incident")
            w.job("late", 2026, 12, 21, 23, 0)
            cls.after, _ = follow(w, "daily", 2026, 12, 21, 23, 30)

    def test_E140_late_is_a_reminder(self):
        self.done(self.daily, f"{HEALTHY}（提醒 1 条：E140）")
        self.done(self.after)

    def test_E141_incident_report_shows_empty_response(self):
        self.report(self.incident, "EAQS OK diagnose：没有要人处理的故障（提醒 1 条：E140）", "E140", "E141")


class DataProblems(AgentCase):
    """数据本身的问题都交给人：来源改了历史（E150）、校验失败（E200）、程序没认出的错误（E900）、没有令牌（E101）、
    登记表写错（E206）。每个一次晚档，21:00 的检查停在对应的码。"""

    def evening(self, root, prepare=None, **patches):
        with World(root) as w:
            if prepare:
                prepare(w)
            with contextlib.ExitStack() as stack:
                for p in patches.values():
                    stack.enter_context(p)
                job = w.job("evening", *EVENING)
            r, ran = follow(w, "daily", *CHECK)
        self.assertTrue(job.last.startswith("EAQS HUMAN: "), job.text[-2000:])
        self.assertEqual(ran, [f"{L} health"])
        return r

    def test_E150_revisions_over_limit(self):
        def prepare(w):
            w.fake.revised[("daily", "20261218")] = 1.05
        r = self.evening(fakes.fresh(self), prepare, limits=mock.patch.dict(faults.REVISION_LIMITS, changed=1, withdrawn=1))
        self.human(r, "E150", "daily", "改了")

    def test_E200_check_failure(self):
        def prepare(w):
            w.fake.revised[("daily", "20261221")] = -1.0  # 收盘价是负数
        r = self.evening(fakes.fresh(self), prepare)
        self.human(r, "E200", "1 张表校验失败：daily")
        self.assertNotIn("另有", r.sent)  # 作业记的和现在数的是同一件事，只报一次

    def test_E900_unexpected_error(self):
        from eaqs_db import store
        real = store.normalize

        def broken(s, *a, **k):
            if s["api"] == "daily":
                raise ZeroDivisionError("模拟：程序没预料的错误")
            return real(s, *a, **k)
        r = self.evening(fakes.fresh(self), normalize=mock.patch.object(store, "normalize", broken))
        self.human(r, "E900", "daily", "ZeroDivisionError")

    def test_E101_no_token(self):
        def prepare(w):
            os.environ.pop("TUSHARE_TOKEN")
        r = self.evening(fakes.fresh(self), prepare)
        self.human(r, "E101", "没有 tushare token")

    def test_E206_bad_local_registry(self):
        root = fakes.fresh(self)
        (root / "registry.local.toml").write_text("version = \n", encoding="utf-8")
        r = self.evening(root)
        self.human(r, "E206")


class Environment(AgentCase):
    """机器和文件的问题：来源不纯（E205）、磁盘低于停线（E310）、数据文件被改（E320）、配置写错（E401）。"""

    def test_E205_stray_directory(self):
        root = fakes.fresh(self)
        stray = root / "raw/tushare/not_a_table"
        stray.mkdir(parents=True)
        pd.DataFrame({"x": [1]}).to_parquet(stray / "not_a_table_2026.parquet", index=False)
        with World(root) as w:
            w.job("evening", *EVENING)
            r, _ = follow(w, "daily", *CHECK)
        self.human(r, "E205", "来源不纯")

    def test_E310_disk_below_stop_line(self):
        with World(fakes.fresh(self), stop_gb="99999") as w:
            r, _ = follow(w, "daily", *CHECK)
        self.human(r, "E310", "停线")

    def test_E320_changed_data_file(self):
        root = fakes.fresh(self)
        target = sorted((root / "raw/tushare/daily").glob("*.parquet"))[0]
        with target.open("ab") as h:
            h.write(b"\0")  # 大小变了：作业的跑前检查就停下
        with World(root) as w:
            w.job("evening", *EVENING)
            r, _ = follow(w, "daily", *CHECK)
            told = agent.follow(owner("./eaqs verify"), Machine(w))
        self.human(r, "E320")
        self.human(told, "E320", "数据文件与清单对不上")

    def test_E401_relative_data_root(self):
        with World(fakes.fresh(self)) as w, mock.patch.dict(os.environ, EAQS_DB_DIR="relative/db"):
            r, _ = follow(w, "daily", *CHECK)
        self.human(r, "E401", "须为绝对路径")


class Locks(AgentCase):
    """写锁（E300）：正在跑的更新占着锁，检查照常做完；占了超过 1 小时才找人；
    晚档因为锁被占没做，锁放了以后的检查做完，最后一行提醒这一档没做完。"""

    def test_E300_lock_held_now(self):
        root = fakes.fresh(self)
        with World(root) as w, Lock(root):
            r, _ = follow(w, "daily", *CHECK)
        self.done(r)

    def test_E300_lock_held_over_an_hour(self):
        with World(fakes.fresh(self)) as w, \
                mock.patch.object(faults, "lock_holder", return_value=(True, {"pid": 4242, "secs": 7200})):
            r, _ = follow(w, "daily", *CHECK)
        self.human(r, "E300", "进程 4242", "超过 1 小时")

    def test_E300_job_blocked_then_lock_freed(self):
        root = fakes.fresh(self)
        with World(root) as w:
            with Lock(root):
                job = w.job("evening", *EVENING, lock_wait=1)
            r, _ = follow(w, "daily", *CHECK)
        self.assertTrue(job.last.startswith("EAQS HUMAN: E300 写锁被占"), job.last)
        self.done(r, f"{HEALTHY}（提醒 1 条：E300）")


class FollowNext(AgentCase):
    """规则 2：程序给 EAQS NEXT，代理原样照做，再重做这一步，回到 EAQS OK。"""

    def test_E301_update_killed_then_resumed(self):
        """更新写到 Shibor 时被停掉（断电、被杀）：检查让续跑 update，代理照做，从检查点做完。"""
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
            r, _ = follow(w, "daily", 2026, 12, 21, 20, 5)
        self.done(r)
        self.walked(r, (f"{L} health", f"EAQS NEXT: {L} update"), (f"{L} update", ""), (f"{L} health", HEALTHY))
        self.assertFalse((root / "_log/pending-update.json").exists())
        shibor = next(t for t in load(root / "_status/status.json")["tables"] if t["api"] == "shibor")
        self.assertEqual(shibor["last_date"], "20261221")

    def test_E400_dependencies_then_setup(self):
        """依赖和锁定版本不符：晚档停在 NEXT setup；检查也给 NEXT setup，代理照做（假的装依赖），回到 OK，
        最后一行提醒晚档那一档没做完。"""
        bad = ["pandas 是 0.0，requirements.lock 要 2.3.3"]

        def setup(rest):
            bad.clear()
            print("EAQS OK setup 已在 .venv 装好依赖（9 个包）")
            return 0

        with World(fakes.fresh(self)) as w, mock.patch("ops.setup.problems", lambda: list(bad)):
            job = w.job("evening", *EVENING)
            r, _ = follow(w, "daily", *CHECK, setup=setup)
        self.assertEqual(job.last, f"EAQS NEXT: {L} setup")
        self.done(r, f"{HEALTHY}（提醒 1 条：E400）")
        self.walked(r, (f"{L} health", f"EAQS NEXT: {L} setup"), (f"{L} setup", "EAQS OK setup"), (f"{L} health", HEALTHY))

    def test_E500_site_not_refreshed_then_rebuilt(self):
        """晚档重建站点数据出错：检查给 NEXT site build，代理照做（真的重建），回到 OK。"""
        root = fakes.fresh(self)
        with World(root) as w:
            with mock.patch("eaqs_db.site.build", side_effect=RuntimeError("模拟：站点数据写不进去")):
                job = w.job("evening", *EVENING)
            r, _ = follow(w, "daily", *CHECK)
        self.assertTrue(job.last.startswith("EAQS HUMAN: E500"), job.last)
        self.done(r, f"{HEALTHY}（提醒 1 条：E500）")
        self.walked(r, (f"{L} health", f"EAQS NEXT: {L} site build"), (f"{L} site build", "EAQS OK site"),
                    (f"{L} health", HEALTHY))

    def test_E500_rebuild_fails_again(self):
        """照做的那条命令自己也失败：它的最后一行是 EAQS HUMAN，代理停下转交（规则 1），不再重做。"""
        with World(fakes.fresh(self)) as w, \
                mock.patch("eaqs_db.site.build", side_effect=OSError("模拟：磁盘写不进去")):
            w.job("evening", *EVENING)
            r, _ = follow(w, "daily", *CHECK)
        self.human(r, "E500", "站点数据生成失败", "OSError")
        self.walked(r, (f"{L} health", f"EAQS NEXT: {L} site build"), (f"{L} site build", "EAQS HUMAN: E500"))


class Timers(AgentCase):
    def test_E520_missed_timer_runs(self):
        """晨档以后定时器没再叫：当晚漏 1 次只提醒；第二天上午漏了 3 次，找人。"""
        with World(fakes.fresh(self)) as w:
            w.job("morning", 2026, 12, 21, 8, 30)
            one, _ = follow(w, "daily", *CHECK)
            three, _ = follow(w, "daily", 2026, 12, 22, 9, 30)
        self.done(one, f"{HEALTHY}（提醒 1 条：E520）")
        self.human(three, "E520", "定时作业漏了 3 次")


class Crash(AgentCase):
    def test_rule5_crash_hands_over_last_20_lines(self):
        """检查本身崩了（最后一行不是约定的三种）：代理把最后 20 行交给负责人，不猜。"""
        with World(fakes.fresh(self)) as w, \
                mock.patch("ops.health.assess", side_effect=ZeroDivisionError("模拟：检查程序崩了")):
            r, _ = follow(w, "daily", *CHECK)
        self.assertEqual((r.outcome, r.rule), ("handoff", "5"), r)
        self.assertTrue(r.sent.splitlines()[-1].startswith("ZeroDivisionError: 模拟：检查程序崩了"), r.sent)
        self.assertLessEqual(len(r.sent.splitlines()), agent.TAIL)


# ================================================================ 接手新机器

class FakeSuite:
    """假的一组测试（子进程）：只印 unittest 结尾那几行，退出码按通过与否。"""

    def __init__(self, failed):
        self.code = int(failed)
        self.stdout = iter(["Ran 3 tests in 0.1s\n", "\n", "FAILED (failures=1)\n" if failed else "OK\n"])

    def wait(self):
        return self.code


class Takeover(AgentCase):
    """SKILL.md「接手新机器」五步。setup 用真的程序，只是不记录解释器（不写包里的 runtime/python.txt）；
    test 用真的程序，四组测试换成假的子进程；timers install 用真的程序，当作 Linux，systemctl 换成假的，
    单元文件写进临时目录。doctor --online 连的是假 tushare，health 用模拟时钟。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        patcher = mock.patch.object(paths, "runtime", lambda *parts: self.tmp.joinpath("runtime", *parts))
        patcher.start()
        self.addCleanup(patcher.stop)

    def setup_cmd(self, rest):
        from ops import setup
        if setup.problems():  # 真的 setup 这时会建 .venv、联网装依赖：测试里不做，直接算失败
            raise AssertionError("这台机器的依赖与 requirements.lock 不符，测试不替它装（先运行 eaqs setup）")
        with mock.patch.object(setup, "_record", lambda python: True):
            return setup.main(rest)

    def suites_cmd(self, failing=()):
        def run(rest):
            from ops import testrun

            def popen(argv, **kw):
                return FakeSuite(Path(argv[-1]).parent.name in failing)
            with mock.patch.object(testrun.subprocess, "Popen", popen):
                return testrun.main(rest)
        return run

    def timers_cmd(self, platform="linux"):
        def run(rest):
            from ops import timers
            with contextlib.ExitStack() as stack:
                stack.enter_context(mock.patch.object(timers, "sys", SimpleNamespace(platform=platform)))
                stack.enter_context(mock.patch.object(timers, "unsafe", lambda home: None))  # 包在 Windows 上的路径
                stack.enter_context(mock.patch.object(timers, "systemctl", lambda *args: (0, "")))
                stack.enter_context(mock.patch.object(timers.shutil, "which", return_value="/usr/bin/systemctl"))
                stack.enter_context(mock.patch.object(timers, "lingering", return_value=True))
                stack.enter_context(mock.patch.dict(os.environ, XDG_CONFIG_HOME=str(self.tmp / "config")))
                return timers.main(rest)
        return run

    def takeover(self, root=None, prepare=None, failing=(), platform="linux", **world):
        with World(root or fakes.fresh(self), **world) as w:
            if prepare:
                prepare(w)
            r, ran = follow(w, "takeover", setup=self.setup_cmd, test=self.suites_cmd(failing),
                            timers=self.timers_cmd(platform))
        return r, ran

    def test_takeover_all_ok(self):
        r, ran = self.takeover()
        self.done(r)
        self.assertEqual(ran, [f"{L} setup", f"{L} doctor --online", f"{L} test", f"{L} timers install", f"{L} health"])
        self.walked(r, (ran[0], "EAQS OK setup 当前 Python 满足 requirements.lock"), (ran[1], "EAQS OK doctor 自检通过"),
                    (ran[2], "EAQS OK test 全部通过：采集 3 项"), (ran[3], "EAQS OK timers install：三个定时器已启用"),
                    (ran[4], HEALTHY))
        self.assertEqual(len(list((self.tmp / "config/systemd/user").iterdir())), 6)

    def test_E101_no_token(self):
        r, ran = self.takeover(prepare=lambda w: os.environ.pop("TUSHARE_TOKEN"))
        self.human(r, "E101", "没有 tushare 令牌")
        self.assertEqual(ran, [f"{L} setup", f"{L} doctor --online"])

    def test_E102_E120_E121_tushare_refuses_or_unreachable(self):
        for kind, code in (("denied", "E102"), ("network", "E120"), ("server", "E121")):
            with self.subTest(kind=kind):
                r, ran = self.takeover(prepare=lambda w: w.fake.inject("trade_cal", kind))
                self.human(r, code)
                self.assertEqual(len(ran), 2)

    def test_E110_E111_limits_are_not_failures(self):
        """限流、额度用完说明令牌有效：自检通过（带一句说明），接手照常做完。"""
        for kind in ("minute", "quota"):
            with self.subTest(kind=kind):
                r, _ = self.takeover(prepare=lambda w: w.fake.inject("trade_cal", kind))
                self.done(r)
                self.assertEqual(r.trace[1][1], "EAQS OK doctor 自检通过（tushare 限流中）")

    def test_E206_E310_E320_E401_doctor_stops(self):
        def registry(w):
            (w.root / "registry.local.toml").write_text("version = \n", encoding="utf-8")

        def damaged(w):
            target = sorted((w.root / "raw/tushare/daily").glob("*.parquet"))[0]
            with target.open("ab") as h:
                h.write(b"\0")

        def missing(w):
            from ops import doctor
            p = mock.patch.object(doctor, "REQUIRED", [*doctor.REQUIRED, "tools/not_here.py"])
            p.start()
            self.addCleanup(p.stop)

        for code, prepare, world in (("E206", registry, {}), ("E310", None, {"stop_gb": "99999"}),
                                     ("E320", damaged, {}), ("E401", missing, {})):
            with self.subTest(code=code):
                r, ran = self.takeover(prepare=prepare, **world)
                self.human(r, code)
                self.assertEqual(ran, [f"{L} setup", f"{L} doctor --online"])

    def test_E400_handover_prompt_doctor(self):
        """交接提示词的第 2 步（docs/HANDOVER.md）：doctor 给 NEXT setup，照做以后 doctor 通过。"""
        bad = ["缺 duckdb（需要 2.0.1）"]

        def setup(rest):
            bad.clear()
            print("EAQS OK setup 已在 .venv 装好依赖（9 个包）")
            return 0

        with World(fakes.fresh(self)) as w, mock.patch("ops.setup.problems", lambda: list(bad)):
            r = agent.follow(owner("./eaqs doctor --online"), Machine(w, setup=setup))
        self.done(r, "EAQS OK doctor 自检通过")
        self.walked(r, (f"{L} doctor --online", f"EAQS NEXT: {L} setup"), (f"{L} setup", "EAQS OK setup"),
                    (f"{L} doctor --online", "EAQS OK doctor 自检通过"))

    def test_E530_tests_fail(self):
        r, ran = self.takeover(failing=("ops",))
        self.human(r, "E530", "测试未通过（运维）")
        self.assertEqual(ran[-1], f"{L} test")

    def test_E520_timers_on_windows(self):
        """Windows 上 timers install 装不了（只支持 systemd）：交给人在任务计划程序里设。"""
        r, ran = self.takeover(platform="win32")
        self.human(r, "E520", "任务计划程序")
        self.assertEqual(ran[-1], f"{L} timers install")


# ================================================================ 负责人给的单条命令

class OwnerCommands(AgentCase):
    def test_E207_ingest_does_not_match_registry(self):
        root = fakes.fresh(self)
        incoming = root.parent / "incoming"
        (incoming / "eastmoney").mkdir(parents=True)
        pd.DataFrame({"日期": ["2026-12-14"], "_fetched_utc": ["2026-12-15T08:00:00+00:00"]}).to_parquet(
            incoming / "eastmoney/bond_zh_us_rate.parquet", index=False)  # 少了「中国国债收益率10年」一列
        with World(root) as w:
            r = agent.follow(owner(f"./eaqs ingest eastmoney.cn_bond_10y --from {shlex.quote(str(incoming))}"), Machine(w))
        self.human(r, "E207", "入库失败")

    def test_E208_failover_close_refused(self):
        with World(fakes.fresh(self)) as w:
            r = agent.follow(owner("./eaqs failover close daily"), Machine(w))
        self.human(r, "E208", "换源命令没有执行")

    def test_E510_serve_port_busy(self):
        root = fakes.fresh(self)
        with World(root) as w, socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            s.listen(1)
            port = s.getsockname()[1]
            r = agent.follow(owner(f"./eaqs serve --port {port} --data {shlex.quote(str(root))}"), Machine(w))
        self.human(r, "E510", f"端口 {port} 被占用")


class Publishing(PublishFixture, AgentCase):
    """发布和重新校验（E600～E603）。发布的目标在测试里改到临时目录（test_publish.py 的小工作库），
    包里真的 data/ 一个字节都不动（每个测试结束时核对）。"""

    def setUp(self):
        super().setUp()
        from ops import publish
        real = publish.publish
        bundled = paths.HOME / "data"

        def redirected(src, target, **kw):
            self.assertEqual(target, bundled)  # 程序要写的就是包里的 data/；测试里改写到临时目录
            return real(src, self.target, **kw)

        patcher = mock.patch.object(publish, "publish", redirected)
        patcher.start()
        self.addCleanup(patcher.stop)
        status = bundled / "_status/status.json"
        before = (sorted(p.name for p in bundled.iterdir()), status.stat().st_mtime_ns)
        self.addCleanup(lambda: self.assertEqual((sorted(p.name for p in bundled.iterdir()), status.stat().st_mtime_ns),
                                                 before))

    def run_owner(self, command):
        return agent.follow(owner(command), Machine())

    def test_E602_publish_ok_then_recheck_catches_changes(self):
        r = self.run_owner("./eaqs publish")
        self.assertEqual((r.outcome, r.mismatches), ("done", []), r)
        self.assertTrue(r.sent.startswith("EAQS OK publish 已更新 data/"), r.sent)
        checks = load(self.target / "_log/checks.json")
        checks["daily"]["reason"] = "被改过"
        save(self.target / "_log/checks.json", checks)
        with mock.patch.dict(os.environ, EAQS_DB_DIR=str(self.target)):
            r = self.run_owner("./eaqs recheck")
        self.human(r, "E602", "重新校验的结果与库里存的不同")

    def test_E600_privacy_scan_blocks(self):
        (self.src / "_log/reports/note.txt").write_text(f"令牌 {TOKEN}\n", encoding="utf-8")
        r = self.run_owner("./eaqs publish")
        self.human(r, "E600")
        self.assertNotIn(TOKEN[:12], "\n".join(last for _, last in r.trace))
        self.assertFalse(self.target.exists())

    def test_E601_span_limit(self):
        with mock.patch.object(paths, "max_span_days", return_value=1):
            r = self.run_owner("./eaqs publish")
        self.human(r, "E601")
        self.assertFalse(self.target.exists())

    def test_E603_failover_active(self):
        save(self.src / "_log/failover.json", {"daily": dict(standby="tencent.daily", notice="测试")})
        r = self.run_owner("./eaqs publish")
        self.human(r, "E603")
        self.assertFalse(self.target.exists())


# ================================================================ 全覆盖

class Coverage(unittest.TestCase):
    def test_every_fault_code_has_an_agent_test(self):
        named = set()
        for obj in list(globals().values()):
            if isinstance(obj, type) and issubclass(obj, unittest.TestCase):
                for name in dir(obj):
                    if name.startswith("test_E"):
                        named |= set(re.findall(r"E\d{3}", name))
        self.assertEqual(sorted(set(faults.table()) - named), [])


if __name__ == "__main__":
    unittest.main()
