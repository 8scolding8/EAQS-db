"""Run cadence uses the requested business date, never a file modification date."""
import datetime as dt
import re

import pandas as pd
pd.set_option("compute.use_numexpr",False)

from .client import Failure
from .files import load
from .overview import history,update_report

FULL_QUARTER={"stk_rewards","fina_audit"}
DISCLOSURE={1,2,3,4,7,8,10}


def reports(s):
    return s["mode"]=="by_period" and (s["group"].endswith("/ 财务数据") or
            s["api"] in {"top10_holders","top10_floatholders","fund_portfolio"})


def latest_session(root,client,morning,now=None):
    from .catalog import SPECS,fmt
    from .overview import open_days
    from .client import fetch
    now=now or dt.datetime.now(dt.timezone(dt.timedelta(hours=8)))
    cutoff=now.date()-dt.timedelta(days=int(morning or now.hour<15))
    hi=fmt(cutoff)
    known=open_days(root)
    if hi in known:
        client.update_calendar=known
        return hi
    query=dict(exchange="SSE",start_date=fmt(cutoff-dt.timedelta(days=40)),end_date=hi)
    cal=fetch(SPECS["trade_cal"],query,client)
    if cal.empty or set(cal.exchange)!={"SSE"} or not cal.cal_date.between(query["start_date"],hi).all():
        raise Failure("无法确认最新交易日")
    sessions=cal.loc[cal.is_open.astype(str).eq("1"),"cal_date"]
    if sessions.empty or hi not in set(cal.cal_date):
        raise Failure("交易日历不完整")
    client.update_calendar=sorted({v for v in known if v<query["start_date"]}|set(sessions))
    return max(sessions)


def catch_up(root,client,end,morning,apis):
    """Replay missed business dates in order, with an independent receipt per day."""
    mode="晨档" if morning else "晚档"
    for r in reversed(history(root)):
        if not r.get("ok") or r.get("command")!="update":
            continue
        if r.get("mode")==mode and r.get("report"):
            if not set(apis)<=set(update_report(root,r).get("tables",{})):
                continue
        elif (not r.get("mode") and not r.get("report")
              and re.fullmatch(r"updates/[0-9]+",r.get("tag",""))):
            # DB-3 had no mode/report. Require complete per-table receipts,
            # since an operator may have updated just one table more recently.
            folder=root/"_log"/r["tag"]
            if folder.resolve()!=folder:
                continue
            required=set(apis)-set(r.get("skipped",{}))
            receipts=(load(folder/(api+".json"),{}) for api in required)
            if any(cp.get("state")!="done" or cp.get("as_of",r["end"])!=r["end"] for cp in receipts):
                continue
        else:
            continue
        last=r["end"]
        return [d for d in client.update_calendar if last<d<=end] or [end]
    # The first scheduled update after backfill has no DB-5 report yet.
    # Anchor it only to a successful baseline covering the whole request.
    baseline=load(root/"_log/progress.json",{})
    last=baseline.get("end")
    if (baseline.get("state")=="done" and last and last<end
            and set(apis)<=set(baseline.get("apis",[]))):
        return [d for d in client.update_calendar if last<d<=end] or [end]
    return [end]


def previous(root,api):
    log=root/"_log"
    name=api+".json"
    records=sorted((log/"updates").glob("*/"+name),reverse=True)
    for path in [*records,log/"backfill"/name]:
        cp=load(path,{})
        if cp.get("state")!="done":
            continue
        if cp.get("as_of"):
            return cp["as_of"]
        # Before DB-1c the requested date only existed on the surrounding run.
        stamp=cp.get("started_utc") or cp.get("finished_utc")
        if stamp:
            command="backfill" if path.parent.name=="backfill" else "update"
            for row in reversed(history(root)):
                if row.get("command")==command and row.get("utc","")<=stamp and row.get("end"):
                    return row["end"]
            return stamp[:10].replace("-","")
    return None


def reason(root,s,end):
    day=dt.date.fromisoformat(end)
    if s["mode"]=="snapshot":
        freq=s["freq"]
    elif reports(s):
        freq="日" if day.month in DISCLOSURE else "周"
    elif s["api"] in FULL_QUARTER:
        freq="季"
    else:
        return None
    if freq=="日" and s["mode"]=="snapshot":
        return None
    last=previous(root,s["api"])
    if not last:
        return None
    prev=dt.date.fromisoformat(last)
    def bucket(date):
        if freq=="日":
            return date
        if freq=="周":
            return date.isocalendar()[:2]
        if freq=="季":
            return date.year,(date.month-1)//3
        return date.year,date.month
    if bucket(day)==bucket(prev):
        return "未到重取日，上次 "+last
    return None


def report_start(end):
    return pd.date_range(end=end,periods=6,freq="QE")[0].strftime("%Y%m%d")


def factor_changes(root,after,end,sessions=None):
    """Compare only adjacent observed market sessions. Never bridge a missing value."""
    folder=root/"raw/tushare/adj_factor"
    paths=[f for f in sorted(folder.glob("*.parquet")) if after[:4]<=f.stem.split("_")[-1][:4]<=end[:4]]
    if not paths:
        raise Failure("缺少相邻交易日的复权因子")
    frame=pd.concat([pd.read_parquet(f,columns=["ts_code","trade_date","adj_factor"],
        filters=[("trade_date",">=",after),("trade_date","<=",end)]) for f in paths],ignore_index=True)
    if frame.empty:
        raise Failure("复权因子比较窗口为空")
    if frame.duplicated(["ts_code","trade_date"]).any():
        raise Failure("复权因子键重复")
    v=frame.pivot(index="trade_date",columns="ts_code",values="adj_factor").sort_index()
    if sessions and set(sessions)-set(v.index):
        raise Failure("比较区间缺少市场交易日的复权因子")
    prior=v.shift()
    mask=v.notna() & prior.notna() & v.ne(prior)
    return {str(code):mask.index[mask[code]].tolist() for code in mask.columns[mask.any()]}
