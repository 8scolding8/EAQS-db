from pathlib import Path
import tempfile
import unittest

import pandas as pd
pd.set_option("compute.use_numexpr", False)
from eaqs_db.catalog import SPECS
from eaqs_db.client import classify, rate, ramp, fetch, Failure
from eaqs_db.store import normalize, reconcile, partition, publish
from eaqs_db.runner import Lock, run_api


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.spec = SPECS["adj_factor"]

    def row(self, num=1., day="20261210", stamp="t1"):
        return normalize(self.spec, pd.DataFrame([dict(ts_code="000001.SZ", trade_date=day, adj_factor=num)]), {}, stamp)

    def test_contract(self):
        self.assertEqual(len(SPECS), 190)
        self.assertEqual(sum(x["batch"] == 1 for x in SPECS.values()), 71)
        self.assertTrue(SPECS["fut_trade_param_gfe"]["offset"])
        self.assertEqual(sum(not x["offset"] for x in SPECS.values()), 10)
        self.assertEqual(sum(bool(x["scope"]) for x in SPECS.values()), 24)
        self.assertEqual(SPECS["hsgt_top10"]["date"], "_p_trade_date")
        self.assertEqual(SPECS["fina_mainbz_vip"]["key"][0], "_p_type")

    def test_partition(self):
        v = pd.concat([self.row(), self.row(day="20251201")])
        self.assertEqual(set(partition(self.spec, v)), {"2025","2026"})
        publish(self.root, self.spec, v)
        f = self.root / "raw/tushare/adj_factor/adj_factor_2026.parquet"
        self.assertEqual(len(pd.read_parquet(f)), 1)

    def test_revision(self):
        base = self.row()
        same,changes = reconcile(self.spec, base, self.row(stamp="t2"))
        self.assertFalse(changes)
        self.assertEqual(same.iloc[0]._fetched_utc, "t1")
        new,changes = reconcile(self.spec, base, self.row(2, stamp="t2"))
        self.assertEqual(new.iloc[0].adj_factor, 2)
        self.assertEqual(len(changes), 1)
        self.assertEqual(changes[0]["field"], "adj_factor")

    def test_duplicate_and_conflict(self):
        v = pd.concat([self.row(), self.row(), self.row(2,stamp="t3")])
        publish(self.root, self.spec, v)
        result = pd.read_parquet(self.root / "raw/tushare/adj_factor/adj_factor_2026.parquet")
        self.assertEqual(result.adj_factor.tolist(), [2])
        self.assertTrue((self.root / "_log/conflicts/adj_factor.parquet").is_file())

    def test_multiset(self):
        s = SPECS["eco_cal"]
        row = dict(date="20260101",time=None, country="CN",currency="CNY",event="X",value="1")
        old = normalize(s,pd.DataFrame([row,row,dict(row,date="20250101")]),{},"t1")
        now = normalize(s,pd.DataFrame([dict(row,value="2")]),{},"t2")
        merged,revs = reconcile(s,old,now,{"20260101"})
        self.assertEqual(len(merged),2)
        self.assertEqual(sorted(t["kind"] for t in revs),["added","removed","removed"])
        self.assertTrue(merged.time.isna().all())

    def test_rate(self):
        self.assertLessEqual(rate(SPECS["stock_basic"]),40)
        self.assertEqual([ramp(i) for i in [0,599,600,1199,1200]], [2,2,4,4,8])
        self.assertEqual(classify(1,"每小时最多访问"), "quota")
        self.assertEqual(classify(1,"每分钟最多访问"), "minute")

    def test_lock(self):
        with Lock(self.root):
            with self.assertRaises(RuntimeError):
                with Lock(self.root):
                    self.fail()
        with Lock(self.root):
            pass

    def test_no_blind_paging(self):
        spec = dict(SPECS["namechange"], limit=2)
        calls=[]
        def call(spec,params):
            calls.append(params)
            return pd.DataFrame({"name":["a","b"]}),False
        with self.assertRaises(Failure):
            fetch(spec,dict(start_date="20260105",end_date="20260105"),call)
        self.assertEqual(len(calls),1)

    def test_resume(self):
        called = []
        def call(spec,params):
            day = params["trade_date"]
            called.append(day)
            if len(called)==2:
                raise KeyboardInterrupt()
            return self.row(day=day)[self.spec["fields"]],False
        plan = [{"trade_date":day} for day in ("20261209","20261210","20261211")]
        with self.assertRaises(KeyboardInterrupt):
            run_api(self.root,self.spec,plan,call)
        run_api(self.root,self.spec,plan,call)
        run_api(self.root,self.spec,plan,call)
        self.assertEqual(called,["20261209","20261210","20261210","20261211"])
