"""eaqs access：访问名单的增、删、列、查（第二版计划第十二节）。
名单写在临时目录（替换 [access] 设置），不碰包里的 secrets/。"""
import contextlib
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from eaqs_api import _access as access
from ops import access as cli


class AccessCli(unittest.TestCase):
    def setUp(self):
        self.where = Path(self.enterContext(tempfile.TemporaryDirectory())) / "secrets" / "access.toml"
        self.conf = dict(access.DEFAULTS, users_file=str(self.where))

    def run_cli(self, *argv, **conf):
        out = io.StringIO()
        with mock.patch.object(access, "settings", return_value=dict(self.conf, **conf)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(list(argv))
        return code, out.getvalue().strip().splitlines()

    def test_add_list_remove(self):
        code, out = self.run_cli("add", "张三", "--scopes", "public,internal")
        self.assertEqual(code, 0)
        self.assertTrue(out[-1].startswith("EAQS OK access add 张三"), out)
        token = [x.split("] ", 1)[1] for x in out if x.strip().startswith("[令牌]")][0]
        self.assertEqual(len(token), 43)
        text = self.where.read_text("utf-8")
        self.assertNotIn(token, text)  # 令牌只显示这一次，名单里只存哈希
        self.assertIn(access.token_hash(token), text)
        users = access.load_users(self.where)
        self.assertEqual(users["张三"]["scopes"], frozenset({"public", "internal"}))
        who, refused = access.Gate(dict(mode="token"), users).identify(
            [(b"authorization", ("Bearer " + token).encode("ascii"))], None, "mcp-http")
        self.assertEqual((who.who, refused), ("张三", None))

        code, out = self.run_cli("add", "网关用户", "--no-token")
        self.assertEqual(code, 0)
        self.assertFalse(any("[令牌]" in x for x in out))
        code, out = self.run_cli("list")
        self.assertEqual(code, 0)
        self.assertTrue(any("[张三]" in x and "；有令牌" in x for x in out), out)
        self.assertTrue(any("[网关用户]" in x and "没有令牌" in x for x in out), out)
        self.assertFalse(any(access.token_hash(token) in x for x in out))

        self.assertEqual(self.run_cli("add", "张三")[0], 4)  # 已有的人不重发，要换令牌先 remove
        self.assertEqual(self.run_cli("remove", "张三")[0], 0)
        self.assertNotIn("张三", access.load_users(self.where))
        self.assertEqual(self.run_cli("remove", "张三")[0], 4)

    def test_rejects_bad_input(self):
        for argv in (["add", "x", "--scopes", "secret"], ["add", "a\nb"], ["add", " "], ["add", "x" * 65]):
            code, out = self.run_cli(*argv)
            self.assertEqual(code, 4, argv)
            self.assertTrue(out[-1].startswith("EAQS HUMAN: E401"), out)
        self.assertFalse(self.where.exists())

    def test_check(self):
        code, out = self.run_cli("check")
        self.assertEqual(code, 0)
        self.assertTrue(out[-1].startswith("EAQS OK access check：模式 none"), out)
        code, out = self.run_cli("check", mode="token", listen="192.168.1.9")
        self.assertEqual(code, 4)
        self.assertTrue(out[-1].startswith("EAQS HUMAN: E401 访问设置有"), out)
        self.where.parent.mkdir(parents=True)
        self.where.write_text("users = 3\n", encoding="utf-8")
        code, out = self.run_cli("list")
        self.assertEqual(code, 4)
        self.assertIn("名单读不了", out[-1])

    def test_doctor_checks_access(self):
        """eaqs doctor 也查访问设置：不安全的组合在启动服务之前就报 E401。数据根用自带的一周库；
        依赖检查换成「没有问题」，让这一步不受本机装的版本影响（依赖检查另有测试）。"""
        from eaqs_db import paths
        from ops import doctor

        def run(**conf):
            out = io.StringIO()
            with mock.patch.dict(os.environ, EAQS_DB_DIR=str(paths.HOME / "data")), \
                    mock.patch("ops.setup.problems", return_value=[]), \
                    mock.patch.object(access, "settings", return_value=dict(self.conf, **conf)), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                code = doctor.main([])
            return code, out.getvalue().strip().splitlines()

        code, out = run(listen="0.0.0.0")
        self.assertEqual(code, 4)
        self.assertTrue(out[-1].startswith("EAQS HUMAN: E401 访问设置有 1 处不安全"), out)
        self.assertTrue(any("[失败]" in x and "不许监听所有网卡" in x for x in out), out)
        code, out = run()  # 默认设置（本机模式、127.0.0.1）这一步通过，后面各步照常
        self.assertIn("[通过] 访问设置：模式 none，监听 127.0.0.1", [x.strip() for x in out])


if __name__ == "__main__":
    unittest.main(verbosity=2)
