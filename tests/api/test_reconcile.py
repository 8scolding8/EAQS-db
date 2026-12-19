"""Independent pilot oracles: read physical Parquet, never API readers or DuckDB."""
from collections import defaultdict
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent.parent))  # 包根：eaqs_api、eaqs_db
import eaqs_api as api
import pyarrow.parquet as pq

ROOT = Path(os.environ["EAQS_DB_DIR"])
CHECKS = []
CATALOG = []


def physical(name, columns=None):
    rows = []
    names = None
    for fn in sorted((ROOT / "raw/tushare" / name).glob("*.parquet")):
        file = pq.ParquetFile(fn)
        names = columns or [n for n in file.schema_arrow.names
                            if n not in ("_src", "_fetched_utc") and not n.startswith("_p_")]
        rows.extend(file.read(columns=names).to_pylist())
    if not rows:
        raise AssertionError("no physical sample")
    for row in rows:
        for k, v in row.items():
            if isinstance(v, float) and not math.isfinite(v):
                row[k] = None
    return names, rows


def sha(rows):
    return hashlib.sha256(json.dumps(rows, ensure_ascii=False, sort_keys=True, allow_nan=False,
                                     separators=(",", ":")).encode()).hexdigest()


class ReconcileTests(unittest.TestCase):
    def compare(self, case, sql, columns, expected):
        result = api.query(sql, limit=20000)
        self.assertFalse(result["truncated"], case)
        self.assertEqual(result["columns"], columns)
        self.assertEqual(result["total_rows"], len(expected))
        self.assertEqual(len(result["rows"]), len(expected))
        diff = sum(a[k] != b[k] for a, b in zip(expected, result["rows"], strict=True) for k in columns)
        left, right = sha(expected), sha(result["rows"])
        CHECKS.append([case, len(expected), len(columns), len(expected)*len(columns), diff, left, right, sql])
        self.assertEqual(diff, 0, case)
        self.assertEqual(left, right, case)

    def test_five_tables(self):
        for name in ("daily", "fund_daily", "weekly", "stock_basic", "trade_cal"):
            with self.subTest(table=name):
                fields, data = physical(name)
                condition = ""
                keys = ["ts_code", "trade_date"]
                if name in ("daily", "fund_daily"):
                    data = [r for r in data if r["trade_date"] == "20261211"]
                    condition = " WHERE trade_date='20261211'"
                elif name == "stock_basic":
                    keys = ["ts_code"]
                elif name == "trade_cal":
                    keys = ["exchange", "cal_date"]
                self.assertGreater(len(data), 0)
                data.sort(key=lambda r: tuple(r[k] for k in keys))
                sql = f"SELECT * FROM tushare.{name}{condition} ORDER BY " + ", ".join(keys)
                self.compare(name, sql, fields, data)

    def test_two_table_join(self):
        keys = ["ts_code", "trade_date"]
        _, left = physical("daily", keys + ["close"])
        _, factors = physical("adj_factor", keys + ["adj_factor"])
        lookup = {(r["ts_code"], r["trade_date"]): r["adj_factor"] for r in factors}
        self.assertEqual(len(lookup), len(factors))
        rows = []
        for r in left:
            if r["trade_date"] != "20261211":
                continue
            key = (r["ts_code"], r["trade_date"])
            factor = lookup.get(key)
            hfq = None if factor is None or r["close"] is None else factor * r["close"]
            rows.append(dict(r, adj_factor=factor, hfq=hfq))
        rows.sort(key=lambda r: r["ts_code"])
        sql = ("WITH d AS (SELECT ts_code, trade_date, close FROM tushare.daily WHERE trade_date='20261211') "
               "SELECT d.ts_code, d.trade_date, d.close, f.adj_factor, d.close*f.adj_factor AS hfq "
               "FROM d LEFT JOIN tushare.adj_factor f USING(ts_code, trade_date) ORDER BY d.ts_code")
        self.compare("daily + adj_factor", sql, keys + ["close", "adj_factor", "hfq"], rows)

    def test_grouped_aggregation(self):
        _, raw = physical("index_daily", ["trade_date", "ts_code", "close"])
        groups = defaultdict(list)
        for item in raw:
            groups[item["trade_date"]].append(item)
        rows = []
        for day, group in sorted(groups.items()):
            prices = [r["close"] for r in group if r["close"] is not None]
            rows.append(dict(trade_date=day, n=len(group), codes=len({r["ts_code"] for r in group}),
                             prices=len(prices), min_price=min(prices), max_price=max(prices),
                             mean_price=round(math.fsum(prices) / len(prices), 6)))
        sql = ("SELECT trade_date, count(*) AS n, count(distinct ts_code) AS codes, count(close) AS prices, "
               "min(close) AS min_price, max(close) AS max_price, round(avg(close),6) AS mean_price "
               "FROM tushare.index_daily GROUP BY trade_date ORDER BY trade_date")
        self.compare("index_daily aggregate", sql, list(rows[0]), rows)

    def test_catalog_exposure(self):
        tables = pq.ParquetFile(ROOT / "catalog/tables.parquet").read().to_pylist()
        parts = pq.ParquetFile(ROOT / "_manifest/manifest.parquet").read(
            columns=["api", "path", "rows"]).to_pylist()
        active = defaultdict(list)
        for item in parts:
            active[item["api"]].append(item)
        for record in tables:
            name = record["api"]
            # tushare 的表是接口名，SQL 写 tushare."接口名"；其他来源是「来源.名称」，SQL 写 "来源"."名称"
            self.assertRegex(name, r"^[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)?$")
            schema, _, short = name.rpartition(".")
            sql = f'SELECT count(*) AS n FROM "{schema or "tushare"}"."{short}"'
            with self.subTest(table=name):
                if not active[name]:
                    with self.assertRaises(api.QueryError):
                        api.query(sql)
                    CATALOG.append([name, 0, 0, "denied", "ok"])
                    continue
                count = sum(x["rows"] for x in active[name])
                got = api.query(sql)["rows"][0]["n"]
                self.assertEqual(got, count)
                self.assertEqual(got, record["rows"])
                CATALOG.append([name, len(active[name]), count, got, "ok"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
