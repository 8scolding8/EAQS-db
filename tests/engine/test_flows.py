import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
import pandas as pd
pd.set_option("compute.use_numexpr",False)
from eaqs_db.catalog import SPECS
from eaqs_db.client import Failure
from eaqs_db.files import load
from eaqs_db.runner import Collector,run_api
from eaqs_db.store import normalize,publish
from eaqs_db.overview import manifest


class FlowTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name)
        client=Mock()
        client.budget.concurrency.return_value=2
        client.count=0
        self.c=Collector(self.root,None,client)

    def test_unseeded_update(self):
        self.c.current=[]
        with self.assertRaisesRegex(Failure,"基线"):
            self.c.plan(SPECS["shibor"],True,"20261216",None)

    def test_five_day_lookback(self):
        cal=pd.date_range("20261201","20261216",freq="B").strftime("%Y%m%d")
        s=SPECS["trade_cal"]
        x=pd.DataFrame(dict(exchange="SSE",cal_date=cal,is_open="1"))
        publish(self.root,s,normalize(s,x,{},"t0"))
        self.c.current=[{"api":"shibor","last_date":"20261214"}]
        p,_=self.c.plan(SPECS["shibor"],True,"20261216",None)
        self.assertEqual(p,[dict(start_date="20261207",end_date="20261216")])

    def test_sharding(self):
        s=SPECS["ths_index"]
        publish(self.root,s,normalize(s,pd.DataFrame(dict(ts_code=["X","Y"],list_date=["20200102","20210101"])),{},"t0"))
        ths,_=self.c.plan(SPECS["ths_member"],False,"20261216",None)
        opt,_=self.c.plan(SPECS["opt_basic"],False,"20261216",None)
        self.assertEqual(ths,[{"ts_code":"X"},{"ts_code":"Y"}])
        self.assertEqual(len(opt),16)
        self.assertEqual({p["call_put"] for p in opt},{"C","P"})

    def test_done_but_missing_raw(self):
        api="adj_factor"
        d="20260105"
        s=SPECS[api]
        call=lambda s,p:(pd.DataFrame(dict(ts_code=["X"],trade_date=[d],adj_factor=[1.])),False)
        run_api(self.root,s,[dict(trade_date=d)],call)
        f=self.root/"raw/tushare/adj_factor/adj_factor_2026.parquet"
        f.rename(f.with_suffix(".moved"))
        with self.assertRaisesRegex(Failure,"分区"):
            run_api(self.root,s,[dict(trade_date=d)],call)

    def test_timeout_with_no_active_unit(self):
        run=self.c.run(["stock_basic"],"20261216",minutes=0)
        self.assertEqual(run["state"],"paused")
        self.assertEqual(run["calls"],0)
        self.assertEqual(load(self.root/"_status/status.json")["backfill"]["state"],"paused")

    def test_check_uses_update_end(self):
        from eaqs_db.checks import check
        from eaqs_db.files import save
        from eaqs_db.overview import status
        s=SPECS["shibor"]
        publish(self.root,s,normalize(s,pd.DataFrame({"date":["20261216"]}),{},"t0"))
        save(self.root/"_log/progress.json",dict(end="20261219",state="done"))
        (self.root/"_log/runs.jsonl").write_text('{"command":"update","end":"20261216","ok":true}\n',encoding="utf8")
        self.assertEqual(check(self.root)["shibor"]["level"],"OK")
        entry=next(x for x in status(self.root)["tables"] if x["api"]=="shibor")
        self.assertEqual(entry["expected_last"],"20261216")

    def test_manifest_replay(self):
        s=SPECS["adj_factor"]
        df=pd.DataFrame([dict(ts_code="X",trade_date="20240102",adj_factor=1.)])
        publish(self.root,s,normalize(s,df,{},"t0"))
        self.assertEqual(manifest(self.root),manifest(self.root,False))
