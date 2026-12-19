"""看板测试：站点数据生成、看板服务、读数模块的逐值对账（要 Node）。平时用 eaqs test site 运行。只读数据根。"""
from pathlib import Path
import sys
import unittest

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parent.parent))
suite = unittest.defaultTestLoader.discover(str(here))
raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
