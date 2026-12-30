"""Calendar, publication and period boundaries for offline quality checks."""
import datetime as dt
from bisect import bisect_left,bisect_right
from collections import Counter,defaultdict
import csv
from functools import lru_cache
from pathlib import Path

import pandas as pd
pd.set_option("compute.use_numexpr",False)
import pyarrow.parquet as pq

from .dictionary import NOTES,RULES
from .catalog import fmt

LIMITS=RULES["thresholds"]


def read_calendars(root):
    markets={}
    for api,exchanges in RULES["calendar"].items():
        for path in sorted((root/"raw/tushare"/api).glob("*.parquet")):
            table=pq.ParquetFile(path)
            if not {"is_open","cal_date"}<=set(table.schema_arrow.names):
                continue
            cols=["cal_date","is_open"]+(["exchange"] if "exchange" in table.schema_arrow.names else [])
            table=table.read(columns=cols)
            names=table["exchange"].to_pylist() if "exchange" in cols else [exchanges[0]]*len(table)
            for key,day,opened in zip(names,table["cal_date"].to_pylist(),table["is_open"].to_pylist()):
                if day and str(opened)=="1":
                    markets.setdefault(key,set()).add(day)
    return {k:sorted(v) for k,v in markets.items()}


def calendar_for(rule,markets):
    groups={}
    for market in rule["markets"]:
        key=market if market in markets else RULES["market_proxy"].get(market,market)
        if key in markets:
            groups[market]=markets[key]
    sets=[set(v) for v in groups.values()]
    result=(set.intersection(*sets) if rule.get("intersection") else set.union(*sets)) if sets else set()
    return sorted(result),groups


def release_lag(meta,end,stamp=None):
    lag=int(meta["lag"])
    if pd.isna(meta["hhmm"]):
        return lag
    clock=dt.timezone(dt.timedelta(hours=8))
    when=dt.datetime.fromisoformat(stamp).astimezone(clock) if stamp else dt.datetime.now(clock)
    return lag+int(fmt(when)==end and when.hour*100+when.minute<int(meta["hhmm"]))


def due_days(cal,end,meta,stamp=None):
    if not end:
        return []
    ds=[v for v in cal if v<=end]
    lag=release_lag(meta,end,stamp)
    return ds[:-lag] if lag else ds


@lru_cache(maxsize=1)
def session_reference():
    """Frozen presence only. Each bit is one day since January 1, LSB first."""
    result=defaultdict(lambda:defaultdict(set))
    with Path(__file__).with_name("market_sessions.csv").open(encoding="ascii") as stream:
        for r in csv.DictReader(stream):
            days=result[r["api"]][r["market"]]
            start=dt.date(int(r["year"]),1,1)
            mask=int(r["days"],16)
            for i in range(mask.bit_length()):
                if mask & (1<<i):
                    days.add((start+dt.timedelta(days=i)).isoformat().replace("-",""))
    return result


def session_filter(rule,cal):
    if not rule.get("bond_exclusions") or not cal:
        return cal
    closed=set()
    for year in range(int(cal[0][:4]),int(cal[-1][:4])+1):
        oct1=dt.date(year,10,1)
        nov11=dt.date(year,11,11)
        closed.add(fmt(oct1+dt.timedelta(days=7+(-oct1.weekday())%7)))
        closed.add(fmt(nov11+dt.timedelta(days=int(nov11.weekday()==6))))
    closed.difference_update(rule.get("observed_open",()))
    return [d for d in cal if d not in closed]


def last_period(kind,end,cal,rule=None):
    day=dt.date.fromisoformat(end)
    if kind=="week":
        # Use the final trading day, including short holiday weeks.
        fri=day+dt.timedelta(days=4-day.weekday())
        if fri>day:
            fri-=dt.timedelta(days=7)
        last=fmt(fri)
        pos=bisect_right(cal,last)
        return cal[pos-1] if pos and cal[pos-1]>=fmt(fri-dt.timedelta(days=4)) else last
    rule=rule or {}
    cutoff=rule.get("release_by_month",{}).get(end[:6],rule.get("release_day",1))
    lag=rule.get("period_lag",1)+int(day.day<cutoff)
    # A fixed lag avoids using the file's own last row to excuse a missed release.
    scale=12 if kind=="month" else 4
    year,p=divmod(day.year*scale+(day.month-1)//(12//scale)-lag,scale)
    return f"{year}{p+1:02}" if kind=="month" else f"{year}Q{p+1}"


def expected_date(s,end,cal,meta=None,stamp=None):
    if not end:
        return None
    rule=RULES["tables"][s["api"]]
    kind=rule["kind"]
    if kind in ("event","snapshot"):
        return None
    if kind=="calendar":
        return end
    if kind=="day":
        ds=due_days(session_filter(rule,cal),end,meta or NOTES[s["api"]],stamp)
        return ds[-1] if ds else None if cal else end
    return last_period("week" if kind=="mixed" else kind,end,cal,rule)


def period_key(value,kind):
    if kind=="month":
        return value[:6]
    if kind=="week":
        if len(value)==6:
            return value
        return dt.date.fromisoformat(value).strftime("%G%V")
    if "Q" in value:
        return value[:6]
    return value[:4]+"Q"+str((int(value[4:6])-1)//3+1)


def period_gaps(dates,kind,due,*,start=None):
    observed={period_key(v,kind) for v in dates}
    if not observed:
        return []
    first,last=min(observed),period_key(due,kind)
    if start:
        first=min(first,period_key(start,kind))
    if kind=="week":
        start=dt.date.fromisocalendar(int(first[:4]),int(first[4:]),1)
        stop=dt.date.fromisocalendar(int(last[:4]),int(last[4:]),1)
        planned={d.strftime("%G%V") for d in pd.date_range(start,stop,freq="7D")}
    else:
        fmt_key="%Y%m" if kind=="month" else "%YQ%q"
        planned={d.strftime(fmt_key) for d in pd.period_range(first,last,freq="M" if kind=="month" else "Q")}
    return sorted(planned-observed)


def request_summary(cps):
    states={}
    for cp in cps:
        for key,rec in cp.get("units",{}).items():
            states[key]=rec
    status=Counter(r["state"] for r in states.values())
    days={}
    for item in states.values():
        params=item.get("params",{})
        for k in ("trade_date","report_date","nav_date","cal_date","date","ann_date","period","end_date","month","m","q"):
            d=params.get(k)
            if d and (k!="end_date" or params.get("start_date",d)==d):
                days.setdefault(str(d),set()).add(item["state"])
                break
    ranges=[(r["params"]["start_date"],r["params"]["end_date"],r["state"])
            for r in states.values() if "start_date" in r.get("params",{}) and
            "end_date" in r["params"] and not r["params"].get("ts_code")]
    return status,days,ranges


def count_drops(counts,cal,emit,rule):
    size=LIMITS["history"]
    dates=[d for d in cal if d in counts]
    if len(dates)<=size:
        emit("OK","行数骤降",dates[-1] if dates else "","历史不足，未判",n=len(dates))
        return
    values=pd.Series([counts.get(d) for d in cal],index=cal,dtype="float64")
    typical=values.shift().rolling(size,min_periods=size).median()
    low=values.gt(0)&values.lt(typical*LIMITS["warn_ratio"])
    for day,baseline in typical[low].items():
        level="FAIL" if rule["core"] and counts[day]<baseline*LIMITS["fail_ratio"] else "WARN"
        emit(level,"行数骤降",day,f"实有 {counts[day]} 行，前 {size} 个开市日中位数 {baseline:g}",n=counts[day])


def check_markets(api,rule,groups,parts,counts,lower,end,meta,stamp,windows,emit):
    # Exchange calendars decide expected sessions. A historical presence mask
    # additionally detects losses where an independent calendar is unavailable.
    ref=session_reference().get(api,{}) if rule.get("session_reference") and windows else {}
    for name in dict.fromkeys([*groups,*ref]):
        days=groups.get(name,[])
        actual=parts.get(name,{})
        if not actual and not rule.get("session_reference"):
            emit("OK","交易日齐全",end,name+" 本窗无独立记录，单市场连续性未判")
            continue
        left=lower if rule.get("session_reference") else max(lower,min(actual))
        expected={d for d in due_days(days,end,meta,stamp) if d>=left}
        for day in sorted(expected-actual.keys()):
            if counts.get(day):
                emit("WARN","交易日齐全",day,name+" 开市，缺本市场的记录")
        for day in sorted(ref.get(name,set()).difference(actual,expected)):
            if lower<=day<=end and any(lo<=day<=hi and state=="merged" for lo,hi,state in windows):
                emit("WARN","交易日齐全",day,name+" 已核实的历史市场日缺失，见 market_sessions.csv")


def continuity(spec,rule,cal,groups,counts,parts,end,meta,stamp,requested,windows,emit):
    api=spec["api"]
    kind=rule["kind"]
    if not end or not counts or kind in ("snapshot","event"):
        return
    start=rule.get("source_start") or spec["start"] or "00010101"
    first=min(counts)
    anchors=[d for d in requested if len(d)==8 and d.isdigit() and d<=end]
    anchors.extend(lo for lo,hi,_ in windows if len(lo)==8 and lo<=end)
    if kind=="month":
        anchors.extend(d+"01" for d in requested if len(d)==6 and d.isdigit() and d<=end[:6])
    lower=max(start,min([first,*anchors]))
    if kind=="calendar":
        dates=pd.date_range(lower,end).strftime("%Y%m%d").tolist()
        opened=set(cal)
        for name in RULES["calendar"][api]:
            initial=RULES["venue_starts"].get(name,start)
            obs=parts.get(name,{})
            sparse=rule.get("open_only",{}).get(name)
            for day in dates[bisect_left(dates,initial):]:
                if day in obs:
                    continue
                if (sparse and day<=sparse["through"] and day not in opened and
                        all(day in parts.get(k,{}) and k in groups for k in sparse["peers"])):
                    continue
                emit("FAIL","交易日齐全",day,name+" 交易日历缺自然日，无法判断开闭市")
        return
    if kind=="day":
        ds=[v for v in due_days(session_filter(rule,cal),end,meta,stamp) if v>=lower]
        if not ds:
            emit("OK","交易日齐全",end,"缺对应日历或未到发布日，未判")
        for market in rule["markets"]:
            if market not in groups:
                emit("OK","交易日齐全",end,market+" 交易日历不在本次数据内，未判")
        for day in ds:
            if counts.get(day):
                continue
            if day in rule.get("archived_days",()) or any(lo<=day<=hi for lo,hi in rule.get("archived_ranges",())):
                emit("OK","交易日齐全",day,"E26 首批核定的来源历史空档，仍无观测值")
                continue
            covered={state for lo,hi,state in windows if lo<=day<=hi}
            empty=requested.get(day,covered)=={"empty"}
            event=empty and "E05" in rule["exceptions"]
            level="OK" if event else "FAIL" if rule["core"] else "WARN"
            desc=("事件表当日源端返回空（E05）" if event else "已请求，来源响应为空，待核缺口" if empty else
                  "取数记录有行，盘上缺失" if "merged" in requested.get(day,()) else
                  "所在区间有响应，当日无行，需核实发布情况" if "merged" in covered else "开市日缺行，未见对应单日空响应")
            emit(level,"交易日齐全",day,desc)
        if "行数骤降" in rule["rules"]:
            count_drops(counts,ds,emit,rule)
        if rule["axis"]:
            check_markets(api,rule,groups,parts,counts,lower,end,meta,stamp,windows,emit)
        return
    scopes={"week":parts.get("week",{}),"month":parts.get("month",{})} if kind=="mixed" else {kind:counts}
    for freq,observed in scopes.items():
        due=last_period(freq,end,cal,rule)
        if kind=="mixed" and requested:
            # Targeted code history after a corporate action is not a
            # historical market-wide download. Only use the market window.
            full_days=[d for d in requested if len(d)==8 and d.isdigit()]
            if full_days:
                first_day=min(full_days)
                observed={d:n for d,n in observed.items() if d>=first_day}
        if not observed:
            emit("OK","期数连续",due,"所取窗口内无该频率历史，未判",field=freq)
            continue
        empty_periods={period_key(x,freq) for x,v in requested.items() if len(x)>=6 and v=={"empty"}}
        boundary=lower if freq=="month" and rule.get("source_start") else None
        for gap in period_gaps(observed,freq,due,start=boundary):
            if freq=="week" and cal:
                monday=dt.date.fromisocalendar(int(gap[:4]),int(gap[4:]),1)
                lo,hi=fmt(monday),fmt(monday+dt.timedelta(days=4))
                pos=bisect_left(cal,lo)
                if 0<pos<len(cal) and cal[pos]>hi:
                    emit("OK","期数连续",gap,"本市场整周休市（E01）",field=freq)
                    continue
            exc=gap in empty_periods and "E13" in rule["exceptions"]
            reason="对应报告期已请求为空（E13）" if exc else "已结束的周期无记录"
            emit("OK" if exc else "WARN","期数连续",gap,reason,field=freq)
