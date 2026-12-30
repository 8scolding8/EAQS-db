"""Deterministic request units with calendar, period, directory and axis expansion."""
import datetime as dt
import itertools
import json
from pathlib import Path

import pandas as pd
pd.set_option("compute.use_numexpr",False)
from .client import Failure

SPECS=json.loads(Path(__file__).with_name("contracts.json").read_text("utf-8"))
# DB-1 probes found repeated business keys in these historical snapshots.
for name in ("fut_weekly_detail","us_basic"):
    SPECS[name]["multi"]=True
MONTHLY={"margin_mkt_m":("start_month","end_month"),
         **{a:("start_date","end_date") for a in ("fx_reserves","sdr_reserves","gold_reserves")},
         **{a:("start_m","end_m") for a in ("cn_m","cn_cpi","cn_ppi","cn_pmi","sf_month")}}
CAL_DAYS={"dc_member","st","dividend","report_rc","fund_div","new_share","fund_nav"}
DAY=dt.timedelta(days=1)


def fmt(d):
    return d.strftime("%Y%m%d")


def windows(start,end,width):
    d=dt.date.fromisoformat(start)
    last=dt.date.fromisoformat(end)
    while d<=last:
        hi=min(d+DAY*(width-1),last)
        yield fmt(d),fmt(hi)
        d=hi+DAY


def axes(s):
    keys=[k for k in s["axis"] if k in s["params"]]
    return [dict(zip(keys,v)) for v in itertools.product(*(s["axis"][k] for k in keys))]


def stock_intervals(root):
    files=sorted((root/"raw/tushare/stock_basic").glob("*.parquet"))
    columns=["ts_code","list_date","delist_date"]
    intervals={}
    for f in files:
        for code,lo,hi in pd.read_parquet(f,columns=columns).itertuples(index=False,name=None):
            if code in intervals:
                raise Failure("股票目录代码不唯一")
            intervals[code]=(lo,hi)
    return intervals


def outside_listing(params,intervals):
    lo,hi=intervals.get(params["ts_code"],(None,None))
    return ((pd.notna(lo) and lo>params["end_date"]) or
            (pd.notna(hi) and hi<params["start_date"]))


def units(s,end,start=None,days=None,codes=None,*,compact=True):
    """The registered backfill base precedes or equals the first positive probe."""
    api,mode=s["api"],s["mode"]
    left=start or s["start"] or end
    if mode=="snapshot":
        return axes(s)
    if left>end:
        return []
    templates=s["params"]
    def emit(**v):
        return {k:val.format(**v) if isinstance(val,str) else val for k,val in templates.items()}
    out=[]
    for axis in axes(s):
        if mode=="by_range" or (compact and api=="opt_mkt_d"):
            if api=="fut_weekly_detail":
                dates=pd.date_range(left,end,freq="W-FRI")
                for i in range(0,len(dates),26):
                    block=dates[i:i+26]
                    out.append(emit(start_week=block[0].strftime("%G%V"),end_week=block[-1].strftime("%G%V")))
                continue
            width={"trade_cal":730,"fut_trade_cal":730,"hk_tradecal":730,"us_tradecal":730,
                   "vix_index":365,"index_global":120,"fx_midrate":90,"shibor_quote":120,
                   "eco_cal":31,"opt_mkt_d":180,"margin_mkt_d":730,"stk_account":365,
                   "moneyflow_mkt_dc":730,"gz_index":365,"wz_index":365,
                   "libor":730,"hibor":730,"shibor_lpr":730,"shibor":730,"margin":365}.get(api,
                   730 if api.startswith("us_") else 30)
            for a,b in windows(left,end,width):
                out.append(dict(start_date=a,end_date=b) if api=="opt_mkt_d" else emit(start=a,end=b,**axis))
        elif mode=="by_day":
            if api in CAL_DAYS:
                cal=[fmt(x) for x in pd.date_range(left,end)]
            else:
                if days is None:
                    raise Failure("缺少已核实的交易日历")
                cal=[x for x in days if left<=x<=end]
            if api=="fund_share" and axis.get("market")=="O":
                cal=[fmt(x) for x in pd.date_range(left,end,freq="QE")]
            out.extend(emit(day=d,**axis) for d in cal)
        elif mode=="by_period":
            if api=="fund_portfolio":
                for period in pd.date_range(left,end,freq="QE"):
                    day=fmt(period)
                    cutoff=min(end,fmt(period+dt.timedelta(days=89)))
                    out.extend(emit(period=day,start=a,end=b) for a,b in windows(day,cutoff,s["ann_window"]))
                    if cutoff<end:
                        out.append(emit(period=day,start=fmt(period+dt.timedelta(days=90)),end=end))
                continue
            elif api in MONTHLY and compact:
                dates=pd.period_range(left,end,freq="M")
                for i in range(0,len(dates),60):
                    months=dates[i:i+60]
                    out.append(dict(zip(MONTHLY[api],(u.strftime("%Y%m") for u in (months[0],months[-1])))))
                continue
            if api=="pledge_stat":
                out.extend(emit(week_end=fmt(d)) for d in pd.date_range(left,end,freq="W-FRI"))
            elif "{month}" in templates.values():
                out.extend(emit(month=d.strftime("%Y%m"),**axis) for d in pd.period_range(left,end,freq="M"))
            else:
                out.extend(emit(period=fmt(d),quarter=f"{d.year}Q{d.quarter}",**axis)
                           for d in pd.date_range(left,end,freq="QE"))
        elif mode=="by_code":
            ids=s["axis"].get("verified_codes") or codes
            if not ids:
                raise Failure("代码目录为空或缺失")
            for code in sorted(set(ids)):
                if "start_date" not in templates:
                    out.append(emit(code=code))
                else:
                    width=s.get("window_days",330)
                    out.extend(emit(code=code,start=a,end=b) for a,b in windows(left,end,width))
        else:
            raise Failure("未知取法")
    return out
