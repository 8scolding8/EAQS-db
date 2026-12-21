"""eaqs setup：requirements.lock 的解析和平台条件；记给启动器的解释器路径。"""
import contextlib
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

from ops import setup


class LockTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lock = Path(tmp.name) / "requirements.lock"
        patcher = mock.patch.object(setup, "LOCK", self.lock)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_markers_and_comments(self):
        other = "linux" if sys.platform == "win32" else "win32"
        self.lock.write_text(
            "# 注释\n\npandas==2.3.3\n"
            f'colorama==0.4.6 ; sys_platform == "{sys.platform}"\n'
            f'pywin32==311 ; sys_platform == "{other}"\n'
            f'uvloop==0.21.0 ; sys_platform != "{sys.platform}"\n'
            "requests==2.32.5  # 行尾注释\n", encoding="utf-8")
        self.assertEqual(setup.requirements(), [("pandas", "2.3.3"), ("colorama", "0.4.6"), ("requests", "2.32.5")])

    def test_bad_lines_rejected(self):
        for text in ("pandas>=2\n", "==1.0\n", 'x==1 ; python_version >= "3.13"\n'):
            with self.subTest(text=text):
                self.lock.write_text(text, encoding="utf-8")
                with self.assertRaises(ValueError):
                    setup.requirements()


class RepositoryLockTest(unittest.TestCase):
    def test_lock_is_pinned_and_unique(self):
        reqs = setup.requirements()
        names = [n.lower() for n, _ in reqs]
        self.assertGreater(len(reqs), 30)
        self.assertEqual(len(names), len(set(names)))
        for must in ("pandas", "pyarrow", "duckdb", "mcp", "requests"):
            self.assertIn(must, names)


class RecordTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.target = self.dir / "python.txt"
        for patcher in (mock.patch.dict(os.environ),
                        mock.patch.object(setup, "runtime", lambda *parts: self.dir.joinpath(*parts)),
                        mock.patch.object(setup, "_venv_python", lambda: self.dir / "no-venv" / "python")):
            patcher.start()
            self.addCleanup(patcher.stop)
        os.environ.pop("EAQS_PYTHON", None)

    def record(self, python):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            done = setup._record(python)
        return done, out.getvalue()

    def test_ascii_path_written_as_is(self):
        self.assertEqual(setup._launcher_path("/opt/py313/bin/python3"), "/opt/py313/bin/python3")
        done, _ = self.record("/opt/py313/bin/python3")
        self.assertTrue(done)
        self.assertEqual(self.target.read_text("utf-8").strip(), "/opt/py313/bin/python3")

    def test_non_ascii_path(self):
        exe = self.dir / "中文 目录" / "python.exe"
        exe.parent.mkdir()
        exe.write_bytes(b"")
        got = setup._launcher_path(exe)
        if os.name != "nt":
            self.assertEqual(got, str(exe))  # Linux、macOS 的启动器按字节读，不用改
        else:
            self.assertTrue(got is None or (got.isascii() and os.path.samefile(got, exe)), got)

    def test_unreadable_path_not_recorded(self):
        self.target.write_text("old\n", encoding="utf-8")
        with mock.patch.object(setup, "_launcher_path", lambda python: None):
            done, out = self.record("whatever")
        self.assertFalse(done)
        self.assertFalse(self.target.exists())
        self.assertIn(".venv", out)

    def test_recorded_even_with_env_python(self):
        # 交接文档让人只在第一次 setup 时设 EAQS_PYTHON；以后不设，启动器靠这个记录（S9 搬迁演练）
        os.environ["EAQS_PYTHON"] = "/opt/py313/bin/python3"
        self.assertEqual(self.record("/opt/py313/bin/python3")[0], True)
        self.assertEqual(self.target.read_text("utf-8").strip(), "/opt/py313/bin/python3")

    def test_not_needed_with_venv(self):
        venv = self.dir / "venv-python"
        venv.write_bytes(b"")
        with mock.patch.object(setup, "_venv_python", lambda: venv):
            self.assertEqual(self.record("/x/python3")[0], True)
        self.assertFalse(self.target.exists())


if __name__ == "__main__":
    unittest.main()
