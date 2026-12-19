"""DB-7b SQL contract tests. All inputs are confined to the designated pilot."""
import hashlib
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent.parent))  # 包根：eaqs_api、eaqs_db
import eaqs_api as api


class SqlTests(unittest.TestCase):
    def test_cte_single_statement_and_summary(self):
        sql = """/* 中文 */ WITH x AS (
            SELECT ts_code, trade_date, close FROM tushare.daily
            WHERE ts_code='000001.SZ' AND trade_date='20261211')
            SELECT *, 'DROP; COPY' AS marker FROM x; -- SELECT"""
        with TemporaryDirectory(dir=HERE) as folder, patch.dict(os.environ, EAQS_DB_API_LOG_DIR=folder):
            response = api.query(sql)
            self.assertEqual(response["rows"], [dict(ts_code="000001.SZ", trade_date="20261211",
                                                     close=12.1, marker="DROP; COPY")])
            self.assertEqual(response["tables"], ["daily"])
            self.assertEqual(response["total_rows"], 1)
            self.assertFalse(response["truncated"])
            self.assertEqual(response["limit"], 2000)
            log = (Path(folder) / "eaqs_api.jsonl").read_text(encoding="utf8")
            self.assertNotIn("000001.SZ", log)
            self.assertNotIn("DROP", log)
            event = json.loads(log)
            self.assertEqual(event["tool"], "query")
            self.assertEqual(event["params"]["tables"], ["daily"])
            self.assertEqual(event["params"]["sql_length"], len(sql))
            self.assertEqual(event["params"]["sql_sha256"], hashlib.sha256(sql.encode()).hexdigest())

    def test_table_name_in_log(self):
        with TemporaryDirectory(dir=HERE) as folder, patch.dict(os.environ, EAQS_DB_API_LOG_DIR=folder):
            api.get_data("daily", codes=[])
            event = json.loads((Path(folder) / "eaqs_api.jsonl").read_text(encoding="utf8"))
            self.assertEqual(event["params"]["tables"], ["daily"])

    def test_expression_contract(self):
        result = api.query("""SELECT CAST('20261211' AS INTEGER) AS daynum, 1.23 AS exact_price,
                             CAST('2026-12-11' AS DATE) AS day_text, 1.0/0 AS missing""")
        self.assertEqual(result["rows"], [dict(daynum=20261211, exact_price="1.23",
                                               day_text="2026-12-11", missing=None)])
        sql = """SELECT trade_date, row_number() OVER (ORDER BY trade_date) AS rn
                 FROM tushare.daily WHERE ts_code='000001.SZ' ORDER BY trade_date LIMIT 1"""
        self.assertEqual(api.query(sql)["rows"], [dict(trade_date="20261207", rn=1)])
        self.assertEqual(api.query("SELECT 1 AS ok WHERE EXISTS (SELECT 1 FROM tushare.daily)")["rows"],
                         [{"ok": 1}])
        for sql in ("SELECT current_user", "SELECT current_setting('threads')", "SELECT current_timestamp"):
            with self.assertRaises(api.QueryError):
                api.query(sql)


if __name__ == "__main__":
    unittest.main(verbosity=2)
