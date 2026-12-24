"""「找数」索引（eaqs_db/finder.py、config/site/）和看板的搜索（site/js/finder.js）。
首页就靠这两样让不懂表名的人找到数，所以清单写错一列、单位写错一个、常见问法搜不到，都在这里拦下。"""
import csv
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import unittest

HERE = Path(__file__).resolve().parent
HOME = HERE.parents[1]
DATA = Path(os.environ.get("EAQS_DB_DIR") or HOME / "data")
NODE = os.environ.get("EAQS_NODE") or shutil.which("node")

# 问法 → （认出的股票，排第一的指标）
ASK = {
    "市盈率": (None, "市盈率（近12个月）"), "茅台市盈率": ("贵州茅台", "市盈率（近12个月）"), "茅台的市盈率是多少": ("贵州茅台", "市盈率（近12个月）"),
    "gzmt pe": ("贵州茅台", "市盈率（近12个月）"), "600519 换手率": ("贵州茅台", "换手率"), "宁德时代最近几天的成交额": ("宁德时代", "成交额"),
    "两融余额": (None, "两融余额"), "10年国债": (None, "中国10年期国债收益率"), "十年期国债": (None, "中国10年期国债收益率"),
    "沪深300市盈率": (None, "指数市盈率"), "股东户数": (None, "股东户数"), "cpi": (None, "CPI 同比"), "龙虎榜": (None, "龙虎榜净买入额"),
    "银行": (None, "行业市盈率"), "通信": (None, "行业市盈率"), "平安银行": ("平安银行", "成交额"), "中证500市盈率": (None, "指数市盈率"), "ETF份额": (None, "ETF 份额"), "黄金": (None, "黄金现货 Au99.99"),
    # 来源里的名字夹着空格和全角字母（五 粮 液、万 科Ａ），照平常的写法也要认得
    "五粮液 市盈率": ("五粮液", "市盈率（近12个月）"), "万科成交额": ("万科A", "成交额"), "工行 股息率": ("工商银行", "股息率（近12个月）"),
    "/市盈率": (None, "市盈率（近12个月）"), "利率": (None, "中国10年期国债收益率"), "借钱炒股": (None, "两融余额"), "北上资金": (None, "沪深股通十大成交股"),
    "美元汇率": (None, "美元兑人民币中间价"), "纳指": (None, "纳斯达克"), "油价": (None, "原油主力"), "大股东减持": (None, "股东增减持"),
    # 整句话问：时间、「哪些」这类字不挡路
    "宁德时代最近一年的净利润": ("宁德时代", "归母净利润"), "茅台去年净利润": ("贵州茅台", "归母净利润"), "招商银行股票的市净率": ("招商银行", "市净率"), "市盈率（近12个月）": (None, "市盈率（近12个月）"),
    "今天大盘涨了多少": (None, "上证指数"), "比亚迪涨了多少": ("比亚迪", "涨跌幅"), "哪些股票今天涨停": (None, "涨停股票"), "涨停": (None, "涨停股票"), "今天跌停的股票有哪些": (None, "跌停股票"), "连板股票": (None, "连板数"), "银行 市净率": (None, "行业市净率"), "市盈率的走势": (None, "市盈率（近12个月）"),
}
# 要的是一批股票：问法 → （哪个数，要低的 1 还是高的 -1，哪个申万行业）
MANY = {
    "所有股票的市盈率": ("市盈率（近12个月）", 0, None), "哪只股票市盈率最低": ("市盈率（近12个月）", 1, None), "股价最高的10只股票": ("收盘价", -1, None), "所有行业的市盈率": ("行业市盈率", 0, None),
    "所有银行股的市净率": ("市净率", 0, "银行"), "银行股 市净率": ("市净率", 0, "银行"), "市净率最低的银行股": ("市净率", 1, "银行"), "银行股息率": ("股息率（近12个月）", 0, "银行"), "银行股": ("涨跌幅", 0, "银行"),
    "哪个行业涨得最多": ("申万行业涨跌幅", -1, None), "哪只股票最贵": ("收盘价", -1, None), "去年所有银行股的净利润": ("归母净利润", 0, "银行"), "跌幅最大的银行股": ("涨跌幅", 1, "银行"),
    "白酒股市盈率": ("市盈率（近12个月）", 0, "食品饮料"), "券商股市净率排名": ("市净率", 0, "非银金融"), "通信股": ("涨跌幅", 0, "通信"),
}
# 打错字：错得明显的替人改（改了什么要说出来），说不准的只问一句，不许拿别的数顶上
TYPO = {
    "市赢率": ("市盈率", None, []), "换手绿": ("换手率", None, []), "静资产收益率": (None, "净资产收益率", []),
    "五粮夜 市盈率": (None, None, ["五粮液"]), "贵州矛台 市盈率": (None, None, ["贵州茅台"]), "某某公司 市盈率": (None, None, []),
}

# 说了时间：问法 → 去掉的时间词。去掉了就要带出来，页面照着给那一期，或者写明没有
TIMED = {"茅台 12 月 10 日 收盘价": ["12月10日"], "茅台2026/12/10收盘价": ["2026-12-10"], "茅台 12-10 收盘价": ["12月10日"], "茅台12-10收盘价": ["12月10日"], "螺纹钢1月合约": [], "贵州茅台 2020 年净利润": ["2020年"], "去年CPI": ["去年"], "茅台上季度净利润": ["上季度"], "贵州茅台12月10日收盘价": ["12月10日"], "茅台 2026-12-10 市盈率": ["2026-12-10"],
         "宁德时代2025Q3净利润": ["2025Q3"], "去年12月CPI": ["去年12月"], "近12个月市盈率": [], "宁德时代去年净利润": ["去年"], "贵州茅台2020年的净利润": ["2020年"], "比亚迪上个月涨了多少": ["上个月"], "医药股最近一周涨幅": ["最近一周"], "茅台过去五年的市盈率": ["过去五年"],
         "去年所有银行股的净利润": ["去年"], "宁德时代 去年 净利润": ["去年"], "哪些股票今天涨停": ["今天"], "今天大盘涨了多少": ["今天"], "茅台市盈率": [], "市盈率近12个月": []}
PERIODS = ["20250630", "20250930", "20251231", "20260331", "20260630", "20260930"]
DAYS = ["20261207", "20261216", "20261217"]
WHEN = [
    (["去年"], "report", PERIODS, "20250630", "20251231"), (["2025年", "年报"], "report", PERIODS, None, "20251231"), (["一季报"], "report", PERIODS, None, "20260331"), (["今年"], "report", PERIODS, None, None), (["三季报"], "report", PERIODS, None, None),
    (["2020年"], "report", PERIODS, "20250630", "库里没有 2020 年年报的（最早到 2025 年中报），下面是最近的，2026 年三季报。"),
    (["最近一年"], "report", PERIODS, None, "大字是 2026 年三季报的，没有按「最近一年」合起来算，每期的数在下面。"),
    (["上个月"], "panel", DAYS, "20261207", "大字是 2026-12-17 一天的，没有按「上个月」合起来算，每天的数在下面（库里从 2026-12-07 起）。"), (["今天"], "panel", DAYS, None, "库里最近到 2026-12-17，下面是这天的，不是「今天」的。"),
    (["2020年"], "panel", DAYS, "20261207", "库里没有 2020 年的（最早到 2026-12-07），下面是最近的，2026-12-17。"),
    (["上季度"], "report", PERIODS, None, None), (["2025年q3"], "report", PERIODS, None, "20250930"), (["二季度"], "report", PERIODS, None, "20260630"),
    (["去年", "二季度"], "report", PERIODS, None, "20250630"), (["上一年"], "report", PERIODS, None, "20251231"),
    (["12月16日"], "panel", DAYS, None, "20261216"), (["2026-12-16"], "panel", DAYS, None, "20261216"), (["12月17日"], "panel", DAYS, None, None),
    (["2025年12月13日"], "panel", DAYS, None, "2025-12-13 是周六，股市不开。大字是 2026-12-17 的。"),
    (["12月13日"], "panel", DAYS, None, "2026-12-13（周日）没有这个数，大字是 2026-12-17 的。"),
    (["2025年12月10日"], "panel", DAYS, "20261207", "库里没有 2025-12-10 的（最早到 2026-12-07），下面是最近的，2026-12-17。"),
    (["去年12月"], "panel", DAYS, "20261207", "库里没有 2025-12 的（最早到 2026-12-07），下面是最近的，2026-12-17。"),
    (["12月"], "panel", DAYS, None, "大字是 2026-12-17 一天的，没有按「12月」合起来算，每天的数在下面。"),
    (["二季度"], "panel", DAYS, None, "大字是 2026-12-17 一天的，没有按「二季度」合起来算，每天的数在下面。"),
]
# 利率里的「3月」是期限，不是三月份：对得上的给那个期限，没有的就是没有，不许拿隔夜、10 年期顶上。[第一个常用数, 第一列, 时间词]
TENOR = {"Shibor 3月": ("Shibor 3个月", None, []), "Shibor3月": ("Shibor 3个月", None, []), "3月期Shibor": ("Shibor 3个月", None, []),
         "Shibor 1月": (None, "shibor.1m", []), "Shibor 6月": (None, "shibor.6m", []), "美国3月国债": (None, None, []), "1月期国债": (None, None, []),
         "去年12月国债收益率": ("中国10年期国债收益率", "*", ["去年12月"]), "Shibor 12月10日": ("Shibor 隔夜", "*", ["12月10日"]),
         # 香港的 Hibor 不许给成上海的 Shibor（hibor 正好是 shibor 的后半截）
         "Hibor": ("Hibor 隔夜", "*", []), "Hibor 3月": (None, "hibor.3m", []), "Hibor3月": (None, "hibor.3m", []), "Hibor 3个月": (None, "hibor.3m", []),
         "Hibor3个月": (None, "hibor.3m", []), "3月期Hibor": (None, None, []), "Hibor 1月": (None, "hibor.1m", []), "Hibor 12月": (None, "hibor.12m", []),
         "Shibor 3月 12月10日": ("Shibor 3个月", None, ["12月10日"]),
         # 说的就是月份，或者跟利率无关
         "10月国债收益率": ("中国10年期国债收益率", "*", ["10月"]), "11月LPR": ("LPR 1年期", None, ["11月"]), "茅台9月净资产收益率": ("净资产收益率", "*", ["9月"]), "茅台12月回购": ("回购金额", "*", ["12月"])}
ONCE = [([], None), (["今年"], None), (["上个月"], None), (["11月"], None), (["2026年11月"], None), (["去年"], "下面是 2026 年十一月的，不是「去年」的。"),
        (["2020年"], "下面是 2026 年十一月的，不是「2020年」的。"), (["10月"], "下面是 2026 年十一月的，不是「10月」的。"),
        (["去年11月"], "下面是 2026 年十一月的，不是「去年11月」的。"), (["本月"], "下面是 2026 年十一月的，不是「本月」的。"),
        (["最近一年"], "下面是 2026 年十一月的，不是「最近一年」的。")]
NONE = {"隐含波动率": ["波动率"], "asdfgh": [], "美联储利率": ["利率"], "新能源股票市盈率": ["市盈率"]}


def rows(name):
    with (HOME / "config/site" / name).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


class Finder(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        site = DATA / "_site"
        if not (site / "finder.json").is_file():
            raise unittest.SkipTest("数据根里还没有站点数据")
        cls.site = site
        cls.index = json.loads((site / "index.json").read_text("utf-8"))
        cls.items = json.loads((site / "finder.json").read_text("utf-8"))["items"]
        cls.by_name = {i["name"]: i for i in cls.items}
        cls.bundled = cls.index["summary"].get("data_end") == "20261217"

    def shape(self, table):
        return json.loads((self.site / "tables" / f"{table}.json").read_text("utf-8"))

    def test_list_is_sound(self):
        """清单里每个指标的表和列都登记了；名字说的是一种数的看全部，说的就是某一个的才写代码；名字不重复；说明一句话、说人话。"""
        fields = {t: {f[0] for f in fs} for t, fs in self.index["fields"].items()}
        listed, groups = rows("indicators.csv"), {r["table"] for r in rows("groups.csv")}
        self.assertEqual(len({r["name"] for r in listed}), len(listed))
        if self.bundled:
            self.assertEqual([r["name"] for r in listed], [i["name"] for i in self.items])
        for r in listed:
            with self.subTest(name=r["name"]):
                if r["table"] in fields:
                    self.assertIn(r["field"], fields[r["table"]])
                    if r["digest"]:  # 榜单、名单：写明数的是什么；只数一部分行的，那一列要登记过
                        self.assertTrue(r["each"], r["name"])
                        self.assertTrue({p.split("=")[0].rstrip("!") for p in r["pick"].split("&") if p} <= fields[r["table"]], r["pick"])
                    elif r["pick"] == "*":  # 看全部：要么是别的一类东西（groups.csv 里写了叫什么），要么一行一只股票
                        self.assertTrue(r["table"] in groups or self.shape(r["table"])["shape"]["code"] == "ts_code", r["name"])
                    elif r["pick"]:
                        self.assertEqual(r["pick"].split("=")[0], self.shape(r["table"])["shape"]["code"])
                self.assertTrue(r["plain"].endswith("。") and len(r["plain"]) <= 40, r["plain"])
                self.assertNotRegex(r["plain"] + r["know"], r"[a-z]+_[a-z]+")  # 不出现字段名

    def test_nobody_is_picked(self):
        """用户 2026-12-23 定：点进去默认就是全部，不许替人挑一只。股票的数一律看全部股票；写了代码的只能是名字说的那一个指数、合约、币种。"""
        people = {p[0] for p in json.loads((self.site / "words.json").read_text("utf-8"))["stocks"]}
        self.assertFalse([i["name"] for i in self.items if i.get("code") in people])
        self.assertFalse([i["name"] for i in self.items if i.get("every") and i.get("code")])
        self.assertFalse([i["name"] for i in self.items if i.get("stock") and not i.get("every")])
        if self.bundled:
            self.assertEqual(sum(bool(i.get("every")) for i in self.items), 58)
            self.assertFalse([i["name"] for i in self.items if i.get("every") and not i.get("all")])

    def test_notes_do_not_quote_a_count(self):
        """手写的说明不许带「那一周数出来的数」（一周只有 8 行有数、有 629 只基金）：数据库天天更新，它不会跟着变。要写多少，页面现算。"""
        stale = re.compile(r"这一周|一周(数据|里|只|全|都|名单| ?[\d,]+ ?[只行家个])|现在(全|整列|取回来)|"
                           r"(有|只有|的|里) ?[\d,]+ ?(只|家|行)(?!业)|[\d,]+ ?行(里|全|是|等)")
        bad = [(f, r["table"], v) for f in ("names.csv", "usable.csv", "indicators.csv", "market.csv", "groups.csv") for r in rows(f)
               for k, v in r.items() if k in ("note", "say", "fix", "know", "none") and v and stale.search(v)]  # plain 不查：沪深300 本来就是 300 只
        self.assertEqual(bad, [])

    def test_names_cover_all(self):
        """每张表、每个字段都有大白话名字和单位；说明写的是库里现在的数，不是换算以后的（「入库时乘 100」这种不许出现）。"""
        got = {(r["table"], r["field"]): r for r in rows("names.csv")}
        for table, fs in self.index["fields"].items():
            self.assertIn((table, ""), got)
            for f in fs:
                if not f[0].startswith("_"):
                    self.assertIn((table, f[0]), got)
        for r in got.values():
            self.assertNotRegex(r["note"], "已改成空|已换算|入库时乘|入库要改|应为空")

    def test_values(self):
        """最新值从数据文件另算一遍，要逐个相同；没有数据的不许编一个。"""
        import pyarrow.compute as pc
        import pyarrow.parquet as pq
        import pyarrow as pa
        seen = 0
        for name in ("两融余额", "上证指数", "深证成指", "Shibor 隔夜", "螺纹钢主力", "美元兑人民币中间价", "黄金现货 Au99.99"):
            item = self.by_name.get(name)
            if not item or not item.get("series"):
                continue
            d = self.shape(item["table"])
            date, code = d["shape"]["date"], d["shape"]["code"]
            want = [c for c in dict.fromkeys([date, item["field"], code if item["code"] else None, *item.get("newest", [])]) if c]
            t = pa.concat_tables([pq.read_table(DATA / f["path"], columns=want) for f in d["files"] if f["rows"]], promote_options="default")
            if item["code"]:
                t = t.filter(pc.equal(t[code], item["code"]))
            day = pc.max(t[date]).as_py()
            t = t.filter(pc.equal(t[date], day))
            for c in item.get("newest", []):  # 同一报告期有好几行：最后公告的
                t = t.filter(pc.equal(t[c], pc.max(t[c])))
            self.assertEqual(item["series"][-1][:2], [str(day), t[item["field"]].to_pylist()[0]], name)
            seen += 1
        self.assertGreater(seen, 4)
        for item in self.items:
            if not item.get("has"):
                self.assertFalse(item.get("series") or item.get("count") or item.get("top"), item["name"])
            days = [x[0] for x in item.get("series") or []]
            self.assertEqual(days, sorted(set(days)), item["name"])

    def test_whole(self):
        """说的是一种数的，「全部」那一句话从数据文件另算一遍：每天的中位数、合计，涨跌平各几只，最近一天每一档几只，最大的是谁，31 个行业的名单。"""
        import statistics
        import pandas as pd
        people = {p[0] for p in json.loads((self.site / "words.json").read_text("utf-8"))["stocks"]}
        kept, seen = {}, {}
        for item in self.items:
            if not (item.get("every") and item.get("all")):
                continue
            told, table, shape = item["all"], item["table"], self.shape(item["table"])
            date, code, newest = shape["shape"]["date"], shape["shape"]["code"], item.get("newest") or []
            if table not in kept:  # 一张表读一次；同一天同一个代码有好几版的，留最后公告的
                mine = [i for i in self.items if i["table"] == table and i.get("every")]
                since = min((i["series"][0][0] for i in mine if i.get("series")), default=told["day"])
                want = list(dict.fromkeys([date, code, *(i["field"] for i in mine), *newest]))
                df = pd.concat([pd.read_parquet(DATA / f["path"], columns=want) for f in shape["files"] if f["rows"] and (f["last"] or "") >= since], ignore_index=True)
                df[date] = df[date].astype(str)
                rank = df[newest].fillna("").astype(str).agg("|".join, axis=1) if newest else pd.Series("", index=df.index)
                df = df.assign(_rank=rank).sort_values("_rank", kind="stable").groupby([date, code], sort=False).tail(1)
                kept[table] = dict(list(df.groupby(date)))
            some = people if item.get("stock") else {x[0] for x in told["list"]} if "list" in told else None
            if some is None and told.get("first"):  # 先看哪一类，一句话就说那一类：主力合约，不是连同远月的全部合约
                m = json.loads((self.site / "market" / f"{table}.json").read_text("utf-8"))
                some = {m["codes"][n] for n in m["usual"]} if told["first"] == "*" else {c for c, t in zip(m["codes"], m["tags"]) if t == told["first"]}

            def have(day):
                d = kept[table][day]
                return {c: v for c, v in zip(d[code], d[item["field"]].tolist()) if v == v and v is not None and (some is None or c in some)}
            with self.subTest(name=item["name"]):
                way, now = told["middle"], have(told["day"])
                seen[way] = seen.get(way, 0) + 1
                if "list" in told:
                    self.assertEqual({x[0]: x[2] for x in told["list"] if x[2] is not None}, now)
                    self.assertEqual([x[2] for x in told["list"] if x[2] is not None], sorted(now.values(), reverse=told["sort"] != "asc"))
                if way == "top":
                    self.assertEqual((item["count"], item["top"][1]), (len(some), max(now.values())))
                line = item.get("series") or []
                if way == "sum":  # 加起来的数，涨跌不能是缺数造成的：两天都有数的那些自己比，和写出来的差不到 3%
                    for (d0, v0), (d1, v1) in zip(line, line[1:]):
                        a, b = have(d0), have(d1)
                        both, size = a.keys() & b.keys(), sum(map(abs, a.values()))
                        self.assertLess(abs((v1 - v0) - (sum(b[c] for c in both) - sum(a[c] for c in both))) / size, .03, d1)
                for d, v in line:
                    self.assertAlmostEqual(v / ((sum if way == "sum" else statistics.median)(have(d).values()) or 1), 1 if v else 0, 9, d)
                if way == "updown":
                    for d, up, down, flat in told["days"]:
                        got = list(have(d).values())
                        self.assertEqual((up, down, flat), (sum(v > 0 for v in got), sum(v < 0 for v in got), sum(v == 0 for v in got)), d)
                    low, high, now = [e for e in told["edges"] if e < 0], [e for e in told["edges"] if e > 0], list(now.values())
                    bars = [sum((a is None or v > a) and v <= b for v in now) for a, b in zip([None, *low], low)] + [sum(low[-1] < v < 0 for v in now)]
                    bars += [sum(v == 0 for v in now)] * any(v == 0 for v in now) + [sum(0 < v < high[0] for v in now)]
                    bars += [sum(v >= a and (b is None or v < b) for v in now) for a, b in zip(high, [*high[1:], None])]
                    self.assertEqual((told["bars"], sum(told["bars"])), (bars, told["have"]))
        if self.bundled:
            self.assertLessEqual({"mid", "sum", "updown", "top"}, set(seen))
            self.assertEqual(len(self.by_name["行业市盈率"]["all"]["list"]), 31)

    def test_part_of_a_day(self):
        """最近一天只到了六成：涨跌几只照当天到了的数，日期和只数是同一天；中位数、合计不拿它顶数，走势停在到齐的那天。"""
        import pandas as pd
        from eaqs_db.finder import _whole
        codes = [f"{n:06d}.SZ" for n in range(10)]
        frame = pd.DataFrame([dict(d=d, c=c, v=float(n - 3)) for d, k in (("20261216", 10), ("20261217", 6)) for n, c in enumerate(codes[:k])])
        entry, days = dict(day="20261217", rows=6), ["20261216", "20261217"]
        a = dict(field="v", all=dict(middle="updown", sort="desc", edges=[-2, 0, 2]))
        _whole(a, entry, frame, "d", "c", days, days, codes, range(10))
        self.assertEqual((a["all"]["days"][-1], a["all"]["bars"]), (["20261217", 2, 3, 1], [2, 1, 1, 1, 1]))
        b = dict(field="v", all=dict(middle="sum", sort="desc"))
        _whole(b, entry, frame, "d", "c", days, days, codes, range(10))
        self.assertEqual(b["series"], [["20261216", 15.0]])

    def test_blank_is_not_a_fall(self):
        """2026-12-17 有 70 只 ETF 有行、没有规模：合计停在 12-16，不能写成一天跌了 4.45%。"""
        item = self.by_name.get("ETF 规模")
        if not self.bundled or not item.get("series"):
            self.skipTest("不是随库带的那份数据")
        line = dict(item["series"])
        self.assertNotIn("20261217", line)
        self.assertAlmostEqual(line["20261216"] / 531922472.212, 1, 9)

    def test_lists(self):
        """榜单：数的条数、最大的那一条是谁，从数据文件另算一遍要相同；最大的是一行，不是几行加起来的（点进去第一行就是它）。
        机构席位只算「机构专用」，游资不算机构和沪深股通的席位；「不等于」「等于」两种只看一部分行的写法都要验到。"""
        import pyarrow.parquet as pq
        rule = {"机构席位净买入额": lambda r: r["exalter"] == "机构专用", "涨停封单金额": lambda r: r["limit"] == "U",
                "游资净买入额": lambda r: r["hm_name"] not in ("机构专用", "沪股通专用", "深股通专用"), "大宗交易成交额": lambda r: True, "龙虎榜净买入额": lambda r: True}
        for name, fits in rule.items():
            item = self.by_name.get(name)
            if not item or not item.get("has"):
                continue
            d = self.shape(item["table"])
            date = d["shape"]["date"]
            rows_ = [r for f in d["files"] if f["rows"] for r in pq.read_table(DATA / f["path"]).to_pylist() if str(r[date]) == item["day"] and fits(r)]
            self.assertEqual(item["count"], len(rows_), name)
            self.assertEqual(item["top"][1], max(r[item["field"]] for r in rows_ if r[item["field"]] is not None), name)

    def test_yoy(self):
        """财报和去年同期比，用来源公布的同比：小份里带的，要和财务指标表里最后公告的那一行相同；全部公司加起来的不带同比（两年之间公司换了一批）。
        中国神华去年的利润后来重述过，拿库里去年那一行去除是 13.70%，公布的是 3.79%。"""
        import pyarrow.parquet as pq
        d = self.shape("fina_indicator_vip") if any(i.get("yoy") for i in self.items) else None
        if d is None:
            self.skipTest("这个库里没有同比")
        order = lambda r: tuple(str(r.get(c) or "") for c in ("f_ann_date", "ann_date", "update_flag"))
        for code in ("600519.SH", "601088.SH"):
            want = {}
            for r in sorted((r for f in d["files"] if f["rows"] for r in pq.read_table(DATA / f["path"], filters=[("ts_code", "=", code)]).to_pylist()), key=order):
                want[str(r["end_date"])] = r
            one = json.loads((self.site / "stocks" / f"{code[4:6]}.json").read_text("utf-8"))
            for item in self.items:
                if item.get("yoy"):
                    row = one["stocks"][code][one["keys"].index(f"fina_indicator_vip.{item['yoy']}")]
                    got = dict(zip(one["dates"]["fina_indicator_vip"], row or []))
                    self.assertEqual({k: v for k, v in got.items() if v is not None}, {k: want[k][item["yoy"]] for k in got if k in want and want[k][item["yoy"]] is not None}, item["name"])
                    self.assertFalse([x for x in item["series"] if len(x) > 2], item["name"])

    def test_values_words(self):
        """存成代码的列都写明是什么意思：登记的官方说明里有这个代码；库里出现过的代码一个不漏。"""
        import pyarrow.parquet as pq
        for table in {r["table"] for r in rows("values.csv")} & set(self.index["fields"]):
            d = self.shape(table)
            for f in d["fields"]:
                if not f.get("values"):
                    continue
                seen = {str(v) for x in d["files"][-1:] if x["rows"] for v in pq.read_table(DATA / x["path"], columns=[f["field"]]).column(0).unique().to_pylist() if v not in (None, "")}
                self.assertLessEqual(seen, set(f["values"]), f"{table}.{f['field']}")

    def test_stand_in(self):
        """还没有历史的宏观指标先给最近公布的一次：出自财经日历，换算过单位；有了历史就不再给。"""
        if not self.bundled:
            self.skipTest("不是自带的一周库")
        got = {i["name"]: (i["stand"]["day"], i["stand"]["value"], i["stand"]["was"]) for i in self.items if i.get("stand")}
        self.assertEqual(got, {"CPI 同比": ("20261209", 0.6, 0.7), "PPI 同比": ("20261209", 5.3, 5.7), "M2 同比": ("20261214", 7.1, 7.1),
                               "社融增量": ("20261214", 16000, 11500), "外汇储备": ("20261207", 33840, 34050)})
        self.assertFalse([i["name"] for i in self.items if i.get("stand") and i.get("has")])

    def test_stock_sheets(self):
        """每只股票的小份和数据文件逐个相同（抽三只，含重述过财报的）；5,500 多只的小份合起来，和 finder.json 里全部股票那个数对得上；每只在市股票都有。"""
        import statistics
        import pyarrow.compute as pc
        import pyarrow.parquet as pq
        people = {p[0] for p in json.loads((self.site / "words.json").read_text("utf-8"))["stocks"]}
        got, sheet = set(), {}
        for n in range(100):
            sheet[f"{n:02d}"] = one = json.loads((self.site / "stocks" / f"{n:02d}.json").read_text("utf-8"))
            self.assertTrue(all(c[4:6] == f"{n:02d}" and len(v) == len(one["keys"]) for c, v in one["stocks"].items()))
            got |= set(one["stocks"])
        self.assertEqual(got, people)
        for item in self.items:
            if item.get("stock") and item.get("series"):
                key, (day, whole), each = f"{item['table']}.{item['field']}", item["series"][-1], []
                for one in sheet.values():
                    at = one["dates"][item["table"]].index(day)
                    n = one["keys"].index(key)
                    each += [v[n][at] for v in one["stocks"].values() if v[n] and v[n][at] is not None]
                self.assertEqual(len(each), item["all"]["have"], item["name"])
                self.assertAlmostEqual((sum if item["all"]["middle"] == "sum" else statistics.median)(each) / (whole or 1), 1 if whole else 0, 9, item["name"])
        for code in {"300600.SZ", "300750.SZ", "600519.SH"} & people:
            one = sheet[code[4:6]]
            for table, field in (("income_vip", "revenue"), ("daily", "amount"), ("daily_basic", "pe_ttm")):
                if f"{table}.{field}" not in one["keys"]:
                    continue
                d = self.shape(table)
                date, last = d["shape"]["date"], one["dates"][table][-1]
                rows_ = [r for f in d["files"] if f["rows"] for r in pq.read_table(DATA / f["path"], filters=pc.field("ts_code") == code).to_pylist() if str(r[date]) == last]
                rows_.sort(key=lambda r: tuple(str(r.get(c) or "") for c in ("f_ann_date", "ann_date", "update_flag")))
                row = one["stocks"][code][one["keys"].index(f"{table}.{field}")]  # 一期都没有的写 0（亏损公司没有市盈率）
                self.assertEqual(row[-1] if row else None, rows_[-1][field] if rows_ else None, (code, table))

    @unittest.skipUnless(NODE, "没有 Node")
    def test_search(self):
        r = subprocess.run([NODE, str(HERE / "finder.mjs"), str(self.site), json.dumps([*ASK, *MANY, *TYPO, *NONE, *TIMED, *TENOR], ensure_ascii=False), json.dumps([w[:4] for w in WHEN], ensure_ascii=False),
                            json.dumps([w for w, _ in ONCE], ensure_ascii=False)],
                           capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        got = json.loads(r.stdout)
        self.assertIsNone(got["nothing"])
        for (words, *_, want), have in zip(WHEN, got["when"]):
            self.assertEqual(have, want, words)
        self.assertEqual(got["once"], [say for _, say in ONCE])
        self.assertEqual(got["alone"], [True, False, True, False])
        # 每张表都归得到某一类；常用指标和清单一样多
        self.assertEqual(got["homeless"], [])
        self.assertEqual(sum(t[1] for t in got["themes"]), len(self.items))
        self.assertGreaterEqual(sum(t[2] for t in got["themes"]), len(self.index["tables"]))
        self.assertEqual(got["spans"], [[[0, 3]], [[2, 5], [6, 8]], [[0, 3]], []])
        if not self.bundled:
            return
        self.assertEqual([t[0] for t in got["themes"]][:3] + [len(got["themes"])], ["价格和成交", "估值和市值", "业绩和财务", 16])
        for q, (who, first) in ASK.items():
            with self.subTest(q=q):
                self.assertEqual((got["asked"][q]["who"], got["asked"][q]["first"]), (who, first))
                self.assertIsNone(got["asked"][q]["wide"])
        for q, want in MANY.items():
            with self.subTest(q=q):
                r = got["asked"][q]
                self.assertEqual((r["who"], r["first"], r["wide"], r["sector"]), (None, *want))
        for q, words in TIMED.items():
            with self.subTest(q=q):
                self.assertEqual(got["asked"][q]["time"], words)
        for q, (first, field, words) in TENOR.items():
            with self.subTest(q=q):
                r = got["asked"][q]
                self.assertEqual((r["first"], r["time"]), (first, words))
                if field != "*":
                    self.assertEqual(r["field"], field)
        for q, (fixed, maybe, near) in TYPO.items():
            with self.subTest(q=q):
                r = got["asked"][q]
                self.assertEqual((r["fixed"], r["maybe"], r["near"]), (fixed, maybe, near))
                if not fixed:
                    self.assertEqual((r["who"], r["items"], r["fields"], r["table"]), (None, 0, 0, None))
        self.assertNotIn("会员持买单量", got["asked"]["龙虎榜"]["names"])  # 期货公司的持仓排名，不是股票龙虎榜
        for q, heard in NONE.items():  # 库里没有的就是没有，不硬凑，也不拿差一个字的别的数来问；只说认得哪个词
            self.assertEqual((got["asked"][q]["items"], got["asked"][q]["fields"], got["asked"][q]["table"], got["asked"][q]["maybe"], got["asked"][q]["known"]), (0, 0, None, None, heard), q)
        self.assertEqual(got["people"], ["宁德时代", "宁德时代", "宁德时代", None])


if __name__ == "__main__":
    unittest.main()
