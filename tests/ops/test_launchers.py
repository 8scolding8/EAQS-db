"""启动器（Windows 测 eaqs.cmd，Linux、macOS 测 eaqs）选解释器的顺序：
EAQS_PYTHON → 包里的 .venv → setup 记下的解释器（那个文件还在才用）→ 系统的 py -3.13 / python3。

在临时目录里搭一个假的包：拷入启动器，放一个只打印解释器路径和参数的假 eaqs.py。
后备解释器用 PATH 最前面的假 py.cmd（Windows）或假 python3（其他系统），不会调用系统里真的后备。
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

HOME = Path(__file__).resolve().parent.parent.parent
WINDOWS = os.name == "nt"
FAKE_MAIN = 'import sys\nprint("EAQS-PY", sys.executable)\nprint("EAQS-ARGS", " ".join(sys.argv[1:]))\n'
FALLBACK = "EAQS-PY FALLBACK py -3.13 -I -B -X utf8" if WINDOWS else "EAQS-PY FALLBACK python3 -I -B -X utf8"


class LauncherTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bin = self.root / "fakebin"
        self.bin.mkdir()
        if WINDOWS:
            (self.bin / "py.cmd").write_bytes(b"@echo EAQS-PY FALLBACK py %*\r\n")
        else:
            fake = self.bin / "python3"
            fake.write_text('#!/bin/sh\necho "EAQS-PY FALLBACK python3 $*"\n', encoding="utf-8")
            fake.chmod(0o755)

    def package(self, name="pkg"):
        home = self.root / name
        (home / "runtime").mkdir(parents=True)
        launcher = "eaqs.cmd" if WINDOWS else "eaqs"
        shutil.copyfile(HOME / launcher, home / launcher)
        (home / launcher).chmod(0o755)
        (home / "eaqs.py").write_text(FAKE_MAIN, encoding="utf-8")
        return home

    def record(self, home, python):
        (home / "runtime" / "python.txt").write_text(f"{python}\n", encoding="utf-8")

    def launch(self, home, **extra):
        env = {k: v for k, v in os.environ.items() if not k.startswith("EAQS_") and k != "TUSHARE_TOKEN"}
        env["PATH"] = str(self.bin) + os.pathsep + env.get("PATH", "")
        env.update(extra)
        cmd = ["cmd", "/d", "/c", str(home / "eaqs.cmd"), "hello"] if WINDOWS else [str(home / "eaqs"), "hello"]
        r = subprocess.run(cmd, cwd=self.root, env=env, capture_output=True, encoding="utf-8", errors="replace",
                           timeout=120)
        return r.stdout + r.stderr

    def test_recorded_interpreter_is_used(self):
        home = self.package()
        self.record(home, sys.executable)
        out = self.launch(home)
        self.assertIn(f"EAQS-PY {sys.executable}", out)
        self.assertIn("EAQS-ARGS hello", out)

    def test_stale_record_falls_back(self):
        # 整个文件夹从别的机器拷来时，记下的解释器在这台机器上不存在
        home = self.package()
        self.record(home, home / "gone" / ("python.exe" if WINDOWS else "python"))
        out = self.launch(home)
        self.assertIn(FALLBACK, out)

    def test_no_record_falls_back(self):
        out = self.launch(self.package())
        self.assertIn(FALLBACK, out)

    def test_env_python_wins(self):
        home = self.package()
        self.record(home, home / "gone" / "python")
        out = self.launch(home, EAQS_PYTHON=sys.executable)
        self.assertIn(f"EAQS-PY {sys.executable}", out)

    def test_folder_name_with_spaces_and_chinese(self):
        home = self.package("行情 数据库 EAQS")
        self.record(home, sys.executable)
        out = self.launch(home)
        self.assertIn(f"EAQS-PY {sys.executable}", out)
        self.assertIn("EAQS-ARGS hello", out)


if __name__ == "__main__":
    unittest.main()
