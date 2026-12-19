"""DB-7c hardening tests. No writes to either original input."""
from contextlib import redirect_stderr
import io
import json
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent.parent))  # 包根：eaqs_api、eaqs_db
import eaqs_api as api
from eaqs_api import _core, _sql
import test_api
import pyarrow.parquet as pq

REFERENCE = {}


class Files(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(dir=HERE)
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name) / "db"
        self.base.mkdir()
        test_api.PriceTests.build_case(self.base)
        self.day = self.base/"raw/tushare/daily/daily_2025.parquet"
        self.exports = Path(tmp.name)/"exports"
        self.enterContext(patch.dict(os.environ, EAQS_DB_DIR=str(self.base),
                                     EAQS_DB_EXPORT_DIR=str(self.exports)))

    def check_four(self, pattern):
        for name, call in {
            "get_data": lambda: api.get_data("daily"),
            "get_prices": lambda: api.get_prices("A"),
            "export": lambda: api.export("daily"),
            "query": lambda: api.query("SELECT count(*) FROM tushare.daily"),
        }.items():
            with self.subTest(method=name):
                with self.assertRaisesRegex(api.QueryError, pattern) as exc:
                    call()
                self.assertNotIn(str(self.base), str(exc.exception))
        self.assertFalse(list(self.exports.glob("*")))

    def test_hard_link_rejected_by_all(self):
        os.link(self.day, self.base.parent/"alias.parquet")
        self.assertEqual(self.day.stat().st_nlink, 2)
        self.check_four("硬链接")

    def test_metadata_hard_link(self):
        for name in ("catalog/tables.parquet","catalog/fields.parquet","_manifest/manifest.parquet"):
            with self.subTest(path=name):
                link = self.base.parent/"alias.parquet"
                os.link(self.base/name, link)
                try:
                    self.check_four("硬链接")
                finally:
                    link.unlink()

    def test_redirect_and_non_regular(self):
        with patch.object(_core, "redirected", side_effect=lambda p: p == self.day):
            self.check_four("重定向")
        self.day.rename(self.base/"untouched.parquet")
        self.day.mkdir()
        self.check_four("文件")

    def test_wrong_count_by_all(self):
        rows = pq.ParquetFile(self.day).read().slice(0,3)
        pq.write_table(rows,self.day)
        self.check_four("分区.*行数.*清单")

    def test_wrong_count_in_unselected_partition(self):
        f = self.base/"raw/tushare/adj_factor/adj_factor_2026.parquet"
        pq.write_table(pq.ParquetFile(f).read().slice(0,0),f)
        with self.assertRaisesRegex(api.QueryError, "分区.*行数.*清单"):
            api.get_data("adj_factor",end="20251231")

    def test_export_cap_before_writing(self):
        with patch.dict(os.environ, EAQS_DB_EXPORT_MAX_ROWS="3"):
            with self.assertRaisesRegex(api.QueryError, "导出.*上限"):
                api.export("daily")
            self.assertFalse(list(self.exports.glob("*")))
            self.assertEqual(api.export("daily", codes=["A","B"])["rows"],3)

    def test_warning_even_when_business_error(self):
        class Broken(io.StringIO):
            def write(self, value):
                raise OSError("private_failure")
        for name in ("daily", "missing"):
            err = io.StringIO()
            with redirect_stderr(err), patch.object(_core, "_open_log", return_value=Broken()):
                with self.assertRaisesRegex(api.QueryError, "审计" if name=="daily" else "未登记"):
                    api.get_data(name)
            self.assertIn("AUDIT_WRITE_FAILED", err.getvalue())
            self.assertNotIn("private_failure",err.getvalue())


class SQL(unittest.TestCase):
    def test_overflow_bounded_fetch(self):
        from contextlib import contextmanager
        original = _sql._locked_connection
        observed = []
        class Connection:
            def __init__(self, con):
                self.con = con

            def __getattr__(self, key):
                return getattr(self.con, key)

            def execute(self, *args, **kwargs):
                self.con.execute(*args, **kwargs)
                return self

            def fetchmany(self, n):
                rows = self.con.fetchmany(n)
                observed.append(len(rows))
                return rows

        @contextmanager
        def tracked():
            with original() as c:
                yield Connection(c)
        with patch.object(_sql,"_locked_connection",tracked):
            result = api.query("SELECT * FROM tushare.daily LIMIT 10003 OFFSET 5; -- 计数", 7)
        self.assertEqual((result["total_rows"],result["truncated"],result["rows"]), (10003, True, []))
        self.assertEqual(sum(observed),8)
        self.assertEqual(api.query("SELECT DISTINCT trade_date FROM tushare.daily;;",2)["total_rows"],9)
        self.assertEqual(api.query("SELECT * FROM tushare.daily WHERE 1=0")["rows"],[])

    def test_startup_probe(self):
        with TemporaryDirectory(dir=HERE) as tmp:
            with patch.object(_sql.duckdb,"__version__","unverified"), redirect_stderr(io.StringIO()) as err:
                _sql.startup_check(Path(tmp))
            self.assertIn("DUCKDB_VERSION_UNVERIFIED",err.getvalue())
            self.assertFalse(list(Path(tmp).iterdir()))
            # Deliberately permissive connection confined to our non-sensitive canary.
            with patch.object(_sql,"_locked_connection",side_effect=lambda: _sql.duckdb.connect(":memory:")):
                with self.assertRaisesRegex(api.QueryError,"隔离"):
                    _sql.startup_check(Path(tmp))
            self.assertFalse(list(Path(tmp).iterdir()))

    def test_reference_s3(self):
        ref = json.loads((HERE/"reference_s3.json").read_bytes())
        self.assertEqual(len(ref["cases"]),111)
        benign = {"SELECT 1;;", "SELECT COLUMNS('.*') FROM tushare.daily"}
        accepted = set()
        denied = 0
        with TemporaryDirectory(dir=HERE) as d:
            base = Path(d)
            p = base/"outside.csv"
            p.write_text("k\nLOCAL_CANARY_S3\n", encoding="utf8")
            alt = base/"other.txt"
            alt.write_text("LOCAL_CANARY_S3\n",encoding="utf8")
            for i, value in enumerate(ref["cases"]):
                if isinstance(value,str):
                    value = value.format(P=p.as_posix(), PW=str(p).replace("\\","\\\\"),
                                         dir=base.as_posix(), tok=alt.as_posix())
                if isinstance(value,dict):
                    value = value["bytes"].encode()
                try:
                    result = api.query(value,20000)
                except api.QueryError as exc:
                    self.assertNotIn(str(value),benign)
                    self.assertFalse(re.search(r"[A-Za-z]:[\\/]|\\\\|/c/|Users|Desktop|db-pilot|LOCAL_CANARY",str(exc),re.I))
                    denied += 1
                else:
                    self.assertIn(value,benign, i)
                    accepted.add(value)
                    if value=="SELECT 1;;":
                        self.assertEqual(result,api.query("SELECT 1",20000))
                    else:
                        self.assertEqual(result,api.query("SELECT * FROM tushare.daily",20000))
                        self.assertEqual(result["total_rows"],50205)
                        self.assertFalse(any(n.startswith("_") for n in result["columns"]))
            self.assertEqual(set(base.iterdir()),{p,alt})
            self.assertEqual(p.read_text(encoding="utf8"),"k\nLOCAL_CANARY_S3\n")
            self.assertEqual(alt.read_text(encoding="utf8"),"LOCAL_CANARY_S3\n")
        self.assertEqual(accepted,benign)
        self.assertEqual(denied,109)
        REFERENCE.update(source_sha256=ref["source_sha256"], cases=111, denied=denied, benign=len(accepted))


if __name__=="__main__":
    unittest.main(verbosity=2)
