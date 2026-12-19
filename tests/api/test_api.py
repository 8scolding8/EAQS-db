"""Public API acceptance checks for the DB-7a pilot. Run with Python -I -B -X utf8."""
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import pandas as pd
pd.set_option("compute.use_numexpr", False)
import pyarrow.parquet as pq

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent.parent))  # 包根：eaqs_api、eaqs_db
ROOT = Path(os.environ["EAQS_DB_DIR"])
if __name__ == "__main__":
    os.environ["EAQS_DB_EXPORT_DIR"] = str(HERE / "exports")
    os.environ["EAQS_DB_API_LOG_DIR"] = str(HERE / "logs")


class CatalogTests(unittest.TestCase):
    def test_catalog_and_status_match_offline_inputs(self):
        import eaqs_api as api
        tables = pq.read_table(ROOT / "catalog/tables.parquet").to_pylist()
        checks = json.loads((ROOT / "_log/checks.json").read_bytes())
        status = json.loads((ROOT / "_status/status.json").read_bytes())
        listing = api.list_tables()
        self.assertEqual([r["api"] for r in listing["rows"]], sorted(t["api"] for t in tables))
        self.assertEqual(listing["total_rows"], len(tables))
        self.assertTrue(all(r["check"] == checks[r["api"]]["level"] for r in listing["rows"]))
        summary = api.data_status()
        self.assertEqual(summary["last_update_utc"], status["last_update"]["utc"])
        for field in ("ok", "warn", "fail", "pending"):
            self.assertEqual(summary["summary"][field], status["summary"][field])
        self.assertEqual({x["api"] for x in summary["problems"]},
                         {a for a, v in checks.items() if v["level"] != "OK"})
        self.assertTrue(all(x["reason"] for x in summary["problems"]))
        self.assertIsNotNone(summary["last_check_utc"])
        json.dumps([listing, summary], allow_nan=False)

    def test_group_data_and_keyword(self):
        import eaqs_api as api
        subset = api.list_tables(group="股票数据 / 行情数据", keyword="日线", with_data=True)
        self.assertIn("daily", [r["api"] for r in subset["rows"]])
        self.assertTrue(all(r["group"] == "股票数据 / 行情数据" and "日线" in r["name"]
                            and r["rows"] > 0 for r in subset["rows"]))
        empty = api.list_tables(with_data=False, as_dataframe=True)
        self.assertTrue(empty["rows"].isna().all())
        self.assertIn("daily", api.list_tables(keyword="DAILY", as_dataframe=True).api.tolist())
        self.assertEqual(api.list_tables(keyword="***")["rows"], [])

    def test_description_has_key_fields_and_only_issues(self):
        import eaqs_api as api
        from shutil import copyfile
        from tempfile import TemporaryDirectory

        detail = api.describe_table("stk_limit")
        self.assertEqual(detail["primary_key"], ["ts_code", "trade_date"])
        self.assertEqual(detail["date_field"], "trade_date")
        actual = json.loads((ROOT / "_log/checks.json").read_bytes())["stk_limit"]
        self.assertEqual(detail["check"], actual["level"])
        self.assertEqual(detail["issues"], [x for x in actual["issues"] if x["level"] != "OK"])

        # A refreshed pilot can be healthy. Keep the original failure case deterministic.
        with TemporaryDirectory(dir=HERE) as tmp, patch.dict(os.environ, EAQS_DB_DIR=tmp):
            base = Path(tmp)
            (base / "catalog").mkdir()
            for name in ("tables.parquet", "fields.parquet"):
                copyfile(ROOT / "catalog" / name, base / "catalog" / name)
            (base / "_log").mkdir()
            issues = [{"level": level, "rule": "fixture"} for level in ("OK", "WARN", "FAIL")]
            checks = {"stk_limit": {"level": "FAIL", "issues": issues}}
            (base / "_log/checks.json").write_text(json.dumps(checks), encoding="utf-8")
            failed = api.describe_table("stk_limit")
            self.assertEqual(failed["check"], "FAIL")
            self.assertTrue(failed["issues"])
            self.assertTrue(all(x["level"] != "OK" for x in failed["issues"]))
            self.assertEqual(failed["issues"], issues[1:])
        self.assertTrue({"primary", "backup", "note", "updated_utc", "first_date",
                         "last_date", "checked_utc"} <= detail.keys())
        self.assertTrue({"field", "type", "meaning", "unit", "all_null"} <= detail["fields"][0].keys())
        self.assertIsNone(api.describe_table("stock_basic")["date_field"])
        self.assertEqual(api.describe_table("monthly")["check"], "未下载")
        json.dumps(detail, allow_nan=False)

    def test_missing_root_or_catalog_fails_closed(self):
        import eaqs_api as api
        for path in ("", str(HERE / "absent")):
            with patch.dict(os.environ, EAQS_DB_DIR=path):
                with self.assertRaisesRegex(ValueError, "EAQS_DB_DIR|数据根|目录") as error:
                    api.list_tables()
                self.assertNotIn(str(HERE), str(error.exception))


class DataTests(unittest.TestCase):
    def test_range_projection_and_repeatability(self):
        import eaqs_api as api
        args = dict(codes=["000002.SZ", "000001.SZ", "000001.SZ"],
                    start="20261210", end="20261211", fields=["close", "ts_code", "trade_date"])
        result = api.get_data("daily", **args)
        self.assertEqual(result["columns"], args["fields"])
        self.assertEqual(result["total_rows"], 4)
        self.assertEqual(result["tables"], ["daily"])
        self.assertEqual(result["rows"][1],
                         {"close": 12.1, "ts_code": "000001.SZ", "trade_date": "20261211"})
        self.assertEqual(result, api.get_data("daily", **args))
        df = api.get_data("daily", as_dataframe=True, **args)
        self.assertEqual(df.to_dict("records"), result["rows"])
        self.assertEqual(df.attrs["total_rows"], 4)
        self.assertEqual(api.get_data("daily", **dict(args, fields="close"))["rows"],
                         [{"close": rec["close"]} for rec in result["rows"]])

    def test_code_column_dates_and_period_granularity(self):
        import eaqs_api as api
        with self.assertRaisesRegex(ValueError, "exchange.*cal_date.*code_field"):
            api.get_data("trade_cal", codes="SSE")
        days = api.get_data("trade_cal", codes="SSE", code_field="exchange",
                            start="20261211", end="20261211", fields="cal_date")
        self.assertEqual(days["rows"], [{"cal_date": "20261211"}])
        for table in ("stock_basic", "hm_list"):
            with self.assertRaisesRegex(ValueError, "快照|日期列"):
                api.get_data(table, start="20261211")
        for start in (20261211, "2026-12-11", "20260229", "20261301", "２０２６１２１１"):
            with self.assertRaises(ValueError):
                api.get_data("daily", start=start)
        with self.assertRaises(ValueError):
            api.get_data("daily", start="20261211", end="20261210")
        self.assertEqual(api.get_data("cn_gdp", start="20260930", end="20260930",
                                      fields="quarter")["rows"], [{"quarter": "2026Q3"}])
        months = api.get_data("broker_recommend", start="20261201", fields="month")
        self.assertEqual({r["month"] for r in months["rows"]}, {"202612"})

    def test_nulls_empty_and_technical_columns(self):
        import eaqs_api as api
        data = api.get_data("stock_basic", codes="000001.SZ")
        self.assertNotIn("_src", data["columns"])
        self.assertNotIn("_fetched_utc", data["columns"])
        self.assertIsNone(data["rows"][0]["delist_date"])
        json.dumps(data, allow_nan=False)
        tech = api.get_data("daily", codes="000001.SZ", fields=["_src", "_fetched_utc"])
        self.assertTrue(tech["rows"][0]["_src"])
        for kwargs in (dict(codes=[]), dict(codes="NO-SUCH-CODE"), dict(end="19000101")):
            empty = api.get_data("daily", **kwargs)
            self.assertEqual(empty["rows"], [])
            self.assertFalse(empty["truncated"])
        empty = api.get_data("monthly")
        self.assertEqual(empty["total_rows"], 0)
        self.assertIn("窗口内无数据", empty["availability"])
        self.assertNotIn("_p_type", api.get_data("fina_mainbz_vip", codes=[])["columns"])

    def test_limits_and_bad_inputs(self):
        import eaqs_api as api
        day = dict(start="20261211", end="20261211")
        overflow = api.get_data("daily", **day)
        self.assertEqual(overflow["total_rows"], 5579)
        self.assertTrue(overflow["truncated"])
        self.assertEqual(overflow["rows"], [])
        self.assertIn("export", overflow["message"])
        self.assertEqual(len(api.get_data("daily", fields="close", limit=5579, **day)["rows"]), 5579)
        self.assertTrue(api.get_data("daily", limit=20000, as_dataframe=True).attrs["truncated"])
        for limit in (-1, 0, 20001, 2.5, True, "5"):
            with self.assertRaises(ValueError):
                api.get_data("daily", limit=limit)
        for bad in ("missing", "../daily", "d../x", "daily.exe", r"C:\tmp\daily", "/daily",
                    "daily*", "daily:stream", "daily?", "..", "daily\x00", "daily\n", "Ａ", ""):
            for call in (lambda: api.describe_table(bad), lambda: api.get_data(bad),
                         lambda: api.get_data("daily", fields=[bad]),
                         lambda: api.get_data("daily", code_field=bad)):
                with self.assertRaises(ValueError) as error:
                    call()
                self.assertNotIn(str(ROOT), str(error.exception))
                self.assertNotIn("C:", str(error.exception))
        for params in ({"codes": [None]}, {"fields": []}, {"fields": ["vol", "vol"]},
                       {"fields": ["adj_factor"]}, {"codes": [1]}, {"as_dataframe": 1}):
            with self.assertRaises(ValueError):
                api.get_data("daily", **params)

    def test_other_year_data_pages_pruned_but_footer_still_required(self):
        import eaqs_api as api
        from tempfile import TemporaryDirectory
        with TemporaryDirectory(dir=HERE) as tmp, patch.dict(os.environ, EAQS_DB_DIR=tmp):
            base = Path(tmp)
            PriceTests.build_case(base)
            wrong_year = base / "raw/tushare/adj_factor/adj_factor_2026.parquet"
            from eaqs_api import _query
            with patch.object(_query.ds, "dataset", wraps=_query.ds.dataset) as dataset:
                result = api.get_data("adj_factor", end="20251231", fields=["ts_code", "adj_factor"])
                scan_paths = dataset.call_args.args[0]
                self.assertEqual([Path(p).name for p in scan_paths], ["adj_factor_2025.parquet"])
            self.assertEqual(result["rows"], [{"ts_code": "A", "adj_factor": 2.0},
                                              {"ts_code": "B", "adj_factor": 3.0}])
            wrong_year.write_bytes(b"unreadable partition")
            with self.assertRaisesRegex(api.QueryError, "分区文件尾部"):
                api.get_data("adj_factor", end="20251231")
            with self.assertRaises(ValueError) as error:
                api.get_data("adj_factor", start="20260101")
            self.assertNotIn(str(base), str(error.exception))

    def test_tampered_manifest_path_and_missing_catalog_fail_closed(self):
        import eaqs_api as api
        from tempfile import TemporaryDirectory
        import pyarrow as pa
        with TemporaryDirectory(dir=HERE) as tmp, patch.dict(os.environ, EAQS_DB_DIR=tmp):
            base = Path(tmp)
            with self.assertRaisesRegex(ValueError, "目录"):
                api.get_data("daily")
            PriceTests.build_case(base)
            manifest = base / "_manifest/manifest.parquet"
            items = pq.ParquetFile(manifest).read().to_pylist()
            next(r for r in items if r["api"] == "daily")["path"] = "raw/tushare/daily/../bad.parquet"
            pq.write_table(pa.Table.from_pylist(items), manifest)
            with self.assertRaisesRegex(ValueError, "清单"):
                api.get_data("daily")

    def test_prunes_unrelated_years_and_reads_only_projected_values(self):
        import eaqs_api as api
        result = api.get_data("stk_week_month_adj", codes="000589.SZ", start="19960101",
                              end="19971231", fields=["trade_date", "close"])
        self.assertEqual({r["trade_date"][:4] for r in result["rows"]}, {"1996", "1997"})
        self.assertEqual(result["columns"], ["trade_date", "close"])
        self.assertEqual(result["partitions"], 2)
        self.assertEqual(api.get_data("stk_week_month_adj", end="19951231")["partitions"], 0)


class PriceTests(unittest.TestCase):
    def test_market_price_projection_and_overflow(self):
        import eaqs_api as api
        day = dict(start="20261211", end="20261211")
        got = api.get_prices(["000001.SZ"], fields=["close", "vol", "amount"], **day)
        self.assertEqual(got["tables"], ["daily", "adj_factor"])
        self.assertEqual(got["rows"][0]["close"], 12.1)
        self.assertEqual(got["rows"][0]["adj_factor"], 142.0699)
        self.assertEqual(got["rows"][0]["adjust"], "none")
        self.assertIsNone(got["rows"][0]["anchor_date"])
        self.assertNotIn("trade_date", got["columns"])
        overflow = api.get_prices(None, adjust="qfq", **day)
        self.assertEqual((overflow["total_rows"], overflow["rows"]), (5579, []))
        self.assertTrue(overflow["truncated"])
        self.assertIn("export", overflow["message"])
        for params in ({"adjust": "bad"}, {"asset": "bond"}, {"fields": ["secret"]},
                       {"asof": "20261032"}, {"limit": 20001}):
            with self.assertRaises(ValueError):
                api.get_prices("000001.SZ", **params)
        for empty in (None, "qfq", "hfq"):
            data = api.get_prices([], adjust=empty or "none", **day)
            self.assertEqual(data["rows"], [])
            self.assertEqual(data["missing_factor_rows"], 0)

    def test_fund_five_prices_and_raw_turnover(self):
        import eaqs_api as api
        raw = pq.read_table(ROOT / "raw/tushare/fund_daily/fund_daily_2026.parquet").to_pandas()
        factors = pq.read_table(ROOT / "raw/tushare/fund_adj/fund_adj_2026.parquet").to_pandas()
        merged = raw.merge(factors[["ts_code", "trade_date", "adj_factor"]],
                           on=["ts_code", "trade_date"], validate="one_to_one")
        sample = merged[merged.adj_factor != 1].dropna(subset=["pre_close"]).iloc[0]
        got = api.get_prices(sample.ts_code, sample.trade_date, sample.trade_date,
                             adjust="hfq", asset="fund", as_dataframe=True)
        self.assertEqual(got.attrs["tables"], ["fund_daily", "fund_adj"])
        for key in ("open", "high", "low", "close", "pre_close"):
            self.assertEqual(got.at[0, key], sample[key] * sample.adj_factor)
        for key in ("vol", "amount"):
            self.assertEqual(got.at[0, key], sample[key])

    def test_per_code_anchors_asof_and_no_imputation(self):
        import eaqs_api as api
        from tempfile import TemporaryDirectory
        with TemporaryDirectory(dir=HERE) as tmp, patch.dict(os.environ, EAQS_DB_DIR=tmp):
            self.build_case(Path(tmp))
            def price(**kwargs):
                return api.get_prices(["B", "A", "C"], "20251230", "20251231",
                                      fields=["ts_code", "trade_date", "close", "vol"], **kwargs)
            latest = price(adjust="qfq")
            self.assertEqual([r["close"] for r in latest["rows"]], [5, None, 8, None])
            self.assertEqual([r["vol"] for r in latest["rows"]], [101, 103, 102, 104])
            self.assertEqual([r["anchor_date"] for r in latest["rows"]],
                             ["20260102", "20260102", "20251230", None])
            self.assertEqual(latest["missing_factor_rows"], 2)
            self.assertEqual(latest["missing_anchor_rows"], 1)
            self.assertEqual(latest["missing_adjustment_rows"], 2)
            self.assertEqual([r["close"] for r in price(adjust="hfq")["rows"]], [20, None, 24, None])
            self.assertEqual([r["close"] for r in price()["rows"]], [10, 11, 8, 9])
            anchored = price(adjust="qfq", asof="20260101")
            self.assertEqual(anchored["rows"][0]["close"], 10)
            self.assertEqual(anchored["rows"][0]["anchor_date"], "20251230")
            too_early = price(adjust="qfq", asof="20250101")
            self.assertEqual(too_early["missing_anchor_rows"], 4)
            self.assertTrue(all(x["close"] is None for x in too_early["rows"]))
            json.dumps([latest, anchored, too_early], allow_nan=False)

    @staticmethod
    def build_case(base):
        # Hand-worked two-year case with a missing day, a missing stock and different anchors.
        import pyarrow as pa
        (base / "catalog").mkdir()
        (base / "_manifest").mkdir()
        tables, fields, parts = [], [], []
        examples = {
            "daily": (["ts_code", "trade_date", "close", "vol"],
                      [("B", "20251230", 8., 102), ("A", "20251230", 10., 101),
                       ("A", "20251231", 11., 103), ("C", "20251231", 9., 104)]),
            "adj_factor": (["ts_code", "trade_date", "adj_factor"],
                           [("A", "20251230", 2.), ("B", "20251230", 3.),
                            ("A", "20260102", 4.)])
        }
        for api, (names, records) in examples.items():
            (base / "raw/tushare" / api).mkdir(parents=True)
            years = {r[1][:4] for r in records}
            for year in sorted(years):
                part = [dict(zip(names, r)) for r in records if r[1][:4] == year]
                rel = f"raw/tushare/{api}/{api}_{year}.parquet"
                pq.write_table(pa.Table.from_pylist(part), base / rel)
                parts.append(dict(path=rel, api=api, rows=len(part)))
            tables.append(dict(api=api, key="ts_code + trade_date", mode="by_day", date="trade_date",
                               files=len(years), rows=len(records), availability="有数据", updated_utc=None))
            fields.extend(dict(api=api, ordinal=i, field=n) for i, n in enumerate(names))
        for name, data in (("catalog/tables", tables), ("catalog/fields", fields),
                           ("_manifest/manifest", parts)):
            pq.write_table(pa.Table.from_pylist(data), base / f"{name}.parquet")


class ExportTests(unittest.TestCase):
    def test_overflow_roundtrip_in_both_formats(self):
        import eaqs_api as api
        base = Path(os.environ["EAQS_DB_EXPORT_DIR"])
        args = dict(start="20261211", end="20261211", fields=["ts_code", "close", "vol"])
        rejected = api.get_data("daily", **args)
        expected = api.get_data("daily", **args, limit=20000, as_dataframe=True)
        self.assertTrue(rejected["truncated"])
        for fmt in ("csv", "parquet"):
            info = api.export("daily", fmt=fmt, **args)
            self.assertEqual(info["rows"], rejected["total_rows"])
            self.assertEqual(Path(info["filename"]).name, info["filename"])
            dest = base / info["filename"]
            self.assertEqual(dest.stat().st_size, info["bytes"])
            readback = (pd.read_csv(dest, float_precision="round_trip") if fmt == "csv"
                        else pq.read_table(dest).to_pandas())
            pd.testing.assert_frame_equal(readback, expected, check_dtype=False, check_exact=True)
        empty = api.export("daily", codes=[], fields="close")
        self.assertEqual(pq.read_table(base / empty["filename"]).column_names, ["close"])
        self.assertEqual(empty["rows"], 0)

    def test_unsafe_log_setting_cannot_leave_an_unreported_export(self):
        import eaqs_api as api
        from tempfile import TemporaryDirectory
        with TemporaryDirectory(dir=HERE) as tmp:
            base, dest = Path(tmp) / "fake_db", Path(tmp) / "exports"
            base.mkdir()
            PriceTests.build_case(base)
            with patch.dict(os.environ, EAQS_DB_DIR=str(base), EAQS_DB_API_LOG_DIR=str(base / "_unsafe"),
                            EAQS_DB_EXPORT_DIR=str(dest)):
                with self.assertRaises(ValueError):
                    api.export("daily")
                self.assertFalse((base / "_unsafe").exists())
                self.assertEqual(list(dest.glob("*")), [])

    def test_reject_bad_export_targets(self):
        import eaqs_api as api
        for invalid in (dict(fmt="../csv"), dict(fmt="json"), dict(filename="mine.csv"),
                        dict(fields=["fake"]), dict(path="/foo")):
            with self.assertRaises(ValueError):
                api.export("trade_cal", **invalid)
        for configured in ("", str(ROOT), str(ROOT / "_exports"), "relative"):
            with patch.dict(os.environ, EAQS_DB_EXPORT_DIR=configured):
                with self.assertRaises(ValueError) as error:
                    api.export("trade_cal", codes="SSE", code_field="exchange")
                self.assertNotIn(str(ROOT), str(error.exception))

    def test_cleanup_skips_foreign_recent_and_replaced_files(self):
        import eaqs_api as api
        import time
        from tempfile import TemporaryDirectory
        with TemporaryDirectory(dir=HERE) as tmp, patch.dict(os.environ, EAQS_DB_EXPORT_DIR=tmp):
            base = Path(tmp)
            own, fresh, replaced = [base / api.export("trade_cal")["filename"] for _ in range(3)]
            fake = base / ("eaqs_export_" + "a" * 32 + ".parquet")
            fake.write_bytes(b"foreign file")
            replaced.write_bytes(b"not the original content")
            old = time.time() - 8 * 86400
            for p in (own, replaced, fake):
                os.utime(p, (old, old))
            self.assertEqual(api.cleanup_exports()["deleted"], 1)
            self.assertFalse(own.exists())
            self.assertTrue(all(p.exists() for p in (fresh, fake, replaced)))
            self.assertEqual(api.cleanup_exports()["deleted"], 0)

    def test_audit_one_event_per_call_no_literals(self):
        import eaqs_api as api
        from tempfile import TemporaryDirectory
        with TemporaryDirectory(dir=HERE) as tmp, patch.dict(os.environ, EAQS_DB_API_LOG_DIR=tmp):
            api.get_prices("000001.SZ", "20261211", "20261211")
            api.get_data("daily", fields="close")
            with self.assertRaises(ValueError):
                api.get_data("../sensitive")
            data = (Path(tmp) / "eaqs_api.jsonl").read_text(encoding="utf-8")
            entries = [json.loads(s) for s in data.splitlines()]
            self.assertEqual([r["returned_rows"] for r in entries], [1, 0, 0])
            self.assertEqual([r["rejected"] for r in entries], [False, True, True])
            self.assertTrue(all({"utc", "params", "function", "elapsed_ms"} <= r.keys() for r in entries))
            for value in ("sensitive", "20261211", "000001.SZ", "142.0699", "close", str(ROOT)):
                self.assertNotIn(value, data)
        with patch.dict(os.environ, EAQS_DB_API_LOG_DIR=""):
            self.assertEqual(api.get_data("trade_cal")["total_rows"], 22)


if __name__ == "__main__":
    unittest.main(verbosity=2)
