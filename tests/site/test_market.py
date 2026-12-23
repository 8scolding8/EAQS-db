"""「全部股票」：_site/market/<表>.json 里的数从数据文件另算一遍要一个不差；页面上的分档、名单、换日子（site/js/market.js）。"""
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import unittest

HERE = Path(__file__).resolve().parent
DATA = Path(os.environ.get("EAQS_DB_DIR") or HERE.parents[1] / "data")
SITE = DATA / "_site"
NODE = os.environ.get("EAQS_NODE") or shutil.which("node")


class Market(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (SITE / "market").is_dir():
            raise unittest.SkipTest("数据根里还没有「全部股票」的站点数据")
        cls.items = json.loads((SITE / "finder.json").read_text("utf-8"))["items"]
        cls.words = json.loads((SITE / "words.json").read_text("utf-8"))
        cls.listed = [s[0] for s in cls.words["stocks"]]

    def test_same_as_the_files(self):
        """每张表最近一天每一只的数，和数据文件逐个相同；停牌的（这天没有行）和有行但没有数的分得开；不混进名单以外的代码。"""
        import pyarrow as pa
        import pyarrow.compute as pc
        import pyarrow.parquet as pq
        for path in sorted((SITE / "market").glob("*.json")):
            m, table = json.loads(path.read_text("utf-8")), path.stem
            shape = json.loads((SITE / "tables" / f"{table}.json").read_text("utf-8"))
            date, code = shape["shape"]["date"], shape["shape"]["code"]
            newest = next((i.get("newest") or [] for i in self.items if i["table"] == table and i.get("all")), [])
            with self.subTest(table=table):
                want = [date, code, *m["cols"], *newest]
                files = [f for f in shape["files"] if f["rows"] and (f["last"] or "") >= m["day"]]
                rows = pa.concat_tables([pq.read_table(DATA / f["path"], columns=list(dict.fromkeys(want))) for f in files], promote_options="default")
                rows = rows.filter(pc.equal(rows[date].cast(pa.string()), m["day"])).to_pylist()
                rows.sort(key=lambda r: [str(r[c] or "") for c in newest])   # 有好几版的，后公告的盖掉先公告的
                by = {r[code]: r for r in rows}
                codes = m.get("codes") or self.listed
                here = {c for c in codes if c in by}
                self.assertEqual(m["rows"], len(here))
                if "codes" in m:
                    self.assertEqual(set(codes), set(by))
                    self.assertEqual(len(codes), len(m["names"]))
                else:
                    self.assertEqual({codes[i] for i in m["gone"]}, set(codes) - here)
                for c, got in m["cols"].items():
                    self.assertEqual(len(got), len(codes))
                    for k, v in zip(codes, got):
                        x = by.get(k, {}).get(c)
                        self.assertEqual(v, None if x is None or not math.isfinite(x) else float(x), (table, c, k))

    def test_counts_on_the_list(self):
        """首页和单个数页写的「几只里几只有数」和那份全部的数对得上。"""
        seen = 0
        for i in self.items:
            if a := i.get("all"):
                m = json.loads((SITE / "market" / f"{i['table']}.json").read_text("utf-8"))
                self.assertEqual((a["day"], a["rows"], a["have"]), (m["day"], m["rows"], sum(v is not None for v in m["cols"][i["field"]])), i["name"])
                seen += 1
        self.assertGreater(seen, 40)

    def test_every_stock_number_has_all(self):
        """主人要的：只要是一只股票的数，就能看、能取全部股票，不许只给单只。"""
        for i in self.items:
            if i.get("stock") and i.get("has") and i.get("series"):
                self.assertTrue(i.get("all"), i["name"])


@unittest.skipUnless(NODE, "没有 Node")
class Page(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (SITE / "market").is_dir():
            raise unittest.SkipTest("数据根里还没有「全部股票」的站点数据")
        r = subprocess.run([NODE, str(HERE / "market.mjs"), str(SITE)], capture_output=True, text=True, encoding="utf-8", timeout=60)
        assert r.returncode == 0, r.stderr[-2000:]
        cls.got = json.loads(r.stdout)

    def test_latest(self):
        g, m = self.got["last"], json.loads((SITE / "market/daily_basic.json").read_text("utf-8"))
        self.assertEqual((g["day"], g["rows"], g["codes"] - g["gone"]), (m["day"], m["rows"], m["rows"]))
        have = sorted(v for v in m["cols"]["pe_ttm"] if v is not None)
        self.assertEqual(g["gist"]["n"], len(have))
        self.assertAlmostEqual(g["gist"]["mid"], (have[(len(have) - 1) // 2] + have[len(have) // 2]) / 2)

    def test_another_day(self):
        """换到别的日子：只问那一天，不设行数上限；同一家有两版的留后公告的；名单以外的代码不进来；没有行的算停牌。"""
        g = self.got["old"]
        self.assertEqual((g["asked"][0]["start"], g["asked"][0]["end"], g["asked"][0]["limit"]), ("20261201", "20261201", "Infinity"))
        self.assertEqual((g["rows"], g["first"], g["gone"], g["outsiders"]), (2, [7, None], False, True))

    def test_missing_is_not_always_suspended(self):
        """这张表里没有这一行，不等于那天没有行情：不能融资的股票照样成交。那天日线里有、这张表里没有的，要在 ROWS 里写明说法。"""
        quoted = set(json.loads((SITE / "market/daily.json").read_text("utf-8"))["gone"])
        for path in sorted((SITE / "market").glob("*.json")):
            m = json.loads(path.read_text("utf-8"))
            if "codes" not in m and len(m["day"]) == 8 and m["day"][4:] not in ("0331", "0630", "0930", "1231") and set(m["gone"]) - quoted:
                self.assertIn(path.stem, self.got["rows"])

    def test_names_of_the_gone(self):
        """那天有、今天没有的指数：名字和类别去指数名单里查，和代码取回来的一样；名单里也没有的才空着。"""
        self.assertEqual(self.got["group"], [["退下来的指数", "行业指数", 2], ["", "", 3]])
        self.assertTrue(self.got["known"])

    def test_bands(self):
        """界线上的数归上面一档；说涨跌的，正好是 0 的单独一档，跌的界线往离 0 远的那边归。"""
        plain, both, no_zero = self.got["cut"]
        self.assertEqual((plain["n"], plain["at"]), (3, [0, 1, 1, 2, 0]))
        self.assertEqual((both["side"], both["at"]), ([-1, -1, 0, 1, 1], [0, 0, 1, 2, 3, 4, 4]))
        self.assertEqual(no_zero["side"], [-1, -1, 1, 1])
        self.assertTrue(3 <= len(self.got["edges"]) <= 7)
        self.assertEqual(self.got["few"], [])
        self.assertEqual((self.got["even"]["mid"], self.got["even"]["n"], self.got["even"]["sum"]), (2.5, 4, 10))

    def test_own_list(self):
        """贴进来的名单：名字、代码、带前后缀的都认，重复的只留一次；认不出的照实列出来，市场写错的不替人改。"""
        two = self.got["names"]
        a, b, c, wrong, spaced, none = self.got["list"]
        self.assertEqual((a["codes"], a["lost"]), (two, []))
        self.assertEqual((b["codes"], b["lost"]), (two, ["某某公司"]))
        self.assertEqual((c["codes"], c["lost"]), (two, []))
        self.assertEqual((wrong["codes"], wrong["lost"]), ([], ["sz600519"]))
        self.assertEqual((len(spaced["codes"]), spaced["lost"]), (1, []))
        self.assertEqual(none, {"codes": [], "lost": []})


if __name__ == "__main__":
    unittest.main()
