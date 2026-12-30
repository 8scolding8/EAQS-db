# Source: a-share-market-state 252990b8450fa9a14018f9edc149ed06a80e61a7 mstate/collect/checks.py
"""Legacy market checks plus partition, schema, key, freshness and revision checks."""
import datetime as dt
import re
from collections import Counter,defaultdict
from pathlib import Path
from types import SimpleNamespace
import pandas as pd
pd.set_option("compute.use_numexpr",False)
import pyarrow as pa
import pyarrow.parquet as pq

from .catalog import SPECS
from .client import utc
from .files import load, save, sha
from .overview import reference_date
from .dictionary import RULES, NOTES, physical, receipts, availability, table_labels, window_note
from .periods import (LIMITS, read_calendars, calendar_for, request_summary, expected_date,
                      period_key, continuity, due_days)
from .store import bucket, file_for, partition_date, verified_repeat

def _r(ds, level, what, **detail):
    return {"dataset": ds, "level": level, "what": what, "detail": detail}


def _year_files(root: Path, spec: SimpleNamespace, years: set[str]) -> pd.DataFrame:
    parts = [pd.read_parquet(f) for y in sorted(years) for f in (root / spec.api).glob(f"{spec.api}_{y}*.parquet")]
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()


def check_by_day(root: Path, cal: list[str], end: str, spec: SimpleNamespace) -> list[dict]:
    i = cal.index(end)
    look = cal[max(0, i + 1 - LIMITS["legacy_look"]): i + 1]
    df = _year_files(root, spec, {d[:4] for d in look})
    if df.empty:
        return [_r(spec.name, "FAIL" if spec.core else "WARN", "没有数据")]
    df[spec.dkey] = df[spec.dkey].astype(str)
    df = df[df[spec.dkey].isin(look)]
    n = df.groupby(spec.dkey).size().reindex(look, fill_value=0)
    out = []
    if spec.daily:
        due = look[: len(look) - spec.lag] if spec.lag else look
        miss = [d for d in due[-LIMITS["legacy_recent"]:] if n[d] == 0]
        late = [d for d in look[-spec.lag:] if spec.lag and n[d] == 0]
        if miss:
            out.append(_r(spec.name, "FAIL" if spec.core else "WARN", "有交易日没有数据", days=miss))
        if late:
            out.append(_r(spec.name, "OK", "发布滞后以内尚未发布", days=late, lag=spec.lag))
        med = float(n.iloc[-LIMITS["history"]-1:-1].median()) if len(n) >= LIMITS["legacy_min"] else 0
        low = [d for d in look[-LIMITS["legacy_recent"]:] if med and 0 < n[d] < LIMITS["warn_ratio"] * med]
        if low:
            out.append(_r(spec.name, "FAIL" if spec.core and min(n[d] for d in low) < LIMITS["fail_ratio"] * med else "WARN",
                          "行数比前 20 天中位数少 10% 以上", days={d: int(n[d]) for d in low}, median=med))
    if spec.api == "daily":
        cols = ["open", "high", "low", "close", "vol", "amount"]
        w = df.sort_values(["ts_code", spec.dkey])
        prev = w.groupby("ts_code")[cols].shift(1)
        same = (w[cols] == prev).all(axis=1)
        share = same.groupby(w[spec.dkey]).mean()
        bad = {d: round(float(share[d]), 3) for d in look[-LIMITS["legacy_recent"]:] if d in share.index and share[d] > LIMITS["price_copy"]}
        if bad:
            out.append(_r(spec.name, "FAIL", "整天照抄前一天（开高低收量额全同的比例 > 50%）", days=bad))
        new = df[df[spec.dkey].isin(look[-LIMITS["legacy_recent"]:])]
        badv = int(((new["close"] < RULES["ranges"]["价格"]["minimum"]) | (new["amount"] < RULES["ranges"]["成交量"]["minimum"])).sum())
        if badv:
            out.append(_r(spec.name, "FAIL", "收盘价 < 0 或成交额 < 0", rows=badv))
    if spec.api == "daily_basic":
        new = df[df[spec.dkey].isin(look[-LIMITS["legacy_recent"]:])]
        tr = pd.to_numeric(new["turnover_rate"], errors="coerce")
        badv = int(((tr < RULES["ranges"]["占比"]["minimum"]) | (tr > RULES["ranges"]["占比"]["maximum"])).sum())
        if badv:
            out.append(_r(spec.name, "WARN", "换手率不在 0～100", rows=badv))
    if not out:
        out.append(_r(spec.name, "OK", "最近 10 个交易日行数正常", last=int(n.iloc[-1]), median=float(n.iloc[-LIMITS["history"]-1:-1].median()) if len(n) >= LIMITS["legacy_min"] else None))
    return out



def check_fund_share(root: Path, cal: list[str], end: str) -> list[dict]:
    """深交所 ETF 份额整天照抄前一天（tushare 2025-07-08 出过）：最近 10 天里份额全同的比例。"""
    i = cal.index(end)
    look = cal[max(0, i + 1 - LIMITS["share_look"]): i + 1]
    parts = []
    for f in sorted((root / "fund_share").glob("*.parquet")):
        d = pd.read_parquet(f, columns=["ts_code", "trade_date", "fd_share"])
        parts.append(d[d["ts_code"].str.endswith(".SZ",na=False) & d["trade_date"].astype(str).isin(look)])
    if not parts:
        return []
    df = pd.concat(parts).sort_values(["ts_code", "trade_date"])
    df["prev"] = df.groupby("ts_code")["fd_share"].shift(1)
    s = (df["fd_share"] == df["prev"]).groupby(df["trade_date"].astype(str)).mean()
    bad = {d: round(float(v), 3) for d, v in s.items() if d in look[-LIMITS["legacy_recent"]:] and v > LIMITS["share_copy"]}
    if bad:
        return [_r("fund_share", "WARN", "深交所 ETF 份额与前一天全同的比例 > 95%（疑似照抄）", days=bad)]
    return [_r("fund_share", "OK", "深交所 ETF 份额没有整天照抄")]


def field_bounds(s):
    out={}
    for category,setting in RULES["ranges"].items():
        pattern=re.compile(setting["pattern"])
        for col,dtype in s["types"].items():
            if dtype!="str" and pattern.fullmatch(col):
                out[col]=(category,setting)
    return out


def zero_prices(df,date,bounds,emit,fallback,rule,listings):
    prices=[k for k,(name,_) in bounds.items() if name=="价格" and k!="adj_factor"]
    if not prices:
        return
    zeros=df[prices].eq(0).fillna(False)
    left=zeros.any(axis=1)
    if not left.any():
        return
    def missing(cols):
        return df[[k for k in cols if k in df]].fillna(0).eq(0).all(axis=1)
    def reject_or_record(mask,level,reason):
        selected=left & mask.fillna(False)
        if selected.any():
            periods=df[date] if date else pd.Series(fallback,index=df.index)
            if rule.get("zero_quote"):
                periods=periods.fillna(df[rule["zero_quote"]["period"]])
            periods=periods.fillna(fallback)
            for day,group in zeros.loc[selected].groupby(periods[selected]):
                fields=",".join(group.columns[group.any()])
                emit(level,"取值范围",day,f"{reason}，零价 {len(group)} 行",field=fields,n=len(group))
            left.loc[selected]=False
    exc=rule["exceptions"]
    quote=rule.get("zero_quote")
    if quote:
        reject_or_record(df.exchange.eq(quote["market"]) & zeros[quote["price"]] &
                         df.vol.eq(0) & df.amount.eq(0),"OK","E27 主力合约无成交占位")
    if "E20" in exc:
        reject_or_record(df.ts_code.str.endswith(".BJ") & df.up_limit.eq(99999.99) & df.down_limit.eq(0) &
                         df.ts_code.map(listings).eq(df[date]),"OK","E20 北交所首日不限价")
    if "E21" in exc:
        reject_or_record(df.exchange.eq("CZCE") & df.vol.gt(0) & zeros.pre_close & zeros.sum(axis=1).eq(1),
                         "OK","E21 郑商所期权昨收占位")
    if "E19" in exc:
        reject_or_record(missing([k for k in df if "amount" in k and not k.endswith("stock")]+["close","pct_change"]),
                         "OK","E19 资金流全零占位")
    if "E17" in exc:
        no_trade=missing(["vol","amount"])
        reject_or_record(no_trade & missing(prices),"OK","E17 无成交占位")
        if "E18" in exc:
            valid=~(df.close.eq(0) & df.pre_close.gt(0))
            reject_or_record(no_trade & valid & missing(["open","high","low"]),
                             "OK","E18 无成交，仅有参考价")
    reject_or_record(left,"WARN","零价待核，不能当成交价")


def ranges(df,date,bounds,emit,fallback,rule,listings=None):
    for ex in RULES["exceptions"]:
        if ex["id"] not in rule["exceptions"] or ex["action"]!="unpublished":
            continue
        mask=df.ts_code.str.endswith(ex["suffix"],na=False)&df[ex["zero"]].eq(0).all(axis=1)
        if mask.any():
            for day,n in df.loc[mask,date].value_counts().items():
                emit("WARN","取值范围",day,f"{ex['id']} 中信未披露的开高低和量均为零，共 {n} 行，不能当成交价",
                     field=",".join(ex["zero"]),n=int(n))
            df=df.copy()
            df.loc[mask,ex["fields"]]=None
    zero_prices(df,date,bounds,emit,fallback,rule,listings)
    for col,(name,setting) in bounds.items():
        v=df[col]
        lo=setting["minimum"]
        strict=setting.get("exclusive") and (name!="价格" or col=="adj_factor")
        mask=v.le(lo) if strict else v.lt(lo)
        if "maximum" in setting:
            mask|=v.gt(setting["maximum"])
        if not mask.any():
            continue
        x=v[mask]
        periods=df.loc[mask,date].fillna(fallback) if date else pd.Series(fallback,index=x.index)
        for day,group in x.groupby(periods):
            interval=("(" if setting.get("exclusive") else "[")+str(lo)+", "+str(setting.get("maximum","+∞"))+("]" if "maximum" in setting else ")")
            emit(setting["level"],"取值范围",day,
                 f"{col} {name}应在 {interval}，越界 {len(group)} 行，样例 {group.iloc[0]:g}",
                 field=col,n=len(group))


def scope_rows(df,days,axis,parts,rule):
    mapping={}
    if axis=="ts_code" and rule.get("session_reference"):
        mapping={k:m for m,codes in RULES["calendar_codes"].items() for k in codes}
    for key,day in zip(df[axis].to_numpy(dtype=object,na_value=None),days):
        if key and day is not None:
            parts[mapping.get(key,key)][day]+=1


def partition_facts(root,s,f,df,days,part_counts,emit,reference):
    # One pass counts distinct dates. Use the ingest parser for non-canonical
    # dates, nulls, and all mismatches, including the 0000 partition.
    part_counts.update(days)
    nulls=part_counts.pop(None,0)
    width=6 if s["month"] else 4
    label=f.stem[-width:]
    if (not nulls and label.isdecimal() and file_for(root,s,label)==f and
            all(day.startswith(label) for day in part_counts)):
        return len(df) if label=="0"*width else 0
    labels=bucket(s,df)
    if "分区日期" in RULES["tables"][s["api"]]["rules"] and any(file_for(root,s,x)!=f for x in labels.unique()):
        emit("FAIL","分区日期",reference,f.name+" 分区日期不符")
    return int(labels.str.fullmatch("0+").sum())


def snapshot_rows(cps,total,emit,end):
    # Before a snapshot arrives it may have no previous data. A current receipt
    # alone cannot serve as its own comparison.
    sizes=[c["stats"]["rows"] for c in cps if c.get("state")=="done" and c.get("stats",{}).get("rows")]
    if sizes and sizes[-1]==total:
        sizes.pop()
    if not sizes:
        emit("OK","行数骤降",end,"无前一快照行数，历史不足，未判")
    elif total<sizes[-1]*LIMITS["snapshot_ratio"]:
        emit("WARN","行数骤降",end,f"上次 {sizes[-1]} 行，本次 {total} 行",n=total)


def inspect_table(root,s,end,cal,*,markets=None,labels=None,logs=None,cache=None):
    api=s["api"]
    rule=RULES["tables"][api]
    enabled=rule["rules"]
    raw=root/"raw/tushare"
    files=sorted((raw/api).glob("*.parquet"))
    log_root=logs or root
    cps=receipts(log_root,api)
    meta=(labels or NOTES)[api]
    cp=load(log_root/"_log/backfill"/(api+".json"),{})
    repeat=cp.get("non_unique_unit") or verified_repeat(reversed(cps))
    multi=bool(s["multi"] or cp.get("multi") or repeat)
    stamp=max((c.get("finished_utc") or c.get("updated_utc") or "" for c in cps if c.get("state")=="done"),default="")
    states,requested,windows=request_summary(cps)
    available=availability(bool(files),cps)
    events=[]
    reference=end or (stamp[:10].replace("-","") if stamp else "") or dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d")
    def emit(level,code,period,message,field="",n=None):
        events.append(dict(level=level,rule=code,period=str(period or reference),reason=message,field=field,n=n))

    def result(due=None):
        bad=[r for r in events if r["level"]!="OK"]
        level="FAIL" if any(r["level"]=="FAIL" for r in bad) else "WARN" if bad else "OK" if files else "未下载"
        reason="，".join(dict.fromkeys(r["reason"] for r in bad))
        if len(reason)>750:
            reason=reason[:750]+f"… 共 {len(bad)} 条，见 checks.json"
        return dict(level=level,reason=reason or (available if not files else ""),issues=events,
                    availability=available,expected_last=due,empty_units=states["empty"])

    if "请求过但为空" in enabled and states["empty"]:
        empty=sorted(k for k,v in requested.items() if v=={"empty"})
        span=" 至 ".join(dict.fromkeys([empty[0],empty[-1]])) if empty else reference
        emit("OK","请求过但为空",span,f"有效检查点中 {states['empty']} 个空单位，{available}。空响应不代表停更。",n=states["empty"])
    if not files:
        if states["merged"] or any(c.get("stats",{}).get("rows",0) for c in cps):
            emit("FAIL","列与登记一致",reference,"检查点曾发布数据，未找到任何分区")
        elif states["failed"]:
            emit("WARN","请求过但为空",reference,"存在失败单位，不能判定来源为空")
        else:
            emit("OK","请求过但为空",reference,window_note(api,cps))
        return result()
    if markets is None:
        markets=read_calendars(root)
    session,groups=calendar_for(rule,markets)
    if not session and not markets:
        session=cal
    for target,source in RULES["market_proxy"].items():
        if target in groups and target not in markets and rule["kind"]=="day" and rule["axis"]:
            emit("OK","交易日齐全",reference,f"缺 {target} 独立日历，使用 {source} 开市日提示，不确认独立覆盖")
    due=expected_date(s,end,session,meta,stamp)
    if "快照单文件与排序" in enabled and files!=[file_for(root,s,"")]:
        emit("FAIL","快照单文件与排序",reference,"快照不是单文件，请运行 migrate-snapshots")
    need=physical(s)
    kind={"str":pa.string(),"float":pa.float64(),"int":pa.int64()}
    bounds=field_bounds(s) if "取值范围" in enabled else {}
    date=partition_date(s)
    axis=rule["axis"]
    if rule["kind"]=="calendar" and "exchange" in need:
        axis="exchange"
    if rule["kind"]=="mixed":
        axis="freq"
    tracking="活跃代码末日" in enabled
    recent={}
    seen_keys=set()
    counts=Counter()
    parts=defaultdict(Counter)
    total=dropped=0
    schema_ok=True
    dupe_count=0
    listings={}
    listing_hash=""
    if api=="stk_limit":
        import hashlib
        for stock in sorted((raw/"stock_basic").glob("*.parquet")):
            data=pd.read_parquet(stock,columns=["ts_code","list_date"])
            listings.update(zip(data.ts_code,data.list_date))
        listing_hash=hashlib.sha256(str(sorted(listings.items())).encode()).hexdigest()
    for f in files:
        # Cache only immutable per-file facts. Calendar, receipts, cross-table
        # and timeliness decisions are recomputed against the current run.
        reusable=cache is not None and not (date and s["date"] not in s["key"])
        k=f.relative_to(root).as_posix()
        if reusable:
            saved=cache.get(k,"quality")
            if saved and saved["multi"]==multi and saved["listing"]==listing_hash:
                total+=saved["rows"]
                dropped+=saved["dropped"]
                dupe_count+=saved["duplicates"]
                counts.update(saved["counts"])
                for m,values in saved["parts"].items():
                    parts[m].update(values)
                for sym,v in saved["recent"].items():
                    recent[sym]=max(v,recent.get(sym,""))
                events.extend(saved["events"])
                continue
        pf=pq.ParquetFile(f)
        schema=pf.schema_arrow
        if schema.names!=list(need) or any(schema.field(k).type!=kind[v] for k,v in need.items()):
            cols=[k for k,t in need.items() if k not in schema.names or schema.field(k).type!=kind[t]]
            cols.extend(k for k in schema.names if k not in need)
            emit("FAIL","列与登记一致",reference,f.name+" 列或类型不符 "+(",".join(cols) or "列序"),field=",".join(cols))
            schema_ok=False
            continue
        extra=["ts_code"] if "E15" in rule["exceptions"] else []
        if "E19" in rule["exceptions"]:
            extra.extend(k for k in need if k=="pct_change" or ("amount" in k and need[k]!="str"))
        if "E21" in rule["exceptions"]:
            extra.append("exchange")
        if rule.get("zero_quote"):
            extra.extend(["exchange","vol","amount",rule["zero_quote"]["period"]])
        cols=list(dict.fromkeys(k for k in [*s["key"],date,axis,*bounds,*extra] if k))
        df=pf.read(columns=cols).to_pandas()
        part_counts=Counter()
        local_parts=defaultdict(Counter)
        local_recent={}
        local_dropped=0
        first_event=len(events)
        total+=len(df)
        repeated=df.duplicated(s["key"])
        dupe_count+=int(repeated.sum())
        if "主键不重复" in enabled and not multi and repeated.any():
            day=df.loc[repeated,date].iloc[0] if date else reference
            emit("FAIL","主键不重复",reference if pd.isna(day) else day,
                 f.name+f" 主键重复，多出 {int(repeated.sum())} 行",n=int(repeated.sum()))
        if "跨分区主键不重复" in enabled and not multi and s["date"] not in s["key"]:
            keys=set(df[s["key"]].itertuples(index=False,name=None))
            overlap=keys & seen_keys
            if overlap:
                emit("FAIL","跨分区主键不重复",reference,f.name+f" 跨分区主键重复 {len(overlap)} 个",n=len(overlap))
            seen_keys.update(keys)
        if "快照单文件与排序" in enabled and not df[s["key"]].sort_values(s["key"],kind="stable").index.equals(df.index):
            emit("FAIL","快照单文件与排序",reference,f.name+" 快照未按主键排序")
        if date and len(df):
            days=df[date].to_numpy(dtype=object,na_value=None)
            local_dropped=partition_facts(root,s,f,df,days,part_counts,emit,reference)
            if axis:
                if axis=="ts_code" and "E10" not in rule["exceptions"]:
                    temp=df[axis].str.rsplit(".",n=1).str[-1].map(RULES["suffix"])
                    for market,v in df.groupby(temp)[date]:
                        local_parts[market].update(v.dropna().value_counts().to_dict())
                else:
                    scope_rows(df,days,axis,local_parts,rule)
            elif rule["kind"]=="calendar":
                local_parts[rule["markets"][0]].update(part_counts)
            if tracking:
                key="ts_code" if "ts_code" in df else "exchange_id"
                for sym,v in df.groupby(key,dropna=True)[date].max().dropna().items():
                    local_recent[sym]=v
        ranges(df,date,bounds,emit,reference,rule,listings)
        dropped+=local_dropped
        counts.update(part_counts)
        for m,values in local_parts.items():
            parts[m].update(values)
        for sym,v in local_recent.items():
            recent[sym]=max(v,recent.get(sym,""))
        if reusable and not any(evt["period"]==reference and (evt["rule"]!="取值范围" or not date or dropped)
                                for evt in events[first_event:]):
            cache.put(k,"quality",dict(rows=len(df),dropped=local_dropped,duplicates=int(repeated.sum()),
                      counts=part_counts,parts=local_parts,recent=local_recent,multi=multi,
                      listing=listing_hash,events=events[first_event:]))
    if not schema_ok:
        return result(due)
    last=max(counts,default=None)
    if dropped:
        emit("WARN","分区日期",reference,f"缺少可分区日期 {dropped} 行，原值保留于 0000 分区",n=dropped)
    if s["missing"]:
        emit("WARN","列与登记一致",reference,"登记未返回 "+",".join(s["missing"]))
    if "板块成分核对" in enabled:
        directory=list((raw/"ths_index").glob("*.parquet"))
        if directory:
            idx=pd.concat([pd.read_parquet(f,columns=["ts_code","count"]) for f in directory])
            actual=pd.concat([pd.read_parquet(f,columns=["ts_code"]) for f in files]).groupby("ts_code").size()
            ref=idx.set_index("ts_code")["count"].dropna()
            empty=int(((ref>0)&~ref.index.isin(actual.index)).sum())
            common=ref.index.intersection(actual.index)
            changed=int((ref.loc[common]!=actual.loc[common]).sum())
            if empty or changed:
                emit("WARN","板块成分核对",reference,f"目录有成分但返回空的代码 {empty} 个，有行但数量与目录不同的代码 {changed} 个",n=empty+changed)
    if repeat:
        scope="跨取数单位" if repeat=="across_units" else "单一取数单位"
        emit("WARN","主键不重复",last,scope+"业务键重复，保留重数",n=dupe_count)
    elif multi and dupe_count:
        emit("OK","主键不重复",last,f"登记保留多重行 {dupe_count} 条，见 E06",n=dupe_count)
    if rule["kind"]=="snapshot" and "行数骤降" in enabled and end:
        snapshot_rows(cps,total,emit,reference)
    if "交易日齐全" in enabled or "期数连续" in enabled:
        continuity(s,rule,session,groups,counts,parts,end,meta,stamp,requested,windows,emit)
    if due and "最新日期不落后" in enabled:
        k=rule["kind"]
        observed=max(parts["week"],default=None) if k=="mixed" else last
        if observed and k in ("week","month","quarter","mixed"):
            freq="week" if k=="mixed" else k
            behind=period_key(observed,freq)<period_key(due,freq)
        else:
            behind=not observed or observed<due
        if behind:
            emit("WARN","最新日期不落后",due,f"末日 {observed or '无'} 早于期望 {due}，{meta['release']}")
    history=[d for d in session if end and d<=end]
    due_history=due_days(history,end,meta,stamp)
    if history:
        if s["start"]:
            due_history=[d for d in due_history if d>=s["start"]]
        prior=[]
        if "近十日校验" in enabled and due_history:
            spec=SimpleNamespace(api=api,name=api,dkey=date,core=rule["core"],lag=0,daily=True)
            prior.extend(check_by_day(raw,due_history,due_history[-1],spec))
        if "份额照抄" in enabled:
            prior.extend(check_fund_share(raw,history,history[-1]))
        for row in prior:
            if row["level"]!="OK":
                detail=row["detail"]
                days=detail.get("days",{})
                emit(row["level"],row["what"],",".join(days) or history[-1],
                     row["what"]+" "+str(detail)[:320],n=detail.get("rows"))
        if recent and due:
            stale=history[max(0,len(history)-1-LIMITS["stale_sessions"])]
            behind=[k for k,v in recent.items() if stale<=v<due]
            if behind:
                emit("FAIL" if set(RULES["critical_codes"]).intersection(behind) else "WARN","活跃代码末日",due,
                     f"{len(behind)} 个活跃代码或市场末日滞后 "+",".join(behind[:8]),n=len(behind))
    if not events:
        emit("OK","综合校验",last or reference,"所适用的校验均通过")
    return result(due)


def compact(api,result,details):
    """Keep individual findings for audit. Never lower a rule's worst severity."""
    groups=defaultdict(list)
    for issue in result["issues"]:
        if issue["rule"] in ("交易日齐全","期数连续","行数骤降","取值范围"):
            groups[issue["rule"]].append(issue)
    summaries={}
    for code,entries in groups.items():
        if len({i["period"] for i in entries})<2:
            continue
        # Small recent range reports retain their per-field context.
        if code=="取值范围" and len({i["period"] for i in entries})<=LIMITS["legacy_recent"]:
            continue
        bad=[i for i in entries if i["level"]!="OK"]
        ordered=sorted(bad or entries,key=lambda i:i["period"])
        first,last=ordered[0]["period"],ordered[-1]["period"]
        label=first if first==last else first+" 至 "+last
        level="FAIL" if any(i["level"]=="FAIL" for i in bad) else "WARN" if bad else "OK"
        sample="、".join(dict.fromkeys(i["period"] for i in ordered[:5]))
        notes=f"{code} {label} 共 {len(ordered)} 条，样例 {sample}。{ordered[0]['reason']}"
        if bad and len(entries)>len(bad):
            notes+=f"。另有 {len(entries)-len(bad)} 条通过或例外"
        policy=RULES["tables"][api]
        if code=="期数连续" and policy.get("last_verified") and bad:
            boundary=period_key(policy["last_verified"],policy["kind"])
            tail=sum(i["period"]>boundary for i in bad)
            if tail:
                notes+=f"。首批末期 {boundary} 之后缺 {tail} 期，未查到正式停更依据"
        details.setdefault(api,{})[code]=entries
        summaries[code]=dict(level=level,rule=code,period=label,reason=notes+"。明细见 check-details.json",
                             field=ordered[0]["field"] if len({x["field"] for x in ordered})==1 else "",
                             n=len(ordered))
    if not summaries:
        return result
    output=[]
    emitted=set()
    for i in result["issues"]:
        code=i["rule"]
        if code not in summaries:
            output.append(i)
        elif code not in emitted:
            output.append(summaries[code])
            emitted.add(code)
    reason="，".join(dict.fromkeys(i["reason"] for i in output if i["level"]!="OK"))
    if len(reason)>750:
        reason=reason[:750]+"… 见 checks.json"
    return dict(result,issues=output,reason=reason)


def check(root,end=None,*,logs=None,write=True,cache=None):
    log_root=logs or root
    markets=read_calendars(root)
    cal=markets.get("SSE",[])
    end=end or reference_date(log_root) or dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d")
    labels=table_labels(log_root)
    results={}
    details={}
    for api,s in SPECS.items():
        try:
            row=inspect_table(root,s,end,cal,markets=markets,labels=labels,logs=log_root,cache=cache)
            results[api]=compact(api,row,details)
        except Exception as err:
            reason="校验异常 "+type(err).__name__
            results[api]=dict(level="FAIL",reason=reason,issues=[dict(level="FAIL",rule="读取与校验",
                period=end,reason=reason,field="",n=None)])
    # S2：来源纯度、入库了的非 tushare 数据集、换源提醒（tushare 表的条目只在混入或换源时改）
    from .source_checks import finish
    pure=finish(root,results,end,cal,logs=log_root,cache=cache)
    if write:
        save(log_root/"_log/check-details.json",details)
        save(log_root/"_log/checks.json",results)
        # 校验时间单独记一条运行记录，checks.json 本身不带时间，换机器重跑可逐字比对。
        save(log_root/"_log/check-run.json",dict(utc=utc(),end=end,
             checks_sha256=sha(log_root/"_log/checks.json"),
             counts=dict(sorted(Counter(x["level"] for x in results.values()).items())),
             purity=pure))
    return results


def check_concurrent(root):
    """Read each table in place; fail closed if its published generation changes."""
    import hashlib
    import os
    import tempfile
    from .files import sha
    mf=root/"_manifest/manifest.parquet"
    if not mf.is_file() or mf.resolve()!=mf.absolute() or (root/"_log").resolve()!=root/"_log":
        raise RuntimeError("写入中，尚无可信清单")
    from sources import load as registry
    from .layout import folder
    from .source_checks import finish,ingested
    reg=registry(root=root)
    raw=mf.read_bytes()
    fingerprint=hashlib.sha256(raw).hexdigest()
    expected=defaultdict(dict)
    for r in pq.ParquetFile(pa.BufferReader(raw)).read().to_pylist():
        api=r["api"]
        f=root/r["path"]
        standby=r["path"].startswith("standby/")
        try:
            home=folder(root,api,standby)
        except ValueError:
            raise ValueError("清单路径不合法") from None
        if ("." not in api and not standby and api not in SPECS) or f.parent!=home or f.suffix!=".parquet" or f.resolve()!=f.absolute():
            raise ValueError("清单路径不合法")
        expected[(api,standby)][f]=r["sha256"]
    def verify(api,standby=False):
        key=(api,standby)
        files=set(folder(root,api,standby).glob("*.parquet"))
        if files!=set(expected[key]) or any(f.resolve()!=f.absolute() or sha(f)!=h for f,h in expected[key].items()):
            raise RuntimeError("清单版本变化，未发布混合校验 "+api)
    base=Path(os.environ.get("EAQS_DB_TMP") or tempfile.gettempdir())
    if not base.is_absolute() or base.resolve()!=base or base.is_relative_to(root):
        raise ValueError("并行校验目录须在数据根之外且不能重定向")
    base.mkdir(parents=True,exist_ok=True)
    deps=set(RULES["calendar"])|{"ths_index","stock_basic"}
    for a in deps:
        verify(a)
    end=reference_date(root) or dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d")
    markets=read_calendars(root)
    labels=table_labels(root)
    results={}
    details={}
    for api,s in SPECS.items():
        verify(api)
        row=inspect_table(root,s,end,markets.get("SSE",[]),markets=markets,labels=labels)
        results[api]=compact(api,row,details)
        verify(api)
    for a in deps:
        verify(a)
    # 非 tushare 数据集和备用源：校验前后都核对清单版本；纯度覆盖全部数据目录
    others=ingested(root,reg)
    for key in list(expected):
        verify(*key)
    pure=finish(root,results,end,markets.get("SSE",[]),reg=reg,datasets=others)
    for key in list(expected):
        verify(*key)
    if sha(mf)!=fingerprint:
        raise RuntimeError("清单版本变化，未发布混合校验")
    out=Path(tempfile.mkdtemp(dir=base,prefix="eaqs-check-"))/"checks-concurrent.json"
    save(out.with_name("check-details.json"),details)
    save(out,dict(manifest=fingerprint,end=end,tables=results,purity=pure))
    print(str(out))
    return results
