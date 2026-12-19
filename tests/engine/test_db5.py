import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
import pandas as pd
pd.set_option("compute.use_numexpr",False)
from eaqs_db.catalog import SPECS
from eaqs_db.checks import inspect_table
from eaqs_db.files import Lock,load,sha
from eaqs_db.store import normalize,publish,reconcile
from eaqs_db.runner import run_api
from eaqs_db.__main__ import parse


class DailyUpdate(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)

    def put(self,api,*rows):
        spec=SPECS[api]
        data=normalize(spec,pd.DataFrame(rows),{},"t0")
        publish(self.root,spec,data)
        return spec,data

    def test_contracts(self):
        self.assertEqual(len(SPECS),190)
        self.assertTrue(all(s["filter_basis"] for s in SPECS.values()))
        self.assertEqual(SPECS["namechange"]["filter_date"],"ann_date")
        self.assertEqual({k for k,v in SPECS.items() if v["timestamps"]},
                         {"stk_weekly_monthly","fut_weekly_monthly","stk_week_month_adj"})
        self.assertEqual(sum(s["morning"] for s in SPECS.values()),5)

    def test_unconfirmed_keeps_rows(self):
        s,x=self.put("eco_cal",dict(date="20261020",event="A"))
        out,changes=reconcile(dict(s,filter_date=None),x,x.assign(event="B"),{"20261020"})
        self.assertEqual(sorted(out.event),["A","B"])
        self.assertFalse(any(c["kind"]=="removed" for c in changes))

    def test_new_date_is_not_revision(self):
        s,x=self.put("eco_cal",dict(date="20261020",event="A"))
        out,changes=reconcile(s,x,x.assign(date="20261021"),{"20261021"})
        self.assertEqual(len(out),2)
        self.assertEqual(changes,[])

    def test_timestamps_persist_without_cell_revision(self):
        for api in ("stk_weekly_monthly","fut_weekly_monthly","stk_week_month_adj"):
            s,x=self.put(api,dict(ts_code="A",freq="week",trade_date="20261211",end_date="20261216",close=3))
            n=publish(self.root,s,x.assign(end_date="20261217"),update=True)
            self.assertEqual((n["timestamp_rows"],n["revisions"]),(1,0))
            path=next((self.root/"raw/tushare"/api).glob("*.parquet"))
            self.assertEqual(pd.read_parquet(path).end_date.tolist(),["20261217"])
            self.assertEqual(publish(self.root,s,x.assign(close=4.),update=True)["revisions"],1)
        self.assertEqual(pd.read_parquet(self.root/"_log/revisions.parquet").field.tolist(),["close"]*3)

    def test_source_filter_crosses_years(self):
        a="namechange"
        s,x=self.put(a,dict(ts_code="1",name="old",ann_date="20261211",start_date="20270115"),
                     dict(ts_code="2",name="keep",ann_date="20261101",start_date="20261211"))
        call=lambda s,p:(pd.DataFrame([dict(ts_code="3",name="new",ann_date="20261211",start_date="20261211")]),False)
        st=run_api(self.root,s,[dict(start_date="20261211",end_date="20261211")],call,tag="updates/1",covered={"20261211"})
        self.assertEqual(st["stats"]["withdrawn"],1)
        changes=pd.read_parquet(self.root/"_log/revisions.parquet")
        old=json.loads(changes.old.iloc[0])
        self.assertEqual((set(old),old["name"],old["_fetched_utc"]),(set(x),"old","t0"))
        frames=[pd.read_parquet(f) for f in (self.root/"raw/tushare"/a).glob("*.parquet")]
        self.assertEqual(sorted(pd.concat(frames).name),["keep","new"])

    def test_empty_unit_and_other_day(self):
        a="daily"
        s,x=self.put(a,*[dict(ts_code=k,trade_date=v) for k,v in zip("XYZ",["20261210","20261211","20261211"])])
        call=lambda s,p:(pd.DataFrame() if p["trade_date"]=="20261210" else x.iloc[1:2][s["fields"]],False)
        st=run_api(self.root,s,[dict(trade_date=d) for d in ["20261210","20261211"]],call,tag="updates/1",covered=set(x.trade_date))
        self.assertEqual(st["stats"]["withdrawn"],1)
        self.assertEqual(pd.read_parquet(self.root/"raw/tushare/daily/daily_2026.parquet").ts_code.tolist(),["X","Y"])

    def test_data_trigger(self):
        a="stk_week_month_adj"
        s,x=self.put(a,*[dict(ts_code=c,freq="week",trade_date="20261211",open=3,high=4,low=2,close=3,close_qfq=2) for c in "XYZ"])
        calls=[]
        def call(spec,h):
            if "ts_code" in h:
                calls.append((h["ts_code"],h["freq"]))
                return pd.DataFrame(),False
            return x[s["fields"]].assign(close_qfq=[1,1,2],close=[3,4,3]),False
        run_api(self.root,s,[dict(trade_date="20261211",freq="week")],call,tag="updates/1",covered={"20261211"})
        self.assertEqual(sorted(calls),[("X","month"),("X","week")])

    def test_ranges(self):
        for a,vol,price,want in [("daily",0,0,"OK"),("weekly",0,0,"OK"),("index_daily",15,0,"WARN"),("fut_daily",0,-1,"FAIL")]:
            s,_=self.put(a,dict(ts_code="A",trade_date="20261211",open=price,vol=vol))
            ck=inspect_table(self.root,s,"20261211",[])
            self.assertIn(want,[r["level"] for r in ck["issues"] if r["rule"]=="取值范围"])

    def test_morning_uses_discovered_sessions(self):
        from eaqs_db.runner import Collector
        from eaqs_db.schedule import latest_session
        self.put("trade_cal",dict(exchange="SSE",cal_date="20261209",is_open=1))
        self.put("margin_detail",dict(ts_code="A",trade_date="20261209"))
        class Source:
            count=0
            budget=Mock()
            budget.concurrency.return_value=2
            local=Mock(calls=0)
            def __call__(self,s,p):
                if s["api"]=="trade_cal":
                    return pd.DataFrame(dict(cal_date=["20261209","20261210","20261211"],
                                exchange="SSE",is_open=1)),False
                return pd.DataFrame([dict(ts_code="A",trade_date=p["trade_date"])]),False
        source=Source()
        end=latest_session(self.root,source,True,dt.datetime(2026,12,12,9))
        rec=Collector(self.root,None,source).run(["margin_detail"],end,update=True,morning=True)
        self.assertEqual(rec["added"],2)
        self.assertEqual(pd.read_parquet(self.root/"raw/tushare/margin_detail/margin_detail_2026.parquet").trade_date.tolist(),
                         ["20261209","20261210","20261211"])

    def test_empty_scope_preserves_other_market(self):
        s,x=self.put("fund_share",dict(trade_date="20261210",ts_code="A.SH"),
                     dict(trade_date="20261210",ts_code="B.SZ"))
        from eaqs_db.coverage import Coverage
        x["_p_market"]=["SH","SZ"]
        new=x.iloc[0:1].assign(ts_code="C.SH")
        out,_=reconcile(s,x,new,Coverage(s,[dict(market="SH",trade_date="20261210")]))
        self.assertEqual(sorted(out.ts_code),["B.SZ","C.SH"])

    def test_recovery_after_revision_write(self):
        from eaqs_db import store
        a="adj_factor"
        s,x=self.put(a,dict(ts_code="A",trade_date="20261210",adj_factor=1))
        req=[dict(trade_date="20261210")]
        def call(s,p):
            return x[s["fields"]].assign(adj_factor=2.),False
        append=store.append_revisions
        def interrupted(*args):
            append(*args)
            raise OSError("after revision append")
        with patch.object(store,"append_revisions",interrupted),self.assertRaises(OSError):
            run_api(self.root,s,req,call,tag="updates/1")
        state=run_api(self.root,s,req,Mock(side_effect=AssertionError),tag="updates/1")
        self.assertEqual(state["stats"]["changed"],1)
        self.assertEqual(len(pd.read_parquet(self.root/"_log/revisions.parquet")),1)

    def test_partial_failure_cannot_remove(self):
        from eaqs_db.client import Failure
        a="daily"
        s,x=self.put(a,*[dict(ts_code=k,trade_date="20261210") for k in "AB"])
        original=self.root/"raw/tushare/daily/daily_2026.parquet"
        before=sha(original)
        def read(spec,p):
            if p["trade_date"]=="20261211":
                raise Failure("injected failure")
            return x.iloc[:1][s["fields"]],False
        st=run_api(self.root,s,[dict(trade_date=d) for d in ["20261210","20261211"]],read,tag="updates/1")
        self.assertEqual(st["state"],"failed")
        self.assertEqual(before,sha(original))
        self.assertFalse((self.root/"_log/revisions.parquet").exists())

    def test_weak_time_columns_unchanged(self):
        for a in ("report_rc","ths_hot","dc_hot"):
            self.assertEqual(SPECS[a]["timestamps"],[])

    def test_long_and_weekly_history(self):
        from eaqs_db.runner import Collector
        from eaqs_db.files import save
        run=Collector(self.root,None,Mock())
        run.calendar=["20261211","20261214","20261215","20261216"]
        for a in ("stk_holdertrade","hk_tradecal"):
            save(self.root/"_log/backfill"/(a+".json"),dict(state="done",as_of="20261211"))
            run.current=[dict(api=a,last_date="20261211")]
            plan,_=run.plan(SPECS[a],True,"20261216",None)
            first="20261016" if a=="stk_holdertrade" else SPECS[a]["start"]
            self.assertEqual(plan[0]["start_date"],first)
            self.assertEqual(plan[-1]["end_date"],"20261216")

    def test_fund_concentration_requires_a_last_page(self):
        from eaqs_db.client import fetch,Failure
        spec=SPECS["fund_portfolio"]
        query=dict(period="20251231",start_date="20260331",end_date="20260331",limit=6000)
        size=1002001
        def source(s,p):
            start=p.get("offset",0)
            stop=min(size,start+p["limit"])
            return pd.DataFrame({"n":range(start,stop)}),stop<size
        self.assertEqual(len(fetch(spec,query,source)),size)
        def broken(s,p):
            if p.get("limit")==2:
                return pd.DataFrame({"n":[-1]}),False
            return source(s,p)
        with self.assertRaisesRegex(Failure,"复核不符"):
            fetch(spec,query,broken)
        with self.assertRaises(Failure):
            fetch(dict(spec,single_day_max_offset=100000),query,source)

    def test_failed_attempt_report_survives_resume(self):
        from eaqs_db.update_report import finish_update
        from eaqs_db.overview import update_report
        report=dict(tag="updates/1",utc="t0",end="20261210",calls=0,secs=1,skipped={},fails=[],phases={},
                    detail="",state="failed")
        for state in ["failed","done"]:
            current=dict(report,state=state)
            finish_update(self.root/"_log",current,[],{},{},False)
            if state=="failed":
                initial=current
        self.assertNotEqual(initial["report"],current["report"])
        self.assertEqual(update_report(self.root,initial)["state"],"failed")
        self.assertEqual(update_report(self.root,current)["state"],"done")

    def test_split_window_keeps_original_collection_time(self):
        from eaqs_db.client import fetch
        def source(s,p):
            x=pd.DataFrame({"value":[p["start_date"]]})
            x.attrs["utc"]="received-"+p["start_date"]
            return x,p["start_date"]!=p["end_date"]
        frame=fetch(dict(SPECS["namechange"],offset=False),
                    dict(start_date="20261210",end_date="20261211"),source)
        self.assertEqual(frame.attrs["utc"],"received-20261210")

    def test_repeated_source_key_in_later_unit(self):
        from eaqs_db.files import save
        a="stk_managers"
        s,x=self.put(a,dict(ts_code="A",ann_date="20261207",name="X"))
        save(self.root/"_log/backfill"/(a+".json"),dict(state="done",multi=False,units={}))
        params=[dict(start_date="20261207",end_date="20261211")]
        current=pd.concat([x,x],ignore_index=True)[s["fields"]]
        for n in (1,2):
            st=run_api(self.root,s,params,lambda *_:(current,False),tag="updates/"+str(n))
            self.assertTrue(st["multi"])
            self.assertEqual(st["stats"]["rows"],2)
            result=inspect_table(self.root,s,"20261211",[])
            self.assertEqual(result["level"],"WARN")
            self.assertTrue(any(i["rule"]=="主键不重复" and i["n"]==1 for i in result["issues"]))
        # Outside the receipt's scope a fabricated duplicate still fails.
        self.assertEqual(inspect_table(self.root,dict(s,api=a),"20261211",[],logs=self.root/"no-log")["level"],"FAIL")

    def test_resume_ignores_and_removes_torn_publication(self):
        a="daily"
        spec,original=self.put(a,dict(ts_code="A",trade_date="20261210",close=1))
        plan=[dict(trade_date="20261210")]
        tag="updates/12345"
        folder=self.root/"_parts/tushare"/a/tag/"publish"
        folder.mkdir(parents=True)
        tmp=folder/".2026.parquet.d899e63a29b7460a978f1541cdee6c88.tmp"
        tmp.write_bytes(b"PAR1")
        unrelated=folder/".user.tmp"
        unrelated.write_bytes(b"keep")
        state=run_api(self.root,spec,plan,lambda *_:(original[spec["fields"]].assign(close=2.),False),tag=tag)
        self.assertEqual(state["state"],"done")
        self.assertFalse(tmp.exists())
        self.assertEqual(unrelated.read_bytes(),b"keep")
        self.assertEqual(pd.read_parquet(self.root/"raw/tushare/daily/daily_2026.parquet").close.tolist(),[2.])
        self.assertEqual(state["stats"]["changed"],1)

    def test_catch_up_first_run_after_full_baseline(self):
        from eaqs_db.files import save
        from eaqs_db.schedule import catch_up
        cal=Mock(update_calendar=["20261210","20261211","20261214","20261215","20261216"])
        path=self.root/"_log/progress.json"
        save(path,dict(state="done",end="20261211",apis=["daily","margin"]))
        self.assertEqual(catch_up(self.root,cal,"20261216",False,["daily","margin"]),cal.update_calendar[2:])
        self.assertEqual(catch_up(self.root,cal,"20261216",True,["margin"]),cal.update_calendar[2:])
        self.assertEqual(catch_up(self.root,cal,"20261216",False,["daily","new_table"]),["20261216"])
        save(path,dict(state="running",end="20261211",apis=["daily"]))
        self.assertEqual(catch_up(self.root,cal,"20261216",False,["daily"]),["20261216"])

    def test_catch_up_after_db3_skips_newer_partial_run(self):
        from eaqs_db.files import save
        from eaqs_db.schedule import catch_up
        cal=Mock(update_calendar=["20261211","20261214","20261215","20261216"])
        log=self.root/"_log"
        rec=dict(command="update",end="20261211",tag="updates/1",ok=True,skipped={"hm_list":"monthly"})
        part=dict(rec,end="20261215",tag="updates/2",skipped={})
        for row in (rec,part):
            save(log/row["tag"]/"daily.json",dict(state="done",as_of=row["end"]))
        (log/"runs.jsonl").write_text(json.dumps(rec)+"\n"+json.dumps(part)+"\n",encoding="utf8")
        self.assertEqual(catch_up(self.root,cal,"20261216",False,["daily","hm_list"]),cal.update_calendar[1:])
        self.assertEqual(catch_up(self.root,cal,"20261216",False,["daily"]),["20261216"])
        save(log/"updates/1/daily.json",dict(state="failed",as_of="20261211"))
        self.assertEqual(catch_up(self.root,cal,"20261216",False,["daily","hm_list"]),["20261216"])

    def test_wait_options(self):
        self.assertEqual(parse(["update"]).lock_timeout,1800)
        self.assertTrue(parse(["update","--morning"]).morning)
        with Lock(self.root):
            with self.assertRaises(RuntimeError):
                with Lock(self.root,timeout=.03):
                    self.fail("double lock")
