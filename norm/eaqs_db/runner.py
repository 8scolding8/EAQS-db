# Source: a-share-market-state 252990b8450fa9a14018f9edc149ed06a80e61a7 mstate/collect/runner.py
"""Collect complete units, then reconcile and publish partitions."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
import threading
import time
from concurrent.futures import ThreadPoolExecutor,wait,FIRST_COMPLETED

import pandas as pd
pd.set_option("compute.use_numexpr",False)

from . import paths
from .catalog import SPECS,units,fmt,stock_intervals,outside_listing
from .client import Failure,utc
from .files import Lock,load,save,sha,disk
from .stage import stage,unit_id
from .store import commit,normalize,publish,partition,file_for,sort_keys,partition_date,require_layout,verified_repeat
from .overview import open_days,manifest,status
from .schedule import reports,report_start,reason,previous,factor_changes
from .dashboard import render
from .coverage import price_changes
from .update_report import begin_update,end_update,finish_update


def import_existing(root,s,source):
    """Copy only approved seeds, with a pre-tail, typed, per-column equality proof."""
    if not s["copy"]:
        raise ValueError("禁止导入该接口")
    api=s["api"]
    marker=root/"_log"/"imports"/(api+".json")
    if marker.exists():
        return load(marker)
    source=Path(source)/api
    parts=sorted(source.glob("*.parquet"))
    if not parts or source.resolve()!=source.absolute():
        raise Failure("缺少可核实的只读原表 "+api)
    frames=[]
    hashes={}
    for f in parts:
        if f.resolve()!=f.absolute():
            raise Failure("原表重定向")
        before=sha(f)
        raw=pd.read_parquet(f)
        if not set(s["fields"]+["_src","_fetched_utc"])<=set(raw) or not raw._src.eq("tushare/"+api).all():
            raise Failure("存量字段或来源不符")
        df=normalize(s,raw,{},None)
        if sha(f)!=before:
            raise Failure("原表已变化")
        for k in raw:
            x=raw[k].reset_index(drop=True)
            y=df[k]
            ok=x.isna()&y.isna()
            if s["types"].get(k) in ("int","float"):
                ok|=pd.to_numeric(x,errors="raise").eq(y).fillna(False)
            else:
                ok|=x.astype("string").eq(y).fillna(False)
            if not ok.all():
                raise Failure("存量值差异 "+api+"."+k)
        hashes[f.name]=before
        frames.append(df)
    data=pd.concat(frames,ignore_index=True)
    if data.duplicated(s["key"]).any():
        raise Failure("存量主键重复，未导入")
    order=sort_keys(s)
    published=publish(root,s,data)
    verified=0
    for label,df in partition(s,data).items():
        got=pd.read_parquet(file_for(root,s,label))
        expected=df.sort_values(order,kind="stable").reset_index(drop=True)
        pd.testing.assert_frame_equal(got,expected,check_exact=True)
        verified+=len(got)
    if len(data)!=verified:
        raise Failure("存量行数不符")
    record=dict(files=hashes,rows=verified,partitions=published["files"],differences=0,
                last=str(data[s["date"]].dropna().max()) if partition_date(s) else None,utc=utc())
    save(marker,record)
    return record


def verify_done(root,api,prior):
    folder=root/"raw/tushare"/api
    if prior.get("stats",{}).get("rows") and not any(folder.glob("*.parquet")):
        raise Failure("完成检查点缺少原始分区")
    for name in prior.get("published",[]):
        if not (folder/name).is_file():
            raise Failure("检查点分区丢失 "+name)


def run_api(root,s,plan,call,*,retry=False,deadline=None,stop=None,tag="backfill",covered=None):
    api=s["api"]
    require_layout(root,s)
    f=root/"_log"/tag/(api+".json")
    prior=load(f,{})
    if tag!="backfill" and not s["multi"]:
        earlier=(load(path) for path in sorted((root/"_log/updates").glob("*/"+api+".json"),reverse=True) if path!=f)
        if load(root/"_log/backfill"/(api+".json"),{}).get("multi") or verified_repeat(earlier):
            s=dict(s,multi=True)
    if prior.get("state")=="done":
        verify_done(root,api,prior)
        if all(unit_id(p) in prior["units"] for p in plan):
            return prior
        if tag=="backfill" and prior.get("units"):
            raise Failure("已完成的基线范围不同，请用 update 补尾")
    if retry and not prior:
        raise Failure("没有可重试的失败记录")
    if api in ("opt_basic","ths_member","fut_trade_param_gfe","fund_portfolio") and prior.get("state")=="failed":
        failures=list(prior.get("units",{}).values())
        old_shape={"opt_basic":set(),"ths_member":set(),"fut_trade_param_gfe":{"trade_date"},
                   "fund_portfolio":{"period"}}[api]
        obsolete=all(set(x["params"])==old_shape and x["state"] in ("failed","empty","ready") for x in failures)
        if obsolete and any(x["state"]=="failed" for x in failures):
            # Never combine partial pages from obsolete queries with the new
            # segmentation. Preserve the old checkpoint and its immutable shards.
            previous=root/"_log"/"superseded"/(api+"_"+sha(f)+".json")
            if not previous.exists():
                save(previous,prior)
            save(f,dict(api=api,units={},state="pending",started_utc=prior["started_utc"],
                        secs=prior["secs"],repartitioned=True))
            retry=False
    adjust=tag!="backfill" and api=="stk_week_month_adj"
    if adjust:
        # A resumed second stage must contain all previously scheduled codes.
        for p in prior.get("data_plan",[]):
            if p not in plan:
                plan.append(p)
    state=stage(root,s,plan,call,retry=retry,deadline=deadline,stop=stop,tag=tag)
    if adjust and state["state"]=="staged" and "data_plan" not in state:
        changed=price_changes(root,s,tag,state)
        through=max((p.get("end_date") or p.get("trade_date","") for p in plan),default="")
        extra=[dict(ts_code=code,freq=freq,start_date=s["start"],end_date=through)
               for code in changed if not any(p.get("ts_code")==code for p in plan)
               for freq in ("week","month")]
        state.update(price_changes=changed,data_plan=extra)
        save(f,state)
        if extra:
            state=stage(root,s,plan+extra,call,deadline=deadline,stop=stop,tag=tag)
    if state["state"]=="staged":
        state=commit(root,s,state,tag,covered)
    return state


def days_for(root,source):
    days=open_days(root)
    if not days and source:
        f=Path(source)/"trade_cal/trade_cal_SSE.parquet"
        data=pd.read_parquet(f,columns=["cal_date","is_open"])
        days=sorted(data.loc[data.is_open.astype(int)==1,"cal_date"].astype(str).unique().tolist())
    return days


def directory(root,api,start=None,end=None):
    series=[]
    for f in sorted((root/"raw/tushare"/api).glob("*.parquet")):
        if start and end and SPECS[api]["mode"]!="snapshot":
            if not start[:4]<=f.stem.split("_")[-1][:4]<=end[:4]:
                continue
            frame=pd.read_parquet(f,columns=["ts_code","trade_date"])
            frame=frame.loc[frame.trade_date.between(start,end)]
        else:
            frame=pd.read_parquet(f,columns=["ts_code"])
        series.extend(frame.ts_code.dropna().tolist())
    return sorted(set(series))


def validate_page(api,params,frame):
    if frame.empty:
        return
    for key in ("ts_code","index_code","exchange","call_put","freq","trade_date"):
        if key in params and key in frame and not frame[key].eq(params[key]).fillna(False).all():
            raise Failure("分段条件未生效 "+key)
    if api=="fund_portfolio" and not frame.end_date.eq(params["period"]).fillna(False).all():
        raise Failure("报告期不符")
    if "start_date" in params:
        key="ann_date" if api=="fund_portfolio" else "trade_date"
        if not frame[key].between(params["start_date"],params["end_date"]).fillna(False).all():
            raise Failure("返回日期越界 "+key)


class Collector:
    def __init__(self,root,source,client):
        self.root=Path(root)
        self.source=source
        self.ts=client
        self.log=self.root/"_log"
        self.stop=threading.Event()
        self.guard=threading.Lock()
        self.changed={}
        self.calendar=None
        self.tiers={}
        self.weekly_days=60
        self.clock=time.monotonic()
        self.state=load(self.log/"state.json",{})

    def plan(self,s,update,end,start):
        api=s["api"]
        if update and not start and not any(x["api"]==api for x in self.current):
            raise Failure("缺少全量基线，请先 backfill")
        if api=="ths_member":
            ids=directory(self.root,"ths_index")
            if not ids:
                raise Failure("请先完成 ths_index 代码目录")
            return [dict(ts_code=k) for k in ids],None
        if api=="opt_basic":
            exchanges=("SSE","SZSE","CFFEX","DCE","CZCE","SHFE","INE","GFEX")
            return [dict(exchange=k,call_put=v) for k in exchanges for v in ("C","P")],None
        cal=self.calendar if self.calendar is not None else days_for(self.root,self.source)
        covered=None
        if update:
            col=s["date"]
            self.tiers[api]="每日回看" if not start else "手工区间"
            if s["mode"]=="snapshot":
                self.tiers[api]="快照"
            if reports(s):
                self.tiers[api]="财报六期"
                start=report_start(end)
            if col and s["mode"]!="snapshot" and not start:
                seen=[r["last_date"] for r in self.current if r["api"]==api and r["last_date"]]
                last=previous(self.root,api) or max(seen,default=self.state.get(api))
                if last and last>end:
                    last=end
                if last:
                    if "Q" in last:
                        last=fmt(pd.Period(last,freq="Q").end_time)
                    if len(last)==6:
                        last+="01"
                    due=[v for v in cal if v<=last]
                    start=due[max(0,len(due)-6)] if due else fmt(dt.date.fromisoformat(last)-dt.timedelta(days=8))
            if s.get("weekly") in ("window","full") and self.tiers[api]=="每日回看":
                prior=previous(self.root,api)
                if not prior or dt.date.fromisoformat(prior).isocalendar()[:2]!=dt.date.fromisoformat(end).isocalendar()[:2]:
                    if s["weekly"]=="full":
                        self.tiers[api]="每周全表"
                        start=s["start"]
                    else:
                        self.tiers[api]=f"每周{self.weekly_days}自然日"
                        # A later catch-up also covers the missed weekly run.
                        first=next((day for day in cal if prior and prior<day<=end and
                                    dt.date.fromisoformat(day).isocalendar()[:2]!=dt.date.fromisoformat(prior).isocalendar()[:2]),end)
                        lo=fmt(dt.date.fromisoformat(first)-dt.timedelta(days=self.weekly_days-1))
                        start=min(lo,start or lo)
            if start and col:
                covered=set(fmt(v) for v in pd.date_range(start,end))
        elif s["copy"] and self.source and not start:
            record=import_existing(self.root,s,self.source)
            last=record["last"]
            if s["mode"]!="snapshot":
                start=fmt(pd.Period(last,freq="Q").end_time) if "Q" in last else fmt(dt.date.fromisoformat(last)+dt.timedelta(days=1))
        codes=None
        if s["mode"]=="by_code" and "verified_codes" not in s["axis"]:
            lookup=s.get("directory","stock_basic")
            codes=directory(self.root,lookup,start or s["start"],end)
            if not codes:
                raise Failure("所选区间缺少目录 "+lookup)
        if s["mode"]=="by_day" and not cal and not (api=="opt_mkt_d" and not update):
            raise Failure("须先下载 trade_cal，或指定已核实的原库")
        plan=units(s,end,start,days=cal,codes=codes,compact=not update)
        if api=="cyq_chips":
            intervals=stock_intervals(self.root)
            plan=[p for p in plan if not outside_listing(p,intervals)]
        if update and api=="stk_week_month_adj":
            boundary=previous(self.root,api)
            if boundary is None or boundary>end:
                boundary=max((r["last_date"] for r in self.current if r["api"]==api
                              and r["last_date"] and r["last_date"]<=end),default=start)
            if not boundary:
                raise Failure("缺少复权比较起点")
            # A second update on the same day must still detect a late factor.
            sessions=[d for d in cal if d<=boundary and d<end]
            after=sessions[-1] if sessions else boundary
            self.changed={}
            if any(after<d<=end for d in cal):
                self.changed=factor_changes(self.root,after,end,[d for d in cal if after<=d<=end])
            for code in sorted(self.changed):
                for freq in ("week","month"):
                    plan.append(dict(ts_code=code,freq=freq,start_date=s["start"],end_date=end))
        return plan,covered

    def one(self,api,update,end,start,retry,deadline,tag):
        s=SPECS[api]
        begin=time.monotonic()
        checkpoint=self.log/tag/(api+".json")
        before=load(checkpoint,{})
        call=None
        try:
            if before.get("state")=="done":
                verify_done(self.root,api,before)
                return dict(before,reused=True,run_calls=0,run_secs=0.)
            recipe=checkpoint.with_suffix(".plan.json")
            if update and recipe.exists():
                saved=load(recipe)
                plan,covered=saved["plan"],None
                self.tiers[api]=saved["tier"]
                if api=="stk_week_month_adj":
                    self.changed=saved["factors"]
            else:
                plan,covered=self.plan(s,update,end,start)
                if update:
                    save(recipe,dict(plan=plan,tier=self.tiers.get(api,"全表"),
                                     factors=self.changed if api=="stk_week_month_adj" else {}))
            def invoke(spec,params):
                frame,more=self.ts(spec,params)
                if api in ("opt_basic","ths_member","fund_portfolio","fut_trade_param_gfe","stk_week_month_adj") or s.get("directory"):
                    validate_page(api,params,frame)
                return frame,more
            def call(spec,params):
                count=getattr(self.ts.local,"calls",0)
                try:
                    return invoke(spec,params)
                finally:
                    call.count+=getattr(self.ts.local,"calls",0)-count
            call.count=0
            state=run_api(self.root,s,plan,call,retry=retry,deadline=deadline,stop=self.stop,tag=tag,covered=covered)
        except Exception as ex:
            import traceback
            state=load(checkpoint,dict(api=api,total=0,units={}))
            safe=str(ex) if isinstance(ex,Failure) else type(ex).__name__
            state.update(state="failed",detail=safe,trace=[f"{Path(t.filename).name} {t.lineno}" for t in traceback.extract_tb(ex.__traceback__)[-5:]])
        if state.get("state")=="done":
            state["as_of"]=end
            if api=="stk_week_month_adj" and update:
                state["factor_changes"]=self.changed
        if update:
            state["tier"]=self.tiers.get(api,"全表")
            state["run_calls"]=call.count if call is not None else 0
            state["run_secs"]=round(time.monotonic()-begin,4)
        state["duration"]=round(before.get("duration",before.get("secs",0))+time.monotonic()-begin,4)
        save(checkpoint,state)
        with self.guard:
            if state["state"]=="done" and s["freq"]=="不定期":
                self.state[api]=end
                save(self.log/"state.json",self.state)
            if disk(self.root)<paths.stop_bytes():
                self.stop.set()
            print(api,state["state"],len(state["units"]),state.get("source_rows",0),state["detail"][:150],flush=True)
        return state

    def run(self,apis,end,*,update=False,retry=False,start=None,minutes=None,force=(),morning=False,weekly_days=60,calendar_calls=0):
        self.weekly_days=weekly_days
        from .checks import check
        if update:
            self.ts.budget.start_update()
        self.changed={}
        self.calendar=None
        for api in apis:
            require_layout(self.root,SPECS[api])
        self.log.mkdir(parents=True,exist_ok=True)
        (self.root/"catalog").mkdir(exist_ok=True)
        self.current=manifest(self.root,False) if update else []
        command="update" if update else "backfill"
        tag=command
        if update:
            tag=begin_update(self.log,apis,end,start,force,morning,weekly_days)
        started=utc()
        deadline=self.clock+minutes*60 if minutes is not None else None
        progress=dict(apis=apis,end=end,state="running",started_utc=started)
        if not update:
            save(self.log/"progress.json",progress)
        failures=[]
        rows={}
        skipped={}
        phases={}
        base_calls=self.ts.count-calendar_calls
        if calendar_calls:
            phases["resolve_calendar"]=dict(calls=calendar_calls)
        def pulse():
            while not finished.wait(280):
                try:
                    status(self.root,end=end)
                except OSError as exc:
                    print("status",type(exc).__name__,flush=True)
        finished=threading.Event()
        th=threading.Thread(target=pulse,daemon=True)
        th.start()
        try:
            pending=list(apis)
            if update:
                present={r["api"] for r in self.current}
                for name in apis:
                    if name not in force and name in present and not (self.log/tag/(name+".json")).exists():
                        why=reason(self.root,SPECS[name],end)
                        if why:
                            skipped[name]=why
                pending=[a for a in pending if a not in skipped]
            if retry:
                pending=[a for a in pending if load(self.log/tag/(a+".json"),{}).get("state")=="failed"]
            if disk(self.root)<paths.stop_bytes():
                self.stop.set()
            # Complete directory dependencies before any consumer starts.
            heads=("trade_cal","stock_basic","index_basic","ths_index")
            late={"stk_week_month_adj"} if update else set()
            late.update(a for a in pending if SPECS[a].get("directory") in pending and SPECS[a]["directory"] not in heads)
            groups=[[a for a in heads if a in pending],
                    [a for a in pending if a not in heads and a not in late],
                    [a for a in pending if a in late]]
            with ThreadPoolExecutor(max_workers=8) as pool:
                for section,queue in zip(("directories","tables","dependent"),groups):
                    mark=time.monotonic()
                    n=self.ts.count
                    if section=="tables":
                        self.calendar=days_for(self.root,self.source)
                        discovered=getattr(self.ts,"update_calendar",None)
                        if update and isinstance(discovered,list) and "trade_cal" not in pending:
                            self.calendar=[d for d in discovered if d<=end]
                    active=set()
                    while active or queue:
                        if deadline is not None and time.monotonic()>=deadline:
                            self.stop.set()
                        while queue and not self.stop.is_set() and len(active)<self.ts.budget.concurrency():
                            api=queue.pop(0)
                            dep="adj_factor" if api=="stk_week_month_adj" and update else SPECS[api].get("directory")
                            if dep in failures:
                                failures.append(api)
                                continue
                            active.add(pool.submit(self.one,api,update,end,start,retry,deadline,tag))
                        if not active:
                            break
                        ready,active=wait(active,timeout=2,return_when=FIRST_COMPLETED)
                        for future in ready:
                            st=future.result()
                            rows[st["api"]]=st
                            if st["state"]=="failed":
                                failures.append(st["api"])
                    phases[section]=dict(sec=round(time.monotonic()-mark,3),calls=self.ts.count-n)
        finally:
            finished.set()
            th.join()
        why=f"磁盘可用空间低于 {paths.stop_gb():g} GB" if disk(self.root)<paths.stop_bytes() else ""
        if self.stop.is_set() and not why:
            why="按时限或调用总闸断点退出"
        if not update:
            incomplete={a:load(self.log/"backfill"/(a+".json"),{}).get("state") for a in apis}
            failures=sorted(set(failures)|{a for a,v in incomplete.items() if v=="failed"})
            if not failures and any(v!="done" for v in incomplete.values()):
                self.stop.set()
                why=why or "仍有待下载的单位"
        result="paused" if self.stop.is_set() else "failed" if failures else "done"
        if not update:
            progress.update(state=result,detail=why)
            save(self.log/"progress.json",progress)
        if update:
            from .refresh import refresh
            checks=refresh(self.root,end,phases)
        else:
            tick=time.monotonic()
            manifest(self.root)
            phases["manifest"]=dict(sec=round(time.monotonic()-tick,3),calls=0)
            tick=time.monotonic()
            check(self.root,end)
            phases["check"]=dict(sec=round(time.monotonic()-tick,3),calls=0)
        rec=dict(utc=started,end=end,command=command,ok=result=="done",calls=self.ts.count-base_calls,skipped=skipped,phases=phases,tag=tag,
                 secs=round(time.monotonic()-self.clock,3),revised_cells=0,revisions=0,
                 fails=failures,state=result,detail=why)
        if update:
            finish_update(self.log,rec,apis,rows,checks,morning)
        with (self.log/"runs.jsonl").open("a",encoding="utf-8") as h:
            h.write(json.dumps(rec,ensure_ascii=False)+"\n")
        status(self.root,end=end)
        render(self.root)
        if update and result=="done":
            (self.log/"pending-update.json").unlink(missing_ok=True)
        elif update:
            end_update(self.log,rec,utc())
        return rec
