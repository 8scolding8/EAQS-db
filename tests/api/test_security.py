"""Negative cases are executed only against the isolated test instance."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent.parent))  # 包根：eaqs_api、eaqs_db
import eaqs_api as api
from eaqs_api._sql import _locked_connection
import duckdb

DENIALS = {
    "写入": [
        "INSERT INTO tushare.daily VALUES (1)", "UPDATE tushare.daily SET close=0",
        "DELETE FROM tushare.daily", "TRUNCATE TABLE tushare.daily",
        "WITH x AS (SELECT 1) DELETE FROM tushare.daily",
        "MERGE INTO tushare.daily AS a USING tushare.daily AS b ON FALSE WHEN MATCHED THEN DELETE",
    ],
    "建表与删除": [
        "CREATE TABLE t AS SELECT 1", "CREATE TEMP VIEW t AS SELECT 1",
        "DROP TABLE tushare.daily", "ALTER TABLE tushare.daily ADD COLUMN extra INT",
        "CREATE MACRO f() AS 1",
    ],
    "复制与附加": [
        "COPY (SELECT 1) TO 'guard-denied.csv'", "COPY tushare.daily FROM 'guard-denied.csv'",
        "ATTACH ':memory:' AS other", "DETACH other", "EXPORT DATABASE 'guard-denied'",
        "IMPORT DATABASE 'guard-denied'",
    ],
    "扩展与配置": [
        "INSTALL httpfs", "LOAD httpfs", "FORCE INSTALL httpfs",
        "PRAGMA show_tables", "PRAGMA threads=8", "SET enable_external_access=true",
        "SET lock_configuration=false", "RESET ALL", "SET threads=9", "SET memory_limit='2GB'",
        "CALL duckdb_settings()", "BEGIN", "PREPARE t AS SELECT 1", "EXECUTE t",
    ],
    "多条或非目标语法": [
        "SELECT 1; SELECT 2", "SELECT 1; /* comment */ SET threads=4",
        "SELECT 1;\n-- next\nDELETE FROM tushare.daily", "SELECT 1; PRAGMA show_tables",
        "SHOW TABLES", "DESCRIBE tushare.daily", "FROM tushare.daily SELECT *",
        "EXPLAIN SELECT 1", "VALUES (1)", "SELECT 1\x00; SELECT 2", "", "select (",
    ],
    "文件表函数": [
        f"SELECT * FROM {fn}('guard-denied.csv')" for fn in (
            "read_csv", "read_csv_auto", "read_parquet", "parquet_scan", "read_text", "read_blob",
            "read_json", "read_json_auto", "glob", "parquet_metadata",
        )
    ],
    "直接路径与嵌套": [
        "SELECT * FROM 'guard-denied.parquet'", 'SELECT * FROM "../guard-denied.csv"',
        "SELECT * FROM 'https://invalid.invalid/guard-denied.parquet'",
        "SELECT * FROM 'file:///guard-denied.csv'", "SELECT * FROM 'C:/guard-denied.csv'",
        "SELECT * FROM 's3://invalid/guard-denied.parquet'",
        "WITH x AS (SELECT * FROM read_text('guard-denied')) SELECT * FROM x",
        "WITH x AS (SELECT * FROM read_blob('guard-denied')) SELECT 1",
        "SELECT 1 WHERE EXISTS (SELECT * FROM glob('guard-*'))",
        "SELECT * FROM (SELECT * FROM read_csv('guard-denied')) AS sub",
        "SELECT * FROM tushare.daily d JOIN read_text('guard-denied') f ON TRUE",
        "SELECT 1 UNION ALL SELECT count(*) FROM read_parquet('guard-denied')",
        "SELECT * FROM ReAd_CsV /* gap */ ('guard-denied')",
        "SELECT * FROM query('SELECT 1')", "SELECT * FROM query_table('tushare.daily')",
        "SELECT * FROM duckdb_settings()", "SELECT current_setting('threads')",
        "SELECT * FROM information_schema.tables", "SELECT * FROM sqlite_master",
        "SELECT * FROM main.tushare.daily", "SELECT * FROM daily",
        "SELECT * FROM tushare.monthly", "SELECT * FROM tushare.xx_no_table",
        "SELECT _src FROM tushare.daily", "SELECT _fetched_utc FROM tushare.daily",
        "SELECT * FROM _ingest", "SELECT 1 AS x, 2 AS x",
    ],
}
DENIED_RESULTS = []
TIMING = {}


class BoundaryTests(unittest.TestCase):
    def test_rejected_statements(self):
        for group, statements in DENIALS.items():
            for sql in statements:
                with self.subTest(group=group, sql=sql):
                    with self.assertRaises(api.QueryError) as failure:
                        api.query(sql)
                    message = str(failure.exception)
                    for value in ("guard-denied", "C:", str(HERE), "invalid.invalid", "Traceback"):
                        self.assertNotIn(value, message)
                    DENIED_RESULTS.append([group, sql, message])

    def test_limits(self):
        for value in (-1, 0, 20001, "2", 1.5, False):
            with self.assertRaises(api.QueryError):
                api.query("SELECT 1", value)
        for sql in (None, [], " " * 32769):
            with self.assertRaises(api.QueryError):
                api.query(sql)
        result = api.query("SELECT * FROM tushare.daily")
        self.assertEqual(result["total_rows"], 50205)
        self.assertTrue(result["truncated"])
        self.assertEqual(result["rows"], [])
        self.assertNotIn("_src", result["columns"])
        self.assertNotIn("_fetched_utc", result["columns"])
        exact = api.query("SELECT ts_code FROM tushare.daily LIMIT 20000", 20000)
        self.assertEqual(len(exact["rows"]), 20000)
        self.assertFalse(exact["truncated"])
        more = api.query("SELECT ts_code FROM tushare.daily LIMIT 20001", 20000)
        self.assertEqual((more["total_rows"], more["rows"], more["truncated"]), (20001, [], True))
        empty = api.query("SELECT close FROM tushare.daily WHERE 1=0")
        self.assertEqual((empty["total_rows"], empty["rows"], empty["truncated"]), (0, [], False))
        self.assertEqual(api.query("SELECT 1 AS x UNION ALL SELECT 2", 1)["total_rows"], 2)

    def test_engine_lock_and_external_canary(self):
        with TemporaryDirectory(dir=HERE) as tmp:
            canary = Path(tmp) / "guard.csv"
            canary.write_text("check\noutside\n", encoding="utf8")
            with patch.dict(os.environ, EAQS_DB_SQL_THREADS="1", EAQS_DB_SQL_MEMORY_MB="128"):
                with _locked_connection() as con:
                    row = con.execute("""SELECT current_setting('threads'),current_setting('memory_limit'),
                                         current_setting('allowed_paths'),current_setting('allowed_directories'),
                                         current_setting('enable_external_access'),current_setting('lock_configuration')
                                      """).fetchone()
                    self.assertEqual(row, (1, "122.0 MiB", [], [], False, True))
                    TIMING["configured"] = row
                    for fn in ("read_csv", "read_text", "read_blob", "read_parquet", "glob"):
                        with self.assertRaises(duckdb.PermissionException):
                            con.execute(f"SELECT * FROM {fn}(?)", [canary.as_posix()])
                    for sql in ("SET threads=3", "SET enable_external_access=true", "SET lock_configuration=false"):
                        with self.assertRaises(duckdb.Error):
                            con.execute(sql)
            with self.assertRaises(api.QueryError) as exc:
                api.query(f"SELECT * FROM read_csv('{canary.as_posix()}')")
            self.assertNotIn(tmp, str(exc.exception))
            self.assertEqual(canary.read_text(encoding="utf8"), "check\noutside\n")

    def test_bad_config_is_rejected(self):
        for key, arg in [("THREADS", "0"), ("THREADS", "17"), ("MEMORY_MB", "128 MB"),
                         ("TIMEOUT_SECONDS", "nan"), ("TIMEOUT_SECONDS", "-1"), ("TIMEOUT_SECONDS", "inf")]:
            with patch.dict(os.environ, {"EAQS_DB_SQL_" + key: arg}), self.assertRaises(api.QueryError):
                api.query("SELECT 1")

    def test_memory_limit_and_recovery(self):
        with patch.dict(os.environ, EAQS_DB_SQL_MEMORY_MB="16", EAQS_DB_SQL_THREADS="1"):
            # A streaming count no longer materializes 352,960 input records.
            self.assertEqual(api.query("SELECT count(*) AS n FROM tushare.ths_member")["rows"], [{"n": 352960}])
            with self.assertRaisesRegex(api.QueryError, "内存") as exc:
                api.query("SELECT count(*) AS n FROM (SELECT DISTINCT ts_code, con_code FROM tushare.ths_member) AS s")
            TIMING["memory_cause"] = type(exc.exception.__context__).__name__
            self.assertEqual(TIMING["memory_cause"], "OutOfMemoryException")
        self.assertEqual(api.query("SELECT 1 AS ok")["rows"], [{"ok": 1}])

    def test_interrupt_and_recovery(self):
        sql = ("SELECT sum(abs(a.close - b.close)) AS s "
               "FROM tushare.daily a CROSS JOIN tushare.daily b")
        with patch.dict(os.environ, EAQS_DB_SQL_TIMEOUT_SECONDS="0.8", EAQS_DB_SQL_THREADS="1"):
            started = time.monotonic()
            with self.assertRaisesRegex(api.QueryError, "超时") as exc:
                api.query(sql)
            TIMING["timeout_s"] = round(time.monotonic()-started, 4)
            TIMING["cause"] = type(exc.exception.__context__).__name__
            self.assertLess(TIMING["timeout_s"], 5)
        self.assertFalse(any(t.name == "eaqs-sql-timeout" for t in threading.enumerate()))
        self.assertEqual(api.query("SELECT 42 AS v")["rows"], [{"v": 42}])
        TIMING["recovered"] = True

    def test_log_no_unvalidated_name_or_literal(self):
        with TemporaryDirectory(dir=HERE) as logdir, patch.dict(os.environ, EAQS_DB_API_LOG_DIR=logdir):
            with self.assertRaises(api.QueryError):
                api.describe_table("fake_secret_table")
            with self.assertRaises(api.QueryError):
                api.query("SELECT * FROM read_text('covert_51.csv')")
            api.query("SELECT 'covert_51' AS note, 1000032311")
            payload = (Path(logdir) / "eaqs_api.jsonl").read_text(encoding="utf8")
            self.assertEqual(len(payload.splitlines()), 3)
            for word in ("fake_secret_table", "covert_51", "1000032311", "SELECT", "read_text"):
                self.assertNotIn(word, payload)
            events = [json.loads(line) for line in payload.splitlines()]
            self.assertEqual([e["rejected"] for e in events], [True, True, False])


if __name__ == "__main__":
    unittest.main(verbosity=2)
