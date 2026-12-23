"""「一张表」那一页（site/js/sheet.js）：文字存的数当数写、代码翻成话、断网说人话、合计行和一家一家的分开。
这几样错了页面照样有数，用的人看不出来，所以在这里拦下。"""
import csv
import json
import os
from pathlib import Path
import shutil
import subprocess
import unittest

HERE = Path(__file__).resolve().parent
HOME = HERE.parents[1]
DATA = Path(os.environ.get("EAQS_DB_DIR") or HOME / "data")
NODE = os.environ.get("EAQS_NODE") or shutil.which("node")


class Values(unittest.TestCase):
    def test_values(self):
        """一个代码只写一次、都有说法；表和字段都是登记过的。"""
        with (HOME / "config/site/values.csv").open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        keys = [(r["table"], r["field"], r["value"]) for r in rows]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertTrue(all(r["word"] and r["word"].strip() == r["word"] for r in rows))
        with (HOME / "config/site/names.csv").open(encoding="utf-8", newline="") as handle:
            named = {(r["table"], r["field"]) for r in csv.DictReader(handle)}
        self.assertEqual({k[:2] for k in keys} - named, set())


@unittest.skipUnless(NODE, "没有 Node")
class Sheet(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (DATA / "_site/index.json").is_file():
            raise unittest.SkipTest("数据根里还没有站点数据")
        r = subprocess.run([NODE, str(HERE / "sheet.mjs"), str(DATA)], capture_output=True, text=True, encoding="utf-8", timeout=120)
        if r.returncode:
            raise AssertionError(r.stderr[-3000:])
        cls.got = json.loads(r.stdout)

    def test_numbers(self):
        """登记了单位的列换成数；没单位的、存代码的、混着文字的不动；原来的行留着给下载用。"""
        self.assertEqual(self.got["numbers"], [[4, "20261217", "1.5", "1", None], [10, "20261216", "没给", "1", -2.5], [None, "20261215", "2", "1", 1000]])
        self.assertTrue(self.got["kept"])
        self.assertEqual(self.got["untouched"], "4")

    def test_words(self):
        self.assertEqual(self.got["time"], ["09:44:39", "14:51:30", "08:54:55"])
        self.assertEqual(self.got["tags"], ["云办公、Web3.0", '["坏的'])
        self.assertEqual(self.got["units"], ["300.00 万份", "300"])

    def test_who(self):
        """管理层的「姓名」不是股票的名字；基金持仓要列出是哪只股票。"""
        self.assertEqual(self.got["label"], [None, "name", "name"])
        self.assertEqual(self.got["holding"], ["mkv", "symbol"])

    def test_fixes(self):
        """南华指数的涨跌幅来源给的是小数，别的指数是百分数：写在一列里要先换成一样的，下载还是原样。热榜里 ETF 的名次是热度，不写。"""
        self.assertEqual(self.got["nanhua"], [-1.5, 2.49, None])
        self.assertTrue(self.got["nanhuaKept"])
        self.assertEqual(self.got["hot"], [3, None])

    def test_beside(self):
        """业绩预告的增幅后面紧跟着预告类型：-280 亿到 -239 亿也写成增长，光看增幅会看错。"""
        self.assertEqual(self.got["beside"], ["p_change_max", "type", "p_change_min"])

    def test_dates(self):
        """月和日没补零、用斜杠、写成年月日的都认；缺了年或缺了日的不替人补。"""
        self.assertEqual(self.got["dates"], ["20261208"] * 4 + [None, None, "202609", "202609", "2026Q3"])

    def test_offline(self):
        say = self.got["offline"][0]
        self.assertEqual(self.got["offline"], [say, say, "读不到 a：HTTP 404", say, say])
        self.assertNotRegex(say, "[A-Za-z]")

    def test_names(self):
        if not (DATA / "_site/tables/fund_basic.json").is_file() or json.loads((DATA / "_site/tables/fund_basic.json").read_text("utf-8"))["entry"]["rows"] < 30000:
            self.skipTest("这个库里没有完整的基金名单")
        self.assertEqual(self.got["names"], [True, "华宝现金添益货币ETF-A"])


if __name__ == "__main__":
    unittest.main()
