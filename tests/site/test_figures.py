"""数怎么写给人看（site/js/figures.js）、走势从哪读（site/js/series.js）。
首页和指标页的每个数都经过这里：单位换错一档、和上一次比错了对象、换股票读到别的行，用户看不出来，所以在这里拦下。"""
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


@unittest.skipUnless(NODE, "没有 Node")
class Figures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (DATA / "_site/finder.json").is_file():
            raise unittest.SkipTest("数据根里还没有站点数据")
        r = subprocess.run([NODE, str(HERE / "figures.mjs"), str(DATA)], capture_output=True, text=True, encoding="utf-8", timeout=120)
        if r.returncode:
            raise AssertionError(r.stderr[-3000:])
        cls.got = json.loads(r.stdout)
        cls.bundled = json.loads((DATA / "_site/index.json").read_text("utf-8"))["summary"].get("data_end") == "20261217"

    def test_written(self):
        self.assertEqual(self.got["written"], [
            "36.17 亿元", "22,300.75 亿元", "18,901.23 亿元", "1,512.00 元", "4.069 元", "6.7126 元", "-63.51 亿元", "2.39 万手", "179.33 万手", "12.50 亿股",
            "1.5368 %", "77.87 %", "8.6469 倍", "23.01 倍", "1.23 %", "30 户", "111,990,395", "0.00 元", "25.00 万亿元"])
        self.assertEqual(self.got["signed"], [True, False, True, True])

    def test_dates(self):
        self.assertEqual(self.got["when"], ["2026 年三季报", "2026 年三季度", "2026-12", "2026-09-30", "年报", "12-17", "周四"])
        self.assertEqual(self.got["streak"], [{"n": 2, "dir": -1}, {"n": 0, "dir": 0}, {"n": 0, "dir": 0}])

    def test_versus(self):
        """财报和去年同期比，别的和前一天比；百分数比几个百分点，有正负的钱比多少；有亏损的直接写去年是多少。"""
        self.assertEqual(self.got["loss"], "去年同期公布的是 -280.00 亿元")
        self.assertEqual(self.got["told"], "比去年同期多 3.79%（和两期直接相除对不上，多半是公司后来改过去年的数）")
        self.assertEqual(self.got["blank"], [["去年同期是亏的", "去年亏"], ["比去年同期多 36.36%", "+36.36%"], None, ["比去年同期多 162.00%", "+162.00%"], None])
        split = "（和两期直接相除对不上，多半是送过股，或者公司后来改过去年的数）"
        self.assertEqual(self.got["why"], ["比去年同期多 34.70%" + split, "和去年同期一样" + split, "比去年同期多 21.80%", "比去年同期多 10.00%"])
        if self.bundled:
            # 全部股票的中位数和前一天比；全部公司的合计不和去年比（两年之间公司换了一批）；点进一家公司才和它自己的去年比
            self.assertEqual(self.got["one"], {"收盘价": "比前一天跌 0.13%", "市盈率（近12个月）": self.got["one"]["市盈率（近12个月）"], "营业收入": "比去年同期多 1.96%"})
            self.assertEqual(self.got["versus"], {
                "收盘价": "比前一天涨 0.65%", "营业收入": None, "中国10年期国债收益率": self.got["versus"]["中国10年期国债收益率"],
                "大盘主力净流入": self.got["versus"]["大盘主力净流入"], "两融余额": "比前一天少 0.04%", "GDP 同比": None})
            self.assertRegex(self.got["versus"]["中国10年期国债收益率"], r"^(比前一天[高低] 0\.\d{4} 个百分点|和前一天一样)$")
            self.assertRegex(self.got["versus"]["大盘主力净流入"], r"^比前一天[多少] [\d,.]+ 亿元$")

    def test_moves(self):
        """价格、点位、净值、市值、估值说涨跌；成交额、余额、份额、利润、持仓说多少：「成交额跌」会被当成股价跌。"""
        self.assertEqual(self.got["lasting"], ["连着跌了 4 天", "连着 4 天变少", "连着升了 4 天"])
        for word, names in {"涨": "收盘价 涨停价 筹码平均成本 市盈率（近12个月） 总市值 上证指数 基金单位净值 离岸人民币 美元兑人民币中间价 螺纹钢主力 原油主力 黄金现货\u00a0Au99.99 VIX\u00a0恐慌指数",
                            "多": "成交额 成交量 总股本 营业收入 归母净利润 每股收益 每股净资产 总资产 商誉 两融余额 融资买入额 个股融资余额 指数成交额 沪市成交额 深市成交额 申万行业成交额 ETF\u00a0份额 ETF\u00a0规模 期货持仓量"}.items():
            for name in (n.replace("\u00a0", " ") for n in names.split(" ")):
                if name in self.got["moves"]:
                    self.assertEqual(self.got["moves"][name], word, name)

    def test_lost(self):
        """去年同期那一格空着、其实亏了的几家：刚上市，每股收益、扣非净利润去年没有数，来源却给了同比（长鑫科技每股收益 2,422.72%）。"""
        if not self.bundled:
            self.skipTest("不是自带的一周库")
        got = set()
        for code in ("688825.SH", "688781.SH", "301666.SZ", "688802.SH", "300750.SZ"):
            one = json.loads((DATA / "_site/stocks" / f"{code[4:6]}.json").read_text("utf-8"))
            for key, row in zip(one["keys"], one["stocks"][code]):
                got |= {(code, key.split(".")[1], day) for day, v in zip(one["dates"][key.split(".")[0]], row or []) if v == "亏"}
        self.assertEqual(got, {("688825.SH", "basic_eps_yoy", "20260930"), ("688825.SH", "dt_netprofit_yoy", "20260930"), ("688781.SH", "basic_eps_yoy", "20260930"),
                               ("688781.SH", "dt_netprofit_yoy", "20260930"),
                               ("301666.SZ", "basic_eps_yoy", "20260930"), ("301666.SZ", "dt_netprofit_yoy", "20260930"), ("688802.SH", "basic_eps_yoy", "20260630")})

    def test_series(self):
        self.assertEqual(self.got["picked"], [["20260331", 5], ["20260930", 2]])
        for name, (n, small, whole, again) in self.got["same"].items():
            self.assertTrue(n and small and whole and again, (name, n, small, whole, again))
        if self.bundled:
            self.assertEqual(len(self.got["same"]), 4)
            self.assertEqual(self.got["none"], 0)


if __name__ == "__main__":
    unittest.main()
