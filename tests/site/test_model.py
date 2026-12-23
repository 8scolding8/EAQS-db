"""看板的换算模块（site/js/model.js）：标题上的长短、能不能用、零散历史、断开的年份、搜索、单位、提醒的说法。要 Node。
第二版视觉的独立验收（2026-12-22）里，几处说错话都出在这一层，每一处在这里留一个用例。"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import unittest

HERE = Path(__file__).resolve().parent
DATA = Path(os.environ.get("EAQS_DB_DIR") or HERE.parents[1] / "data")
NODE = os.environ.get("EAQS_NODE") or shutil.which("node")


@unittest.skipUnless(NODE, "没有 Node")
class Model(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        index = DATA / "_site/index.json"
        if not index.is_file():
            raise unittest.SkipTest("数据根里还没有站点数据")
        cls.index = json.loads(index.read_text("utf-8"))
        cls.bundled = "daily" in cls.index["fields"] and cls.index["summary"].get("data_end") == "20261217"
        r = subprocess.run([NODE, str(HERE / "model.mjs"), str(index)], capture_output=True, text=True, encoding="utf-8", timeout=60)
        assert r.returncode == 0, r.stderr[-2000:]
        cls.got = json.loads(r.stdout)

    def test_states_add_up(self):
        s = self.got["states"]
        self.assertEqual(sum(s.values()), self.index["summary"]["tables"])
        self.assertEqual(s.get("void", 0) + s.get("todo", 0), sum(1 for t in self.index["tables"] if not t["rows"]))

    def test_history(self):
        """零散历史只认「面板表、最后一年忽然多了 5 倍」；中间缺的年份要断开，不能涂成一整段。"""
        self.assertEqual(self.got["notThin"], [False, False, False])
        self.assertEqual(self.got["gap"], [[1999, 2000], [2025, 2026]])

    def test_length_grows_smoothly(self):
        """补历史期间「库里现有多长」慢慢变长，不会从 11 天突然跳到 26 年；补全后「一周试跑」不再显示。"""
        self.assertEqual(self.got["grow"], sorted(self.got["grow"]))
        self.assertEqual(self.got["full"], ["", True])

    def test_only_lists_visible(self):
        """看得到的表都没有起点时（只有名单）：不能写出「-Infinity 年」。"""
        self.assertEqual(self.got["listOnly"], [0, True, 0])

    def test_search(self):
        self.assertEqual(self.got["search"][1], 0)
        self.assertEqual(self.got["search"][4], 0)

    def test_wording(self):
        """提醒的说法：「待核」不能丢；另有占位的零要说；到期的合约不说成缺数据；中间缺的交易日不说成「只到最后一天」。"""
        say = self.got["say"]
        self.assertEqual(say[0], ["零价待核 3,892 行（9 天），不能当成交价", "另有 118,287 行是没成交或占位的零，也不能当成交价"])
        self.assertEqual(say[1][0], "只到 12-17")
        self.assertEqual(say[2][0], "58 个代码停在更早的日子，都是到期的合约")
        self.assertEqual(say[3][0], "30 个代码停在更早的日子，其中 28 个是到期的合约")
        self.assertEqual(say[4][0], "缺 12-10")
        self.assertEqual(say[5][0], "缺 3 个交易日")
        self.assertEqual(say[6][0], "没见过的规则 2 处")
        self.assertEqual(say[7][0], "234 行没披露开高低和量，来源填的 0（9 天）")
        self.assertEqual(self.got["unitText"], [" 手", "", "", "（单位未注明）", "", "（单位各行不同）"])

    def test_can_use(self):
        """能不能用：核对过的照登记的说，没核对过的不说「能用」；没有数据的说清是哪一种。"""
        self.assertEqual(self.got["can"], [["ok", []], ["none", ["还没下载。留到全量下载。"]], ["part", ["甲。", "丙。"]], ["ask", ["没见过的规则 2 处。"]], ["fail", ["缺 2 期。"]]])
        if self.bundled:
            self.assertEqual(self.got["unsaid"], [])  # 自带的一周库里，每条提醒都有登记好的说法

    def test_quiz(self):
        """考题判分不能冤枉答对的 AI。"""
        self.assertEqual(self.got["same"], [True] * 7)
        self.assertEqual(self.got["differ"], [False, None, False, False])

    def test_backup_scope(self):
        """备用来源只能顶一部分的，要认得出是哪部分。"""
        self.assertEqual(self.got["part"], ["上交所部分", "", "股指期权部分", ""])
        self.assertEqual(self.got["backups"], [["腾讯财经", "TX-1", "daily"], ["中证指数", "CSI-1", "index_daily（中证系列指数）"]])

    def test_bundled_week(self):
        """自带的一周库：标题、状态、搜索、单位的已知答案。"""
        if not self.bundled:
            self.skipTest("不是自带的一周库")
        self.assertEqual(self.got["title"], [36, 11, "11 天", "一周试跑", 9])
        self.assertEqual(self.got["states"], {"ok": 143, "warn": 15, "void": 26, "todo": 7})
        self.assertEqual(self.got["thin"], ["stk_week_month_adj"])
        self.assertEqual(self.got["search"][2:4], [15, 19])


if __name__ == "__main__":
    unittest.main()
