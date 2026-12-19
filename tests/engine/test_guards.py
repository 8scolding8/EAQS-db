from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

import pandas as pd
pd.set_option("compute.use_numexpr",False)

from eaqs_db.catalog import SPECS,units
from eaqs_db.client import Budget,Failure,fetch
from eaqs_db.files import Lock,save
from eaqs_db.runner import run_api
from eaqs_db.checks import check
from eaqs_db.overview import manifest,status
from eaqs_db.store import normalize,partition,publish


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.s=SPECS["adj_factor"]

    def test_190_rendered(self):
        for s in SPECS.values():
            with self.subTest(api=s["api"]):
                plan=units(s,"20261216","20260930",["20261215","20261216"],["000001.SZ"])
                self.assertTrue(plan)
                self.assertTrue(all("{" not in str(x) for unit in plan for x in unit.values()))
                self.assertEqual(len(s["fields"]),len(s["types"]))
                self.assertFalse(set(s["key"])-set(s["fields"])-{"_p_"+n for n in s["extra"]})

    def test_no_drop_unknown_date(self):
        s=dict(SPECS["etf_basic"],mode="by_range")  # Exercise a dated, non-snapshot layout.
        v=normalize(s,pd.DataFrame({"ts_code":["0","1"],"list_date":[None,"20201001"]}),{},"stamp")
        self.assertEqual(set(partition(s,v)),{"0000","2020"})
        self.assertTrue(pd.isna(v.list_date.iloc[0]))

    def test_unreturned_column_and_derived(self):
        s=SPECS["fut_rcpt_mat"]
        df=normalize(s,pd.DataFrame({"trade_date":["20261210"]}),{},"stamp")
        self.assertTrue(df.fut_code.isna().all())
        s=SPECS["hsgt_top10"]
        df=normalize(s,pd.DataFrame({"ts_code":["001"]}),{"trade_date":"20261211"},"stamp")
        self.assertEqual(df._p_trade_date.tolist(),["20261211"])
        with self.assertRaises(Failure):
            normalize(s,pd.DataFrame({"bogus":["x"]}),{},"stamp")

    def test_offset_boundary(self):
        def query(s,p):
            pos=p.get("offset",0)
            data=[1,2,3,4][pos:pos+p.get("limit",2)]
            return pd.DataFrame({"foo":data}),len(data)==2
        rows=fetch(dict(self.s,limit=2),{},query)
        self.assertEqual(rows.foo.tolist(),[1,2,3,4])

    def test_repeated_page(self):
        with self.assertRaisesRegex(Failure,"重复页"):
            fetch(dict(self.s,limit=2),{},lambda s,p:(pd.DataFrame({"foo":[1,2]}),True))

    def test_partition_threshold(self):
        def query(s,p):
            self.assertNotIn("offset",p)
            if p["start_date"]!=p["end_date"]:
                return pd.DataFrame({"n":[1,2]}),False
            return pd.DataFrame({"n":[int(p["start_date"])]}),False
        rows=fetch(dict(SPECS["namechange"],limit=2),dict(start_date="20260101",end_date="20260104"),query)
        self.assertEqual(rows.n.tolist(),[20260101,20260102,20260103,20260104])

    def test_no_unplanned_write(self):
        with self.assertRaises(Failure):
            normalize(self.s,pd.DataFrame({"adj_factor":["not-numeric"]}),{},"stamp")
        self.assertFalse((self.root/"raw").exists())

    def test_retry_only_failures_and_empty(self):
        asked=[]
        def query(s,p):
            asked.append(p["trade_date"])
            if len(asked)==2:
                raise Failure("source detail")
            return pd.DataFrame(),False
        pp=[dict(trade_date=x)for x in ("20261102","20261103","20261104")]
        state=run_api(self.root,self.s,pp,query)
        self.assertEqual(state["state"],"failed")
        self.assertEqual(state["detail"],"source detail")
        state=run_api(self.root,self.s,pp,query,retry=True)
        self.assertEqual(state["state"],"done")
        self.assertEqual(asked,["20261102","20261103","20261104","20261103"])
        self.assertTrue(all(r["state"]=="empty"for r in state["units"].values()))

    def test_update_log(self):
        d=dict(ts_code="X",trade_date="20260106",adj_factor=1.0)
        publish(self.root,self.s,normalize(self.s,pd.DataFrame([d]),{},"t1"))
        data=normalize(self.s,pd.DataFrame([dict(d,adj_factor=2.)]),{},"t2")
        publish(self.root,self.s,data,update=True)
        publish(self.root,self.s,data,update=True)
        self.assertEqual(len(pd.read_parquet(self.root/"_log/revisions.parquet")),1)
        manifest(self.root)
        ck=check(self.root,"20260106")
        self.assertEqual(ck["adj_factor"]["level"],"OK")
        out=status(self.root,end="20260106")
        self.assertEqual(out["summary"]["rows"],1)
        self.assertEqual(len(out["tables"]),190)
        self.assertTrue(out["last_backup"] is None)

    def test_multiset_empty_replacement(self):
        s=SPECS["eco_cal"]
        day="20261101"
        v=normalize(s,pd.DataFrame({"date":[day,day,"20261102"]}),{},"stamp")
        publish(self.root,s,v)
        result=publish(self.root,s,v.iloc[:0],update=True,covered={day},include=["2026"])
        self.assertEqual((result["rows"],result["revisions"]),(3,0))
        self.assertEqual(result["withdrawn"],0)

    def test_persistent_budget(self):
        path=self.root/"gate.sqlite"
        a=Budget(path,cap=1)
        n,_,_=a.reserve(self.s)
        a.finish(n,"adj_factor","ok","")
        a.close()
        b=Budget(path,cap=1)
        try:
            with self.assertRaisesRegex(Failure,"总闸"):
                b.reserve(self.s)
        finally:b.close()

    def test_quota_and_ramp(self):
        gate=Budget(self.root/"cap.sqlite")
        try:
            gate.last_change=time.time()-1205
            self.assertEqual(gate.concurrency(),8)
            n,_,_=gate.reserve(self.s)
            gate.finish(n,"adj_factor","minute","账号每分钟访问限制")
            self.assertEqual(gate.concurrency(),4)
            self.assertEqual(gate.slow["adj_factor"],1)
            n,_,_=gate.reserve(SPECS["stock_basic"])
            gate.finish(n,"stock_basic","quota","每小时最多访问 10 次")
            with self.assertRaisesRegex(Failure,"每小时"):
                gate.reserve(SPECS["stock_basic"])
        finally:gate.close()

    def test_interrupt_and_disk(self):
        plan=[dict(trade_date="20261201")]
        call=lambda s,p:self.fail("should not call")
        a=run_api(self.root,self.s,plan,call,deadline=time.monotonic()-1)
        self.assertEqual(a["state"],"paused")
        # 停线固定为 20 GB，不随本机 config/local.toml 变（GitHub 上的自动验证把停线设成 1 GB）
        with patch("eaqs_db.paths.stop_gb",return_value=20),patch("eaqs_db.stage.disk",return_value=19_000_000_000):
            b=run_api(self.root,self.s,plan,call)
            self.assertEqual(b["state"],"paused")
            self.assertIn("20 GB",b["detail"])

    def test_reclaim_stale_lock(self):
        f=self.root/"_log/writer.lock"
        save(f,dict(pid=999999999))
        with Lock(self.root):
            self.assertTrue(f.exists())
