"""路径与配置（eaqs_db/paths.py）：包根、两层配置合并、相对路径、环境变量覆盖、停线、给人看的路径。"""
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import tempfile
import tomllib
import unittest
from unittest import mock

from eaqs_db import paths


class HomeTest(unittest.TestCase):
    def test_home_is_package_root(self):
        self.assertTrue((paths.HOME / "eaqs.py").is_file())
        self.assertTrue((paths.HOME / "eaqs_db" / "paths.py").is_file())

    def test_shared_config_has_only_relative_paths(self):
        with (paths.HOME / "config" / "eaqs.toml").open("rb") as h:
            cfg = tomllib.load(h)
        for section, key in (("paths", "db"), ("paths", "runtime"), ("tushare", "token_file")):
            value = cfg[section][key]
            with self.subTest(key=f"{section}.{key}"):
                self.assertTrue(value)
                self.assertFalse(PureWindowsPath(value).is_absolute() or PureWindowsPath(value).drive)
                self.assertFalse(PurePosixPath(value).is_absolute())


class PathsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "包 根"
        (self.home / "config").mkdir(parents=True)
        for patcher in (mock.patch.object(paths, "HOME", self.home), mock.patch.dict(os.environ)):
            patcher.start()
            self.addCleanup(patcher.stop)
        os.environ.pop("EAQS_DB_DIR", None)
        os.environ.pop("EAQS_STOP_GB", None)  # eaqs test 给子进程设了 1 GB；这里测配置本身
        paths.config.cache_clear()
        self.addCleanup(paths.config.cache_clear)

    def write(self, name, text):
        (self.home / "config" / name).write_text(text, encoding="utf-8")
        paths.config.cache_clear()

    def test_defaults_without_config(self):
        self.assertEqual(paths.data_root(), self.home / "data")
        self.assertEqual(paths.runtime("tmp"), self.home / "runtime" / "tmp")
        self.assertIsNone(paths.token_file())
        self.assertIsNone(paths.legacy_root())
        self.assertEqual(paths.stop_bytes(), 20_000_000_000)

    def test_local_overrides_shared(self):
        self.write("eaqs.toml", '[paths]\ndb = "data"\nruntime = "runtime"\n')
        self.write("local.toml", '[paths]\ndb = "db"\n')
        self.assertEqual(paths.data_root(), self.home / "db")
        self.assertEqual(paths.runtime(), self.home / "runtime")

    def test_relative_paths_are_from_package_root(self):
        self.write("local.toml", '[tushare]\ntoken_file = "../token.txt"\n[update]\nlegacy_root = "../old raw"\n')
        self.assertIsNone(paths.token_file())  # 文件不存在时返回 None，不读内容
        token = self.home.parent / "token.txt"
        token.write_text("not-a-token", encoding="utf-8")
        self.assertEqual(paths.token_file(), token)
        self.assertEqual(paths.legacy_root(), self.home.parent / "old raw")

    def test_absolute_path_in_local_config(self):
        target = self.home.parent / "另一个 位置"
        self.write("local.toml", f"[paths]\ndb = {json.dumps(str(target))}\n")
        self.assertEqual(paths.data_root(), target)

    def test_data_root_cannot_hold_the_package(self):
        for value in (".", "..", "db/.."):
            with self.subTest(value=value):
                self.write("local.toml", f'[paths]\ndb = "{value}"\n')
                with self.assertRaises(ValueError):
                    paths.data_root()

    def test_env_override_wins(self):
        self.write("local.toml", '[paths]\ndb = "db"\n')
        other = self.home.parent / "env-root"
        os.environ["EAQS_DB_DIR"] = str(other)
        self.assertEqual(paths.data_root(), other)

    def test_empty_path_rejected(self):
        self.write("local.toml", '[paths]\ndb = ""\n')
        with self.assertRaises(ValueError):
            paths.data_root()

    def test_section_must_be_a_table(self):
        self.write("local.toml", 'paths = "db"\n')
        with self.assertRaises(ValueError):
            paths.config()

    def test_stop_line(self):
        for value, want in (("12.5", 12_500_000_000), ("1", 1_000_000_000)):
            with self.subTest(value=value):
                self.write("local.toml", f"[disk]\nstop_gb = {value}\n")
                self.assertEqual(paths.stop_bytes(), want)
        for value in ("0", "-1", "true", '"20"'):
            with self.subTest(value=value):
                self.write("local.toml", f"[disk]\nstop_gb = {value}\n")
                with self.assertRaises(ValueError):
                    paths.stop_gb()

    def test_stop_line_env(self):
        self.write("local.toml", "[disk]\nstop_gb = 20\n")
        os.environ["EAQS_STOP_GB"] = "1"
        self.assertEqual(paths.stop_bytes(), 1_000_000_000)  # 环境变量优先（eaqs test、ci-local 用）
        for value in ("0", "-2", "nan", "inf", "abc", ""):
            with self.subTest(value=value):
                os.environ["EAQS_STOP_GB"] = value
                with self.assertRaises(ValueError):
                    paths.stop_gb()

    def test_publish_span_limit(self):
        self.assertEqual(paths.max_span_days(), 31)
        for value in ("1", "92"):
            with self.subTest(value=value):
                self.write("local.toml", f"[publish]\nmax_span_days = {value}\n")
                self.assertEqual(paths.max_span_days(), int(value))
        for value in ("0", "93", "31.5", "true", '"31"'):
            with self.subTest(value=value):
                self.write("local.toml", f"[publish]\nmax_span_days = {value}\n")
                with self.assertRaises(ValueError):
                    paths.max_span_days()

    def test_relative_for_messages(self):
        self.assertEqual(paths.relative(self.home / "db" / "x.parquet"), "db/x.parquet")
        self.assertEqual(paths.relative(self.home), ".")
        self.assertEqual(paths.relative(self.home.parent / "elsewhere" / "t.txt"), "…/t.txt")


if __name__ == "__main__":
    unittest.main()
