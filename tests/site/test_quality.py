"""「数据质量」总表（site/js/track.js）：排、筛、搜、地址、最近 14 天、下载。要 Node。"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import unittest

HERE = Path(__file__).resolve().parent
SITE = Path(os.environ.get("EAQS_SITE_DATA") or Path(os.environ.get("EAQS_DB_DIR") or HERE.parents[1] / "data") / "_site")
NODE = os.environ.get("EAQS_NODE") or shutil.which("node")


@unittest.skipUnless(NODE, "没有 Node")
class Quality(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (SITE / "index.json").is_file():
            raise unittest.SkipTest("数据根里还没有站点数据")
        cls.index = json.loads((SITE / "index.json").read_text("utf-8"))
        if "asked" not in cls.index["tables"][0]:
            raise unittest.SkipTest("站点数据是旧的，没有最近去取这些字段：先重新生成")
        r = subprocess.run([NODE, str(HERE / "quality.mjs"), str(SITE)], capture_output=True, text=True, encoding="utf-8", timeout=60)
        assert r.returncode == 0, r.stderr[-2000:]
        cls.got = json.loads(r.stdout)

    def test_everything_listed(self):
        self.assertEqual(self.got["all"], self.index["summary"]["with_data"])
        self.assertEqual(self.got["all"] + self.got["none"], self.index["summary"]["tables"])

    def test_search(self):
        """搜一个数找到它那张表；错字照样找到；搜一类的名字，这一类的表一张不漏。"""
        self.assertEqual(self.got["pe"][0], "daily_basic")
        self.assertEqual(self.got["typo"], "daily_basic")
        self.assertIn("margin", self.got["margin"])
        self.assertIn("margin_coll", self.got["margin"])
        self.assertEqual(self.got["nothing"], [])

    def test_late_is_what_the_data_says(self):
        self.assertEqual(sorted(self.got["late"]), sorted(t["id"] for t in self.index["tables"] if t["late"]))

    def test_unchecked(self):
        """人工放进来的文件，采的日子早、入库的日子晚：入库在检查之后也算还没检查。"""
        self.assertEqual(self.got["unchecked"], [False, True, True, False])

    def test_sort_keeps_dateless_last(self):
        self.assertEqual((self.got["up"], self.got["down"]), (["c", "a", "b"], ["a", "c", "b"]))

    def test_link(self):
        """条件写进地址再读回来一模一样；乱写的条件当没写。"""
        self.assertIs(self.got["link"], True)
        self.assertEqual(self.got["bare"], "#/quality")

    def test_words(self):
        self.assertEqual(self.got["moved"], ["加 5,577 行，改 3 处", "没有变化", "没记下变了多少", "没记下变了多少"])
        self.assertEqual(self.got["empty"], ["来源给的是空的"])
        self.assertEqual(self.got["skip"], "12-18 那轮没轮到它")
        self.assertEqual(self.got["due"], ["2026-09-30", "2026 年三季度", "2026-12-17"])
        self.assertEqual(self.got["time"], ["2026-12-10", "2026-12-18 02:46"])
        self.assertEqual(self.got["check"], ["没发现问题", "没发现问题，2 项没法判", "1 处要留意", "没有数据，不用查"])

    def test_days(self):
        """周末、休市、还没下载到的日子不能画成缺数；只有登记成缺的和该到没到的才算缺。"""
        d = self.got["days"]
        self.assertEqual(d["late"], ["before", "has", "has", "rest", "rest", "rest", "miss"])
        self.assertEqual(d["quiet"], ["before", "has", "has", "rest", "rest", "rest", "wait"])
        self.assertEqual(d["listed"][-1], "miss")
        self.assertEqual(d["weekly"], [])

    def test_sheet(self):
        n, rows, widths, one = self.got["sheet"]
        self.assertEqual((rows, widths), (self.index["summary"]["tables"], [n]))
        self.assertRegex(one[4], r"^\d{4}-\d{2}-\d{2}$")


if __name__ == "__main__":
    unittest.main()
