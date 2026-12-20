"""取数测试（72 项：原有 53 项，加访问权限 16 项、照指南实连 MCP 3 项）。平时用 eaqs test 运行。

单独运行时先把环境变量 EAQS_DB_DIR 设为一周试跑库的绝对路径（自带的 data/ 或本机的 db/）。
测试只读这个库；导出和日志写在本目录下的临时子目录，结束后清理。
样例依赖 20261207 至 20261211 等历史数据和 50205 行 daily，不能换成任意行情库。
"""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

here = Path(__file__).resolve().parent
data = Path(os.environ.get("EAQS_DB_DIR", ""))
if not data.is_absolute() or not data.is_dir() or here.is_relative_to(data.resolve()):
    raise SystemExit("请将 EAQS_DB_DIR 设为一周试跑库的绝对路径（程序目录不能在它里面）")

sys.path.insert(0, str(here))
sys.path.insert(0, str(here.parent.parent))
with TemporaryDirectory(dir=here) as tmp:
    scratch = Path(tmp)
    os.environ["EAQS_DB_API_LOG_DIR"] = str(scratch / "logs")
    os.environ["EAQS_DB_EXPORT_DIR"] = str(scratch / "exports")
    import test_mcp

    test_mcp.DIR = scratch / "transports"
    suite = unittest.defaultTestLoader.discover(str(here), pattern="test_*.py")
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(not result.wasSuccessful() or bool(result.skipped))
