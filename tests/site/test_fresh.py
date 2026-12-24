"""数据库更新以后，开着的页面自己跟上，不用人刷新：没人用就自己换上，有人在用只提醒。"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import unittest

HERE = Path(__file__).resolve().parent
NODE = os.environ.get("EAQS_NODE") or shutil.which("node")


@unittest.skipUnless(NODE, "没有 Node")
class Fresh(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        r = subprocess.run([NODE, str(HERE / "fresh.mjs")], capture_output=True, text=True, encoding="utf-8", timeout=120)
        if r.returncode:
            raise AssertionError(r.stderr[-3000:])
        cls.got = json.loads(r.stdout)

    def test_when_to_swap(self):
        when = self.got["when"]
        self.assertEqual(self.got["every"], [10, 10])
        self.assertEqual(when["没更新"], dict(said=[], asks=2))
        self.assertEqual(when["没人用"]["said"], ["10 换上"])
        self.assertEqual(when["有人用"], dict(said=["10 提醒", "20 提醒", "30 换上"], asks=1))
        self.assertEqual(when["切回来"]["said"], ["3 提醒"])
        self.assertEqual(when["来回切"], dict(said=[], asks=1))
        self.assertEqual(when["断网"]["said"], [])
        self.assertEqual(when["旧站点"], dict(said=[], asks=0))
        self.assertEqual(self.got["stamp"], [None, None, "x"])


if __name__ == "__main__":
    unittest.main()
