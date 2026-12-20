"""eaqs timers（第二版计划第八节）：单元文件的写法和转义，只写文件时的 install / status / remove，
要启用时怎么调 systemctl，以及装不了的时候（E520、E401）。

不调真的 systemctl：只写文件的模式（--dir）不碰 systemd；要启用的那几条把 systemctl 换成假的。
这台机器有 systemd-analyze 时（Linux）顺带核对 OnCalendar 的写法和换算成 UTC 的时刻。
只用标准库，Linux 上没装依赖的 python3 也能跑：python3 -m unittest tests.ops.test_timers
"""
import contextlib
import io
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from eaqs_db import paths
from ops import timers
from ops.protocol import launcher

LINUX = sys.platform.startswith("linux")
UTC = {"morning": "00:30:00", "evening": "12:00:00", "late": "15:00:00"}  # 北京时间 08:30、20:00、23:00
TIMERS = tuple(f"eaqs-db-{slot}.timer" for slot in UTC)


def run(*argv):
    """→ (退出码, 最后一行, 全部输出)。"""
    with contextlib.redirect_stdout(io.StringIO()) as out:
        code = timers.main(list(argv))
    text = out.getvalue()
    return code, (text.strip().splitlines() or [""])[-1], text


class UnitText(unittest.TestCase):
    HOME = PurePosixPath("/srv/eaqs db/包")

    def test_three_slots_in_beijing_time(self):
        u = timers.units(self.HOME)
        self.assertEqual(sorted(u), sorted(f"eaqs-db-{s}.{k}" for s in UTC for k in ("service", "timer")))
        for slot, hhmm in (("morning", "08:30"), ("evening", "20:00"), ("late", "23:00")):
            with self.subTest(slot=slot):
                timer = u[f"eaqs-db-{slot}.timer"].splitlines()
                service = u[f"eaqs-db-{slot}.service"].splitlines()
                self.assertIn(f"OnCalendar=*-*-* {hhmm}:00 Asia/Shanghai", timer)
                self.assertIn("Persistent=true", timer)
                self.assertIn(f"Unit=eaqs-db-{slot}.service", timer)
                self.assertIn("WantedBy=timers.target", timer)
                self.assertIn("Type=oneshot", service)
                self.assertIn("WorkingDirectory=/srv/eaqs db/包", service)
                self.assertIn(f'ExecStart=/bin/sh "/srv/eaqs db/包/eaqs" job {slot}', service)

    def test_percent_and_dollar_escaped(self):
        u = timers.units(PurePosixPath("/srv/50%/a$b"))["eaqs-db-evening.service"].splitlines()
        self.assertIn("WorkingDirectory=/srv/50%%/a$b", u)
        self.assertIn('ExecStart=/bin/sh "/srv/50%%/a$$b/eaqs" job evening', u)

    def test_unsafe_paths(self):
        self.assertIsNone(timers.unsafe(self.HOME))
        for bad in ("srv/eaqs", "C:/eaqs", '/srv/a"b', "/srv/a'b", "/srv/a\\b", "/srv/a\tb", "/srv/a\nb"):
            with self.subTest(path=bad):
                self.assertIsNotNone(timers.unsafe(bad))


class Refusals(unittest.TestCase):
    def test_E520_only_linux(self):
        with mock.patch.object(timers, "sys", SimpleNamespace(platform="win32")), \
                mock.patch.object(timers, "systemctl", side_effect=AssertionError("不该调 systemctl")):
            code, last, _ = run("install")
        self.assertEqual(code, 4)
        self.assertTrue(last.startswith("EAQS HUMAN: E520 定时器只支持 Linux"), last)

    def test_E401_bundled_week_is_not_updated(self):
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.dict(os.environ, EAQS_DB_DIR=str(paths.HOME / "data")):
            code, last, _ = run("install", "--dir", folder)
            self.assertEqual(os.listdir(folder), [])
        self.assertEqual(code, 4)
        self.assertTrue(last.startswith("EAQS HUMAN: E401 数据根是包里自带的一周库"), last)


@unittest.skipUnless(LINUX, "单元文件里写的是 Linux 路径（以 / 开头）")
class OnLinux(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.home = base / "eaqs db" / "包"
        self.units = base / "units"
        (base / "db").mkdir()
        for patcher in (mock.patch.object(paths, "HOME", self.home),
                        mock.patch.dict(os.environ, EAQS_DB_DIR=str(base / "db"), XDG_CONFIG_HOME=str(base / "config"))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_files_only_install_status_remove(self):
        code, last, _ = run("install", "--dir", str(self.units))
        self.assertEqual(code, 0, last)
        self.assertTrue(last.startswith("EAQS OK timers：单元文件已写到"), last)
        self.assertEqual(len(list(self.units.iterdir())), 6)
        self.assertIn(f'ExecStart=/bin/sh "{self.home}/eaqs" job late',
                      (self.units / "eaqs-db-late.service").read_text("utf-8").splitlines())
        self.assertEqual(run("status", "--dir", str(self.units))[:2],
                         (0, "EAQS OK timers status：单元文件与这个包一致（没有检查 systemd）"))
        again = (3, f"EAQS NEXT: {launcher()} timers install")
        with mock.patch.object(paths, "HOME", self.home.parent / "搬到这里"):  # 包搬了位置，装着的单元还指向旧位置
            self.assertEqual(run("status", "--dir", str(self.units))[:2], again)
        (self.units / "eaqs-db-morning.timer").unlink()
        self.assertEqual(run("status", "--dir", str(self.units))[:2], again)
        self.assertEqual(run("remove", "--dir", str(self.units))[:2],
                         (0, "EAQS OK timers remove：删了 5 个单元文件（只删文件，没有调 systemd）"))
        self.assertEqual(list(self.units.iterdir()), [])

    def systemd(self, answers=None, fail=None):
        """假的 systemctl --user：记下调用；answers 给 is-enabled / is-active 的回答，fail 指定哪个子命令失败。"""
        calls = []

        def fake(*args):
            calls.append(args)
            if args[0] == fail:
                return 1, "Failed to connect to bus"
            return 0, (answers or {}).get(args[0], "")
        stack = contextlib.ExitStack()
        stack.enter_context(mock.patch.object(timers, "systemctl", fake))
        stack.enter_context(mock.patch.object(timers.shutil, "which", return_value="/usr/bin/systemctl"))
        return stack, calls

    def test_install_enables_three_timers(self):
        stack, calls = self.systemd()
        with stack, mock.patch.object(timers, "lingering", return_value=True):
            self.assertEqual(run("install")[:2], (0, "EAQS OK timers install：三个定时器已启用"))
        self.assertEqual(calls, [("daemon-reload",), ("enable", "--now", *TIMERS)])
        folder = Path(os.environ["XDG_CONFIG_HOME"]) / "systemd" / "user"
        self.assertEqual(len(list(folder.iterdir())), 6)

    def test_E520_no_linger_or_systemd_down(self):
        stack, _ = self.systemd()
        with stack, mock.patch.object(timers, "lingering", return_value=False):
            code, last, _ = run("install")
        self.assertEqual(code, 4)
        self.assertTrue(last.startswith("EAQS HUMAN: E520 定时器已装好，但没登录时不会触发"), last)
        stack, calls = self.systemd(fail="daemon-reload")
        with stack:
            code, last, _ = run("install")
        self.assertEqual(code, 4)
        self.assertTrue(last.startswith("EAQS HUMAN: E520 systemctl --user daemon-reload 失败"), last)
        self.assertEqual(calls, [("daemon-reload",)])

    def test_status_asks_reinstall_when_timer_inactive(self):
        run("install", "--dir", str(Path(os.environ["XDG_CONFIG_HOME"]) / "systemd" / "user"))
        stack, _ = self.systemd({"is-enabled": "enabled", "is-active": "active"})
        with stack, mock.patch.object(timers, "lingering", return_value=True):
            self.assertEqual(run("status")[:2], (0, "EAQS OK timers status：三个定时器都已启用"))
        stack, _ = self.systemd({"is-enabled": "enabled", "is-active": "inactive"})
        with stack, mock.patch.object(timers, "lingering", return_value=True):
            self.assertEqual(run("status")[:2], (3, f"EAQS NEXT: {launcher()} timers install"))


@unittest.skipUnless(shutil.which("systemd-analyze"), "这台机器没有 systemd-analyze")
class CalendarSyntax(unittest.TestCase):
    def test_oncalendar_means_beijing_time(self):
        """systemd 自己解析 OnCalendar：写法规范，按 UTC 算出来是北京时间减 8 小时（子进程设 TZ=UTC，不看本机时区）。"""
        u = timers.units(PurePosixPath("/srv/eaqs"))
        env = {**os.environ, "TZ": "UTC", "LC_ALL": "C"}
        for slot, utc in UTC.items():
            spec = next(x for x in u[f"eaqs-db-{slot}.timer"].splitlines() if x.startswith("OnCalendar="))
            spec = spec.split("=", 1)[1]
            r = subprocess.run(["systemd-analyze", "calendar", spec], capture_output=True, text=True, env=env, timeout=60)
            with self.subTest(slot=slot):
                self.assertEqual(r.returncode, 0, r.stderr[-300:])
                fields = dict((k.strip(), v.strip()) for k, v in (x.split(":", 1) for x in r.stdout.splitlines() if ":" in x))
                self.assertEqual(fields.get("Normalized form"), spec)
                self.assertRegex(fields.get("Next elapse", ""), rf" {utc} UTC$")


if __name__ == "__main__":
    unittest.main()
