"""「全部股票」的规矩（config/site/market.csv）和不是个股的表先看哪一类（config/site/groups.csv）。
界线上的数归上面一档：界线 10 20，10 归「10 到 20」，20 归「20 以上」。"""
from bisect import bisect_right
import csv
import json
import os
from pathlib import Path
import re
import unittest

HERE = Path(__file__).resolve().parent
HOME = HERE.parents[1]
DATA = Path(os.environ.get("EAQS_DB_DIR") or HOME / "data")
HEAD = ["table", "field", "edges", "sort", "middle", "none", "with", "know"]
JARGON = re.compile(r"截面|分位|中位数|export|parquet", re.I)
EMPTY_OK = {}       # (表, 字段, 第几档): 为什么允许空。自带的一周数据里没有空档
# 自带数据（截至 20261217）里「先看这一类」各剩几个
FIRST = {"index_daily": 16, "sw_daily": 31, "moneyflow_ind_dc": 31, "fund_daily": 1748, "fund_nav": 9538,
         "fx_daily": 40, "sge_daily": 13, "fut_daily": 93}


def rows(name):
    with (HOME / "config/site" / name).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def bins(edges, values):
    out = [0] * (len(edges) + 1)
    for v in values:
        out[bisect_right(edges, v)] += 1
    return out


def first(rule, table, market):
    """照 first 那一格挑：空格隔开的几条都要满足；单独的词是类别，写几个算「或」。
    表.列＝代码在那张表最近一天里；表.列=值＝那一列等于它；!甲|乙＝名字里不带这些词。"""
    import pandas as pd
    keep, tags = set(market["codes"]), set()
    names = dict(zip(market["codes"], market["names"]))
    for word in rule.split():
        if word.startswith("!"):
            keep = {c for c in keep if not any(w in (names[c] or "") for w in word[1:].split("|"))}
        elif "." in word:
            source, _, value = word.partition("=")
            api, field = source.split(".")
            files = sorted((DATA / "raw/tushare" / api).glob("*.parquet"))
            frame = pd.read_parquet(files[-1])
            if "trade_date" in frame:
                frame = frame[frame.trade_date == market["day"]]
            if value:
                frame = frame[frame[field] == value]
            keep &= set(frame.ts_code)
        else:
            tags.add(word)
    if tags:
        by = dict(zip(market["codes"], market["tags"]))
        assert tags <= set(by.values()), (table, tags)
        keep = {c for c in keep if by[c] in tags}
    return keep


class MarketRules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        site = DATA / "_site"
        if not (site / "market").is_dir():
            raise unittest.SkipTest("数据根里还没有全部股票的数据")
        cls.site = site
        items = json.loads((site / "finder.json").read_text("utf-8"))["items"]
        cls.items = {(i["table"], i["field"]): i for i in items if i.get("stock") and i.get("all")}
        cls.rules = {(r["table"], r["field"]): r for r in rows("market.csv")}
        index = json.loads((site / "index.json").read_text("utf-8"))
        cls.bundled = index["summary"].get("data_end") == "20261217"

    def values(self, table, field):
        body = json.loads((self.site / "market" / f"{table}.json").read_text("utf-8"))
        return [float(v) for v in body["cols"][field] if v is not None]

    def test_every_stock_number_has_one_rule(self):
        listed = rows("market.csv")
        self.assertEqual(list(listed[0]), HEAD)
        self.assertEqual(len(listed), len(self.rules), "有重复的行")
        self.assertEqual(set(self.rules), set(self.items))
        if self.bundled:
            self.assertEqual(len(self.rules), 43)

    def test_edges(self):
        for key, rule in self.rules.items():
            with self.subTest(key=key):
                edges = [float(e) for e in rule["edges"].split()]
                self.assertTrue(all(a < b for a, b in zip(edges, edges[1:])), "界线要从小到大")
                self.assertTrue(5 <= len(edges) + 1 <= 10, "5 到 10 档")
                values = self.values(*key)
                counts = bins(edges, values)
                self.assertEqual(sum(counts), len(values))
                if min(values) < 0 < max(values):
                    self.assertIn(0.0, edges, "有正有负的要在 0 断开")
                if self.bundled:        # 别的日子某一档碰巧没有股票不算错
                    empty = [n for n, c in enumerate(counts) if not c and key + (n,) not in EMPTY_OK]
                    self.assertEqual(empty, [], counts)

    def test_words(self):
        taken = {(r["table"], r["field"]): r["know"] for r in rows("indicators.csv")}
        for key, rule in self.rules.items():
            with self.subTest(key=key):
                self.assertIn(rule["sort"], ("asc", "desc"))
                self.assertIn(rule["middle"], ("mid", "sum", "updown", "none"))
                more = [tuple(w.split(".")) for w in rule["with"].split()]
                self.assertTrue(3 <= len(more) <= 6)
                self.assertEqual(len(more), len(set(more)))
                self.assertNotIn(key, more)
                self.assertLessEqual(set(more), set(self.items))
                self.assertNotRegex(rule["none"] + rule["know"], JARGON)
                if rule["know"]:
                    self.assertNotEqual(rule["know"], taken.get(key))
                if self.bundled:        # 有空着的就要说为什么，一个不缺的不用说
                    body = json.loads((self.site / "market" / f"{key[0]}.json").read_text("utf-8"))
                    self.assertEqual(None in body["cols"][key[1]], bool(rule["none"]))

    def test_groups(self):
        for rule in rows("groups.csv"):
            table = rule["table"]
            with self.subTest(table=table):
                market = json.loads((self.site / "market" / f"{table}.json").read_text("utf-8"))
                plain, *own = rule["sort"].split()
                self.assertIn(plain, ("asc", "desc"))
                for word in own:
                    field, way = word.split(":")
                    self.assertIn(field, market["cols"])
                    self.assertIn(way, ("asc", "desc"))
                kept = first(rule["first"], table, market)
                self.assertTrue(kept)
                if self.bundled:
                    self.assertEqual(len(kept), FIRST.get(table, len(market["codes"])))


if __name__ == "__main__":
    unittest.main()
