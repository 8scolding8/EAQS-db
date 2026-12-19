"""采集测试（133 项）。平时用 eaqs test 运行。用临时目录和假响应，不联网。"""
from pathlib import Path
import sys
import unittest

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parent.parent))
suite = unittest.defaultTestLoader.discover(str(here))
raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
