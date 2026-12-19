import datetime as dt
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch

import pandas as pd
pd.set_option("compute.use_numexpr",False)
from eaqs_db.catalog import SPECS,units
from eaqs_db.client import Budget,Failure,fetch
from eaqs_db.__main__ import main,parse
from eaqs_db.files import save,load,sha
from eaqs_db.runner import Collector,run_api
from eaqs_db.store import normalize,publish


class DB1c(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name).resolve()
        env=patch.dict(os.environ,EAQS_DB_DIR=str(self.root))
        env.start()
        self.addCleanup(env.stop)
        self.client=Mock()
        self.client.budget.concurrency.return_value=4
        self.client.count=0
        self.c=Collector(self.root,None,self.client)
        self.c.current=[]

    def put(self,a,frame):
        s=SPECS[a]
        publish(self.root,s,normalize(s,frame,{},"old"))
        self.c.current.append({"api":a,"last_date":max(frame[s["date"]]) if s["date"] else None})

    def test_heavy_windows(self):
        for api in ("index_weight","cyq_chips","etf_sh_cons","etf_sz_cons","dc_member"):
            s=SPECS[api]
            for compact in [True,False]:
                plan=units(s,"20261211","20261207",days=["20261207"],codes=["B","A","A"],compact=compact)
                self.assertEqual(plan,[{"index_code" if api=="index_weight" else "ts_code":c,
                    "start_date":"20261207","end_date":"20261211"} for c in ("A","B")])
            wide=units(s,"20261211","20241201",codes=["A"])
            self.assertEqual((wide[0]["start_date"],wide[-1]["end_date"]),("20241201","20261211"))
            for a,b in zip(wide,wide[1:]):
                self.assertEqual(dt.date.fromisoformat(a["end_date"])+dt.timedelta(days=1),
                                 dt.date.fromisoformat(b["start_date"]))

    def test_directory_is_window_union(self):
        self.put("dc_index",pd.DataFrame({"ts_code":["A","B","C"],"trade_date":["20261206","20261207","20261208"]}))
        plan,_=self.c.plan(SPECS["dc_member"],False,"20261208","20261207")
        self.assertEqual([r["ts_code"] for r in plan],["B","C"])

    def test_gfe_pagination(self):
        s=SPECS["fut_trade_param_gfe"]
        plan=units(s,"20261207","20261207",["20261207"])
        self.assertIn("limit",plan[0])
        size=plan[0]["limit"]
        self.assertTrue(s["offset"])
        rows=list(range(size*2+3))
        def page(spec,p):
            n=p.get("offset",0)
            part=rows[n:n+p["limit"]]
            return pd.DataFrame(dict(ts_code=part)),n+len(part)<len(rows)
        self.assertEqual(fetch(s,plan[0],page).ts_code.tolist(),rows)

    def test_portfolio_ann_windows(self):
        plan=units(SPECS["fund_portfolio"],"20261216","20260930")
        self.assertTrue(len(plan)>1)
        self.assertEqual(set(p["period"] for p in plan),{"20260930"})
        actual=[t for p in plan for t in pd.date_range(p["start_date"],p["end_date"])]
        self.assertEqual(actual,list(pd.date_range("20260930","20261216")))

    def test_frequency_and_forcing(self):
        from eaqs_db.schedule import reason
        for api in ["stock_basic","ths_member","income_vip","stk_rewards","fina_audit"]:
            save(self.root/"_log/backfill"/(api+".json"),dict(api=api,state="done",
                 finished_utc="2026-12-15T04:00:00+00:00",as_of="20261215"))
            self.assertIn("未到重取日",reason(self.root,SPECS[api],"20261216"))
            self.assertIsNone(reason(self.root,SPECS[api],"20270104"))
        self.assertIsNone(reason(self.root,SPECS["stock_basic"],"20261221"))
        self.assertIsNotNone(reason(self.root,SPECS["ths_member"],"20261221"))
        self.assertIsNone(reason(self.root,dict(SPECS["stock_basic"],freq="日"),"20261215"))
        self.assertIsNone(reason(self.root,SPECS["income_vip"],"20270211"))
        self.assertEqual(parse(["update","--force-snapshots","hm_list,stock_basic"]).force,{"hm_list","stock_basic"})
        self.assertEqual(len(parse(["update","--force-snapshots"]).force),24)
        with self.assertRaises(SystemExit):
            parse(["update","--force-snapshots","daily"])

    def test_six_reporting_periods(self):
        for a in ("income_vip","fina_mainbz_vip","disclosure_date"):
            self.c.current=[dict(api=a,last_date="20260930")]
            plan,_=self.c.plan(SPECS[a],True,"20261216",None)
            self.assertEqual({row.get("period",row.get("end_date")) for row in plan},
                  {"20250630","20250930","20251231","20260331","20260630","20260930"})

    def test_skip_is_not_new_fetch(self):
        a="hm_list"
        self.put(a,pd.DataFrame({"name":["A"]}))
        save(self.root/"_log/backfill/hm_list.json",dict(state="done",as_of="20261214",units={}))
        summary=self.c.run([a],"20261216",update=True)
        self.assertIn("未到重取日，上次 20261214",summary["skipped"][a])
        self.assertEqual(summary["state"],"done")
        self.assertFalse(list((self.root/"_log/updates").glob("*/hm_list.json")))
        self.client.assert_not_called()
        self.assertTrue((self.root/"_dashboard/index.html").is_file())

    def test_adjustment_changes_exclude_unchanged(self):
        from eaqs_db.schedule import factor_changes
        self.put("adj_factor",pd.DataFrame({"ts_code":["A","B","C"]*3,
            "trade_date":["20261209"]*3+["20261210"]*3+["20261211"]*3,
            "adj_factor":[1.,2.,2.,1.1,2.,None,1.1,2.,3.]}))
        self.assertEqual(factor_changes(self.root,"20261209","20261211"),{"A":["20261210"]})
        self.assertEqual(factor_changes(self.root,"20261210","20261211"),{})

    def test_dashboard_offline(self):
        self.assertEqual(main(["status"]),0)
        target=self.root/"_dashboard/index.html"
        self.assertTrue(target.is_file())
        before=sha(target)
        with patch("eaqs_db.__main__.read_token",side_effect=AssertionError):
            self.assertEqual(main(["dashboard"]),0)
        self.assertEqual(sha(target),before)

    def test_dashboard_failure_only_warns(self):
        with patch("eaqs_db.db_dashboard.generate_dashboard",side_effect=OSError("simulated")):
            self.assertEqual(main(["status"]),0)
        self.assertEqual(len((self.root/"_log/dashboard-warnings.jsonl").read_text().splitlines()),1)

    def test_update_budget_stepdown(self):
        b=Budget(self.root/"limits.sqlite")
        self.addCleanup(b.close)
        b.start_update()
        self.assertGreaterEqual(b.concurrency(),4)
        old=b.concurrency()
        n,_,_=b.reserve(SPECS["daily"])
        b.finish(n,"daily","minute","分钟限流")
        self.assertLess(b.concurrency(),old)

    def test_quarterly_six_period_groups(self):
        for api in ("top10_holders","top10_floatholders","fund_portfolio"):
            self.c.current=[dict(api=api,last_date="20260930")]
            plan,_=self.c.plan(SPECS[api],True,"20261216",None)
            self.assertEqual(len({r["period"] for r in plan}),6)

    def test_ann_dense_day_can_page_but_other_windows_split(self):
        s=SPECS["fund_portfolio"]
        asked=[]
        def get(spec,p):
            asked.append(p.get("offset",0))
            n=asked[-1]
            return pd.DataFrame({"value":range(n,min(n+6000,111004))}),n+6000<111004
        result=fetch(s,{"period":"20260930","start_date":"20261027","end_date":"20261027"},get)
        self.assertEqual(asked[-1],108000)
        self.assertEqual(result.value.tolist(),list(range(111004)))

    def test_old_failed_plan_can_be_repartitioned(self):
        a="fut_trade_param_gfe"
        path=self.root/"_log/backfill"/(a+".json")
        save(path,dict(api=a,state="failed",started_utc="2026-12-17",secs=1,
                       units={"old":dict(params={"trade_date":"20261207"},state="failed")}))
        plan=units(SPECS[a],"20261207","20261207",["20261207"])
        state=run_api(self.root,SPECS[a],plan,lambda *_:(pd.DataFrame(),False))
        self.assertEqual(state["state"],"done")
        self.assertEqual(len(list((self.root/"_log/superseded").glob("*.json"))),1)

    def test_large_checkpoint_ledger_resume(self):
        spec=SPECS["index_weight"]
        plan=[{"index_code":str(n)} for n in range(300)]
        seen=[]
        def call(s,p):
            if len(seen)==3:
                raise KeyboardInterrupt
            seen.append(p)
            return pd.DataFrame(),False
        with self.assertRaises(KeyboardInterrupt):
            run_api(self.root,spec,plan,call)
        def resume(s,p):
            seen.append(p)
            return pd.DataFrame(),False
        self.assertEqual(run_api(self.root,spec,plan,resume)["state"],"done")
        self.assertEqual(seen,plan)

    def test_unchanged_checks_keep_parquet(self):
        spec=SPECS["adj_factor"]
        d=pd.DataFrame(dict(trade_date=["20261209"],ts_code=["X"],adj_factor=[1.0]))
        self.put("adj_factor",d)
        target=self.root/"raw/tushare/adj_factor/adj_factor_2026.parquet"
        stamp=target.stat().st_mtime_ns
        stats=publish(self.root,spec,normalize(spec,d,{},"new"),update=True)
        self.assertEqual(stats["revisions"],0)
        self.assertEqual(target.stat().st_mtime_ns,stamp)
        d.loc[0,"adj_factor"]=1.1
        stats=publish(self.root,spec,normalize(spec,d,{},"new2"),update=True)
        self.assertEqual(stats["revisions"],1)
        self.assertEqual(pd.read_parquet(target).adj_factor.iloc[0],1.1)

    def test_ordered_factor_dependency(self):
        from eaqs_db.schedule import previous
        self.put("trade_cal",pd.DataFrame(dict(exchange=["SSE"]*3,is_open=["1"]*3,
                 cal_date=["20261209","20261210","20261211"])))
        self.put("adj_factor",pd.DataFrame(dict(ts_code=["A","B"]*3,
                 trade_date=["20261209"]*2+["20261210"]*2+["20261211"]*2,adj_factor=[1.,1.,2.,1.,2.,1.])))
        a="stk_week_month_adj"
        self.put(a,pd.DataFrame(dict(ts_code=["A","B"],freq=["week","week"],
                     trade_date=["20261204"]*2,close_qfq=[20.,11.])))
        save(self.root/"_log/backfill"/(a+".json"),dict(state="done",as_of="20261209",units={}))
        asked=[]
        class Source:
            count=0
            budget=Mock()
            budget.concurrency.return_value=4
            local=Mock(calls=0)
            def __call__(self,s,p):
                asked.append(p)
                if p.get("ts_code")=="A" and p["freq"]=="week":
                    return pd.DataFrame([dict(ts_code="A",trade_date="20261204",freq="week",close_qfq=10.)]),False
                return pd.DataFrame(),False
        result=Collector(self.root,None,Source()).run([a],"20261211",update=True)
        self.assertTrue(result["ok"])
        self.assertEqual([p["ts_code"] for p in asked if "ts_code" in p],["A","A"])
        self.assertEqual(previous(self.root,a),"20261211")
        rev=pd.read_parquet(self.root/"_log/revisions.parquet")
        self.assertEqual(rev.field.tolist(),["close_qfq"])
        self.assertEqual((rev.old.iloc[0],rev.new.iloc[0]),("20.0","10.0"))

    def test_listing_interval_proves_only_definite_non_overlap(self):
        self.put("stock_basic",pd.DataFrame({"ts_code":["EARLY","LATE","LIVE","MISS","END"],
            "list_date":["20000201","20261215","20010101","20060101","20100101"],
            "delist_date":["20101230",None,None,None,"20261207"]}))
        plan,_=self.c.plan(SPECS["cyq_chips"],False,"20261211","20261207")
        self.assertEqual([p["ts_code"] for p in plan],["END","LIVE","MISS"])

    def test_excluded_codes_preserve_old_receipts(self):
        from eaqs_db.stage import unit_id
        api="cyq_chips"
        self.put("stock_basic",pd.DataFrame({"ts_code":["OUT","IN"],"list_date":["20000101","20000101"],
                                             "delist_date":["20100202",None]}))
        old=dict(ts_code="OUT",start_date="20261207",end_date="20261211")
        active=dict(old,ts_code="IN")
        cp=dict(api=api,state="failed",secs=0,units={unit_id(old):dict(params=old,state="failed",
             detail="指定数据不存在，请确认参数！",kind="error",rows=0),unit_id(active):dict(params=active,state="empty",rows=0)})
        save(self.root/"_log/backfill/cyq_chips.json",cp)
        st=run_api(self.root,SPECS[api],[active],lambda *_:self.fail("already queried"))
        self.assertEqual(st["state"],"done")
        self.assertEqual(st["outside_listing"][unit_id(old)]["params"],old)

    def test_pre_db1b_rank_key_is_migrated_without_false_revision(self):
        api="opt_vol_org"
        spec=SPECS[api]
        data=pd.DataFrame({"ts_code":["A"],"trade_date":["20261209"],"rank_no":[3],
                           "exchange":["SSE"],"call_put":["P"],"org_name":["X"]})
        prior=normalize(spec,data,{},"original")
        prior["rank_no"]=prior.rank_no.astype("string")
        publish(self.root,spec,prior)
        stat=publish(self.root,spec,normalize(spec,data,{},"today"),update=True)
        row=pd.read_parquet(self.root/"raw/tushare/opt_vol_org/opt_vol_org_2026.parquet")
        self.assertEqual(str(row.rank_no.dtype),"Int64")
        self.assertEqual(row.rank_no.tolist(),[3])
        self.assertEqual(row._fetched_utc.tolist(),["original"])
        self.assertEqual(stat["revisions"],0)

    def test_invalid_legacy_rank_does_not_overwrite(self):
        api="opt_vol_org"
        spec=SPECS[api]
        data=pd.DataFrame({"trade_date":["20261209"],"rank_no":[1]})
        prior=normalize(spec,data,{},"original")
        prior["rank_no"]=pd.Series(["bad"],dtype="string")
        publish(self.root,spec,prior)
        path=self.root/"raw/tushare/opt_vol_org/opt_vol_org_2026.parquet"
        before=sha(path)
        with self.assertRaises(Failure):
            publish(self.root,spec,normalize(spec,data,{},"today"),update=True)
        self.assertEqual(sha(path),before)

    def test_rerun_on_same_day_handles_late_factor(self):
        self.put("trade_cal",pd.DataFrame(dict(exchange=["SSE","SSE"],is_open=["1","1"],
                 cal_date=["20261215","20261216"])))
        self.put("adj_factor",pd.DataFrame(dict(ts_code=["X","X"],
                 trade_date=["20261215","20261216"],adj_factor=[2.,3.])))
        self.put("stk_week_month_adj",pd.DataFrame(dict(ts_code=["X"],freq=["week"],trade_date=["20261211"])))
        save(self.root/"_log/backfill/stk_week_month_adj.json",dict(state="done",as_of="20261216"))
        plan,_=self.c.plan(SPECS["stk_week_month_adj"],True,"20261216",None)
        self.assertEqual([z["freq"] for z in plan if z.get("ts_code")=="X"],["week","month"])

    def test_missing_coverage_is_not_a_scheduled_skip(self):
        save(self.root/"_log/backfill/hm_list.json",dict(state="done",as_of="20261214",stats={"rows":5}))
        result=self.c.run(["hm_list"],"20261216",update=True)
        self.assertEqual(result["fails"],["hm_list"])
        self.assertNotIn("hm_list",result["skipped"])

    def test_disabled_announcement_filter_fails_closed(self):
        from eaqs_db.runner import validate_page
        with self.assertRaises(Failure):
            validate_page("fund_portfolio",dict(start_date="20261001",end_date="20261005",period="20260930"),
                    pd.DataFrame({"ann_date":["20261027"],"end_date":["20260930"]}))
        with self.assertRaises(Failure):
            validate_page("etf_sz_cons",dict(ts_code="A",start_date="20261207",end_date="20261211"),
                    pd.DataFrame({"trade_date":["20261210"],"ts_code":["B"]}))

    def test_cli_force_enters_actual_request_path(self):
        a="hm_list"
        self.put(a,pd.DataFrame({"name":["A"]}))
        save(self.root/"_log/backfill/hm_list.json",dict(state="done",as_of="20261214",units={}))
        class Stub:
            def __init__(self,auth,logs,budget,label):
                self.count=0
                self.budget=budget
                self.local=Mock(calls=0)
            def __call__(self,s,params):
                self.count+=1
                self.local.calls+=1
                return pd.DataFrame({"name":["B"]}),False
        with patch("eaqs_db.__main__.TS",Stub),patch("eaqs_db.__main__.read_token",return_value=None):
            self.assertEqual(main(["update","--end","20261216","--apis",a,"--force-snapshots",a]),0)
        self.assertEqual(pd.read_parquet(self.root/"raw/tushare/hm_list/hm_list.parquet").name.tolist(),["B"])
        rec=json.loads((self.root/"_log/runs.jsonl").read_text(encoding="utf8").splitlines()[-1])
        self.assertEqual((rec["calls"],rec["skipped"]),(1,{}))
