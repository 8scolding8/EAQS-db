"""换源期间看板详情页给的三种写法（S9 换源演练查出后补）。

换源期间页面不读备用库（服务也不给），所以详情页不试运行、不导出、不出图，只给提示词、Python、SQL 三种写法。
这三种写法要：带上来源标记 _src（取数函数、SQL 换源期间都有这一列），写出与取数函数逐字相同的那句提示；
平时不带 _src、不带提示；快照表没有日期，不会换源。页面行为（不读数）由浏览器实测截图核对（S9 记录）。
没有 Node 时跳过；设 EAQS_REQUIRE_NODE=1 时判失败（GitHub 上的自动验证这样设）。
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
NODE = os.environ.get("EAQS_NODE") or shutil.which("node")
REQUIRE = os.environ.get("EAQS_REQUIRE_NODE") == "1"
NOTICE = "tushare 自 2026-12-07 起不可用，2026-12-07 起为备用源 tencent.daily（临时）"
SWITCH = dict(dataset="daily", standby="tencent.daily", to="tencent", source_name="腾讯财经", **{"from": "20261207"},
              reason="演练", approved_by="测试人", opened_utc="2026-12-21T00:00:00+00:00", notice=NOTICE)


def meta(failover, shape=None):
    shape = shape or dict(kind="panel", date="trade_date", code="ts_code", date_kind="day", key=["ts_code", "trade_date"])
    return dict(id="daily", entry=dict(name="A股日线行情", source_id="tushare", role="主源"), shape=shape,
                fields=[dict(field="trade_date", meaning="交易日期")], failover=failover)


QUERY = dict(start="20261207", end="20261209", codes=["600519.SH"], columns=["trade_date", "ts_code", "close"])


@unittest.skipUnless(NODE or REQUIRE, "没有 Node")
class Snippets(unittest.TestCase):
    def run_page(self, cases):
        self.assertTrue(NODE, "要求有 Node（EAQS_REQUIRE_NODE=1）但没找到")
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "input.json"
            source.write_text(json.dumps(dict(cases=cases), ensure_ascii=False), encoding="utf-8")
            r = subprocess.run([NODE, str(HERE / "failover.mjs"), str(source)], capture_output=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        return json.loads(r.stdout.decode("utf-8"))

    def test_switch_adds_source_mark_and_notice(self):
        snapshot = dict(kind="snapshot", date=None, code="ts_code", date_kind=None, key=["ts_code"])
        plain, switched, snap = self.run_page([
            dict(meta=meta(None), q=QUERY), dict(meta=meta(SWITCH), q=QUERY),
            dict(meta=meta(SWITCH, snapshot), q=dict(QUERY, columns=["ts_code"]))])
        # 平时：不带 _src、不带提示
        self.assertIsNone(plain["request"]["switch"])
        self.assertEqual(plain["request"]["columns"], ["trade_date", "ts_code", "close"])
        for text in (plain["python"], plain["sql"], plain["prompt"]):
            self.assertNotIn("_src", text)
            self.assertNotIn("备用源", text)
        # 换源期间：三种写法都带 _src 和同一句提示
        self.assertEqual(switched["request"]["switch"], dict(notice=NOTICE, seam="20261207", standby="tencent.daily"))
        self.assertEqual(switched["request"]["columns"], ["trade_date", "ts_code", "close", "_src"])
        self.assertIn('fields=["trade_date", "ts_code", "close", "_src"]', switched["python"])
        self.assertIn(f"# {NOTICE}；每行的 _src 是来源标记\n", switched["python"])
        self.assertIsNotNone(switched["sql"], "换源期间 SQL 里有 _src 一列，要给 SQL 写法")
        self.assertIn("SELECT trade_date, ts_code, close, _src\n", switched["sql"])
        self.assertIn(f"-- {NOTICE}；_src 是来源标记\n", switched["sql"])
        self.assertIn(f"注意：{NOTICE}。取到的每行有来源标记 _src", switched["prompt"])
        self.assertIn("字段：close\n", switched["prompt"])  # 字段一行不列 _src（上一行已说明）
        # 快照表没有日期，不会换源
        self.assertIsNone(snap["request"]["switch"])
        self.assertNotIn("_src", snap["python"])


if __name__ == "__main__":
    unittest.main()
