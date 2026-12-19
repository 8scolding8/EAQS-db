"""运维测试：启动器、路径与配置、setup、入口和最后一行约定。平时用 eaqs test 运行。只用临时目录，不联网。"""
from pathlib import Path
import sys
import unittest

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parent.parent))
suite = unittest.defaultTestLoader.discover(str(here))
raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
