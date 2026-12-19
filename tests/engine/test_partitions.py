from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import pandas as pd
pd.set_option("compute.use_numexpr",False)
from eaqs_db.catalog import SPECS
from eaqs_db.store import publish,normalize
from eaqs_db.runner import run_api
from eaqs_db.checks import check


class PartitionTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)

    def test_moved_across_years(self):
        sp=SPECS["fund_basic"]
        old=pd.DataFrame({"ts_code":["ABC","DEF"],"market":["O","O"],"found_date":[None,None]})
        new=old.copy()
        new.loc[0,"found_date"]="20261215"
        publish(self.root,sp,normalize(sp,old,{},"t1"))
        state=run_api(self.root,sp,[{}],lambda *_:(new,False),tag="updates/test")
        files=sorted((self.root/"raw/tushare/fund_basic").glob("*.parquet"))
        rows=pd.concat([pd.read_parquet(f) for f in files])
        self.assertEqual(len(rows),2)
        self.assertEqual(rows.loc[rows.ts_code=="ABC","_fetched_utc"].iloc[0]!="t1",True)
        self.assertEqual(rows.loc[rows.ts_code=="DEF","_fetched_utc"].iloc[0],"t1")
        self.assertEqual(state["stats"]["revisions"],1)

    @patch.dict(SPECS["fund_basic"],mode="by_range")  # Synthetic non-key observation date.
    def test_cross_file_key_check(self):
        sp=SPECS["fund_basic"]
        data={"ts_code":["A"],"market":["O"]}
        for stamp in ("20190201","20211101"):
            v=pd.DataFrame(dict(data,found_date=[stamp]))
            publish(self.root,sp,normalize(sp,v,{},"t"))
        self.assertEqual(check(self.root,"20261216")["fund_basic"]["level"],"FAIL")

    def test_missing_week_date(self):
        sp=SPECS["fut_weekly_detail"]
        plan=[dict(start_week=k,end_week=k) for k in ("201053","201253")]
        def call(s,p):
            return pd.DataFrame([dict(exchange="DCE",prd="A",week=p["start_week"],week_date=None)]),False
        state=run_api(self.root,sp,plan,call)
        out=pd.read_parquet(self.root/"raw/tushare/fut_weekly_detail/fut_weekly_detail_0000.parquet")
        self.assertTrue(state["multi"])
        self.assertEqual(set(out.week),{"201053","201253"})
        self.assertTrue(out.week_date.isna().all())

    def test_new_multiset_in_unit(self):
        spec=SPECS["fund_company"]
        data=pd.DataFrame({"name":["A","A"],"setup_date":["20211101","20211201"]})
        result=run_api(self.root,spec,[{}],lambda *_:(data,False))
        self.assertEqual(result["stats"]["rows"],2)
        self.assertTrue(result["multi"])
