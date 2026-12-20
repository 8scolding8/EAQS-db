"""入口 eaqs.py 和最后一行约定（EAQS OK / EAQS NEXT: / EAQS HUMAN:）。"""
import contextlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from ops import protocol

HOME = Path(__file__).resolve().parent.parent.parent
ENDINGS = {"OK": 0, "NEXT:": 3, "HUMAN:": 4}


def run(*args, **extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith("EAQS_") and k != "TUSHARE_TOKEN"}
    env.update(extra)
    return subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(HOME / "eaqs.py"), *args], cwd=HOME,
                          env=env, capture_output=True, encoding="utf-8", errors="replace", timeout=300)


def last_line(r):
    return (r.stdout.strip().splitlines() or [""])[-1]


class ProtocolTest(unittest.TestCase):
    def capture(self, fn, *args):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = fn(*args)
        return code, out.getvalue().strip().splitlines()[-1]

    def test_three_endings(self):
        self.assertEqual(self.capture(protocol.ok, "doctor 自检通过"), (0, "EAQS OK doctor 自检通过"))
        self.assertEqual(self.capture(protocol.next_step, "setup"), (3, f"EAQS NEXT: {protocol.launcher()} setup"))
        self.assertEqual(self.capture(protocol.human, "E101", "令牌文件缺失"), (4, "EAQS HUMAN: E101 令牌文件缺失"))

    def test_launcher_name(self):
        self.assertEqual(protocol.launcher(), "eaqs.cmd" if os.name == "nt" else "./eaqs")


class EntryTest(unittest.TestCase):
    def test_usage(self):
        r = run()
        self.assertEqual(r.returncode, 0)
        self.assertIn("用法：eaqs", r.stdout)

    def test_unknown_command(self):
        r = run("no-such-command")
        self.assertEqual(r.returncode, 2)
        self.assertIn("不认识的命令", r.stderr)

    def test_E401_relative_env_root_rejected(self):
        r = run("status", EAQS_DB_DIR="relative/db")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("须为绝对路径", r.stderr)

    def test_setup_check_ends_with_protocol_line(self):
        r = run("setup", "--check")  # 只检查，不记录、不安装
        last = last_line(r)
        self.assertRegex(last, r"^EAQS (OK |NEXT: |HUMAN: E\d{3} )", r.stdout)
        self.assertEqual(r.returncode, ENDINGS[last.split()[1]])

    def test_doctor_on_empty_data_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = run("doctor", EAQS_DB_DIR=str(Path(tmp) / "empty"))
        last = last_line(r)
        # 依赖与锁定版本不符时先给 NEXT setup；符合时应报数据根不完整
        if last.startswith("EAQS NEXT:"):
            self.assertEqual(last, f"EAQS NEXT: {protocol.launcher()} setup")
            self.assertEqual(r.returncode, 3)
        else:
            self.assertTrue(last.startswith("EAQS HUMAN: E401 数据根"), r.stdout)
            self.assertEqual(r.returncode, 4)


if __name__ == "__main__":
    unittest.main()
