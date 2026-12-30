# Source: a-share-market-state 252990b8450fa9a14018f9edc149ed06a80e61a7 mstate/collect/store.py
"""Partitioned RawStore. Source time is retained for unchanged cells/rows."""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
from collections import Counter

import pandas as pd
pd.set_option("compute.use_numexpr", False)

from .files import save,parquet,sha,atomic,load
from .client import utc,Failure
from .coverage import Coverage,removal_mask,valid_unit

META=("_src","_fetched_utc")
REV_LOCK=threading.Lock()


def normalize(s, data, params, stamp):
    extra=set(data)-set(s["fields"])-set(META)
    if extra:
        raise Failure("未登记的返回字段 "+",".join(sorted(extra)))
    columns={}
    for k,t in s["types"].items():
        v=data[k].reset_index(drop=True) if k in data else pd.Series([None]*len(data),dtype=object)
        try:
            if t=="str":
                columns[k]=v.astype("string")
            else:
                y=pd.to_numeric(v,errors="raise")
                if (v.notna() & y.isna()).any():
                    raise ValueError("empty numeric")
                columns[k]=y.astype("Int64" if t=="int" else "float64")
        except (ValueError,TypeError,OverflowError) as exc:
            raise Failure("登记类型无法无损转换 "+s["api"]+"."+k+" "+t) from exc
    for key in s["extra"]:
        columns["_p_"+key]=pd.Series(params.get(key,pd.NA),index=range(len(data)),dtype="string")
    columns["_src"]=pd.Series("tushare/"+s["api"],index=range(len(data)),dtype="string")
    columns["_fetched_utc"]=(data["_fetched_utc"].reset_index(drop=True).astype("string")
                              if "_fetched_utc" in data else pd.Series(stamp,index=range(len(data)),dtype="string"))
    return pd.DataFrame(columns)


def partition_date(s):
    # Listing and incorporation dates describe members, not observation times.
    return None if s["mode"]=="snapshot" else s["date"]


def sort_keys(s):
    return list(dict.fromkeys(k for k in [partition_date(s),*s["key"]] if k))


def require_layout(root,s):
    if (root/"_log/snapshot-migration/pending.json").exists():
        raise Failure("快照迁移未结束，请先运行 migrate-snapshots")
    if s["mode"]=="snapshot":
        target=file_for(root,s,"")
        if any(f!=target for f in target.parent.glob("*.parquet")):
            raise Failure(s["api"]+" 仍为旧分区，请先运行 migrate-snapshots")


def bucket(s,x):
    if not partition_date(s):
        return pd.Series("",index=x.index)
    n=6 if s["month"] else 4
    y=x[s["date"]].astype("string").str.replace("-","",regex=False).str[:n]
    return y.where(y.str.fullmatch(r"\d{"+str(n)+"}",na=False),"0"*n)


def partition(s,x):
    return {k:df.reset_index(drop=True) for k,df in x.groupby(bucket(s,x),sort=True)}


def file_for(root,s,k):
    api=s["api"]
    return root/"raw"/"tushare"/api/(api+("_"+k if k else "")+".parquet")


def _values(df):
    return [x for x in df.columns if x not in META]


def _dict(row):
    return json.dumps({k:None if pd.isna(v) else str(v) for k,v in row.items()},ensure_ascii=False,sort_keys=True)


def reconcile(s,old,new,covered=None,metrics=None):
    metrics={} if metrics is None else metrics
    metrics.update(added=0,withdrawn=0,timestamp_rows=0)
    old=old.reset_index(drop=True)
    new=new.reset_index(drop=True)
    allowed=removal_mask(s,old,new,covered)
    key=s["key"]
    fields=_values(new)
    changes=[]
    stamp=utc()
    def record(kind,ident,name,before,after):
        changes.append(dict(api=s["api"],utc=stamp,kind=kind,key=ident,field=name,old=before,new=after))
    def withdraw(n,ident):
        metrics["withdrawn"]+=1
        record("removed",ident,"*",_dict(old.iloc[n]),None)
    if old.empty:
        metrics["added"]=len(new)
        return new,changes
    if s["multi"]:
        # Cancel exactly one occurrence at a time; retain provenance of matches.
        def identities(frame):
            return [_dict(dict(zip(fields,r))) for r in frame[fields].itertuples(index=False,name=None)]
        left,right=identities(old),identities(new)
        remaining=Counter(right)
        removed=[]
        for n,ident in enumerate(left):
            if remaining[ident]:
                remaining[ident]-=1
            elif allowed.iloc[n]:
                removed.append(n)
                withdraw(n,ident)
        additions=[]
        dates=set(old[s["date"]].dropna()) if partition_date(s) else set()
        for n,ident in enumerate(right):
            if remaining[ident]:
                remaining[ident]-=1
                additions.append(n)
                if not partition_date(s) or new.at[n,s["date"]] in dates:
                    record("added",ident,"*",None,ident)
        metrics["added"]=len(additions)
        return pd.concat([old.drop(index=removed),new.iloc[additions]],ignore_index=True),changes
    if new.empty and not allowed.any():
        return old,changes    # Null keys match only the same typed null, never a sentinel or a zero.
    join=old[key].reset_index(names="oi").merge(new[key].reset_index(names="ni"),
         how="outer",on=key,validate="one_to_one",sort=False)
    both=join.dropna(subset=["oi","ni"])
    i=both.oi.astype(int).to_numpy()
    j=both.ni.astype(int).to_numpy()
    replaced=set()
    timestamps=set()
    for col in fields:
        if col in key:
            continue
        a=old[col].iloc[i].reset_index(drop=True)
        b=new[col].iloc[j].reset_index(drop=True)
        same=(a.eq(b).fillna(False)|(a.isna()&b.isna()))
        for idx in same.index[~same]:
            replaced.add(idx)
            if col in s.get("timestamps",()):
                timestamps.add(idx)
                continue
            record("changed",_dict(old.iloc[i[idx]][key]),col,
                   None if pd.isna(a[idx]) else str(a[idx]),None if pd.isna(b[idx]) else str(b[idx]))
    idx=sorted(replaced)
    added=join.loc[join.oi.isna(),"ni"].astype(int).tolist()
    metrics.update(added=len(added),timestamp_rows=len(timestamps))
    removed=[n for n in join.loc[join.ni.isna(),"oi"].astype(int) if allowed.iloc[n]]
    for n in removed:
        withdraw(n,_dict(old.loc[n,key]))
    keep=old.drop(index=list(i[idx])+removed)
    return pd.concat([keep,new.iloc[list(j[idx])+added]],ignore_index=True),changes


def verified_repeat(receipts):
    """Only a committed, nonempty source shard can establish new multiplicity."""
    from .stage import unit_id
    for cp in receipts:
        key=cp.get("non_unique_unit")
        unit=cp.get("units",{}).get(key,{})
        if (cp.get("state")=="done" and cp.get("multi") and key and
                unit.get("state")=="merged" and unit.get("rows",0)>1 and
                unit.get("sha") and unit_id(unit["params"])==key):
            return key
    return None


def dedupe(s,x):
    key=s["key"]
    if s["multi"] or not x.duplicated(key).any():
        return x,x.iloc[:0]
    data=x.sort_values("_fetched_utc",kind="stable")
    distinct=data.drop_duplicates(_values(data),keep="last")
    conflicts=distinct[distinct.duplicated(key,keep=False)]
    return distinct.drop_duplicates(key,keep="last"),conflicts


def _complete_partition(root,target,receipt,info):
    """Finish a prepared publication exactly once after a process interruption."""
    prepared=receipt.with_suffix(".parquet")
    current=sha(target) if target.exists() else None
    if current!=info["after"]:
        if current!=info["before"] or not prepared.is_file() or sha(prepared)!=info["after"]:
            raise Failure("分区发布中断后发现其他版本，保留现场")
        target.parent.mkdir(parents=True,exist_ok=True)
        if target.absolute()!=target.resolve():
            raise Failure("分区重定向")
        os.replace(prepared,target)
    if info["changes"]:
        append_revisions(root,info["changes"],receipt.relative_to(root).as_posix())
    return info["stats"]


def publish(root,s,df,*,update=False,covered=None,include=(),receipt=None):
    require_layout(root,s)
    if s["mode"]=="snapshot" and any(include):
        raise Failure("快照不可按属性日期分区")
    pieces=partition(s,df)
    stats=dict(rows=0,files=0,dedup=0,conflicts=0,revisions=0,added=0,withdrawn=0,timestamp_rows=0,changed=0)
    order=sort_keys(s)
    for k in sorted(set(pieces)|set(include)):
        f=file_for(root,s,k)
        if receipt and receipt.exists():
            return _complete_partition(root,f,receipt,load(receipt))
        part=pieces.get(k,df.iloc[:0])
        clean,conflicts=dedupe(s,part)
        stats["dedup"]+=len(part)-len(clean)
        if len(conflicts):
            dest=root/"_log"/"conflicts"/(s["api"]+".parquet")
            previous=pd.read_parquet(dest) if dest.exists() else conflicts.iloc[:0]
            parquet(dest,pd.concat([previous,conflicts],ignore_index=True).drop_duplicates())
            stats["conflicts"]+=len(conflicts)
        revisions=[]
        if update and f.exists():
            old=pd.read_parquet(f)
            # DB-1 stored opt_vol_org.rank_no as text. Convert only canonical
            # integers, before joining on that key. Retain provenance unchanged.
            retyped=s["api"]=="opt_vol_org" and str(old.rank_no.dtype)!="Int64"
            if retyped:
                text=old.rank_no.astype("string")
                try:
                    numeric=text.astype("Int64")
                except (TypeError,ValueError,OverflowError) as err:
                    raise Failure("旧 rank_no 无法无损转换为整数") from err
                if not numeric.astype("string").equals(text):
                    raise Failure("旧 rank_no 数值往返不一致")
                old["rank_no"]=numeric
            metrics={}
            clean,revisions=reconcile(s,old,clean,covered,metrics)
            for name,value in metrics.items():
                stats[name]+=value
            # After a full cell/multiset comparison no delta means there is
            # nothing to republish. Added keys alone must still be written.
            if not retyped and not revisions and not metrics["timestamp_rows"] and len(clean)==len(old):
                stats["rows"]+=len(old)
                stats["files"]+=1
                continue
        elif update:
            stats["added"]+=len(clean)
        out=clean.sort_values(order,kind="stable",na_position="last").reset_index(drop=True)
        if not s["multi"] and out.duplicated(s["key"]).any():
            raise Failure("分区主键不唯一")
        if f.exists():
            bk=root/"_log"/"backup"/s["api"]/(f.stem+"_"+sha(f)+".parquet")
            if not bk.exists():
                with atomic(bk) as tmp:
                    shutil.copyfile(f,tmp)
        stats["revisions"]+=len(revisions)
        stats["changed"]+=sum(c["kind"]=="changed" for c in revisions)
        stats["rows"]+=len(out)
        stats["files"]+=1
        if receipt:
            prepared=receipt.with_suffix(".parquet")
            parquet(prepared,out)
            info=dict(before=sha(f) if f.exists() else None,after=sha(prepared),changes=revisions,stats=stats)
            save(receipt,info)
            return _complete_partition(root,f,receipt,info)
        append_revisions(root,revisions)
        parquet(f,out)
    return stats


def append_revisions(root,changes,batch=None):
    if not changes:
        return
    with REV_LOCK:
        path=root/"_log"/"revisions.parquet"
        hist=pd.read_parquet(path) if path.exists() else pd.DataFrame()
        if batch:
            if "batch" in hist and hist.batch.eq(batch).any():
                return
            changes=[dict(row,batch=batch) for row in changes]
        parquet(path,pd.concat([hist,pd.DataFrame(changes)],ignore_index=True))


def full_snapshot(root,s,df,update):
    """A revised attribute such as found_date can move a key across files."""
    api=s["api"]
    files=sorted((root/"raw/tushare"/api).glob("*.parquet")) if update else []
    include=[f.stem[len(api)+1:] for f in files]
    clean,conflicts=dedupe(s,df)
    if not conflicts.empty:
        target=root/"_log/conflicts"/(api+".parquet")
        old=pd.read_parquet(target) if target.exists() else conflicts.iloc[:0]
        parquet(target,pd.concat([old,conflicts],ignore_index=True).drop_duplicates())
    dropped=len(df)-len(clean)
    revisions=[]
    if files:
        old=pd.concat([pd.read_parquet(f) for f in files],ignore_index=True)
        old,prior=dedupe(s,old)
        if len(prior):
            raise Failure("旧分区有冲突，须先核对")
        clean,revisions=reconcile(s,old,clean,None)
        append_revisions(root,revisions)
    result=publish(root,s,clean,include=include)
    result.update(revisions=len(revisions),dedup=dropped,conflicts=len(conflicts))
    return result


def commit(root,s,state,tag="backfill",covered=None):
    """Partition a complete set, limiting the working set to one output file."""
    api=s["api"]
    folder=root/"_parts"/"tushare"/api/tag
    check=root/"_log"/tag/(api+".json")
    update=tag!="backfill" or (root/"_log"/"imports"/(api+".json")).exists()
    by_key={}
    source_count=0
    windows=[]
    if tag!="backfill" and (state["state"]!="staged" or len(state["units"])!=state["total"] or
                             any(r["state"] not in ("ready","empty") for r in state["units"].values())):
        raise Failure("窗口取数未完成，禁止发布")
    if tag!="backfill":
        # A hard stop can leave an atomic writer's temporary file. Only discard
        # our own UUID-named fragments for this publication under the writer lock.
        publish_dir=folder/"publish"
        for temp in publish_dir.glob(".*.tmp"):
            if (re.fullmatch(r"\.(?:[0-9]{4,8}|snapshot)\.(?:parquet|json)\.[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15}\.tmp",temp.name)
                    and temp.is_file() and temp.resolve()==temp.absolute()):
                temp.unlink()
    originals=[]
    buffered=0
    def read_part(obj):
        return obj if isinstance(obj,pd.DataFrame) else pd.read_parquet(obj)
    # Compute partition membership before committing any files.
    for k,rec in state["units"].items():
        if rec["state"]!="ready":
            continue
        src=folder/(k+".parquet")
        if sha(src)!=rec["sha"]:
            raise Failure("分片摘要不符")
        df=pd.read_parquet(src)
        if len(df)!=rec["rows"]:
            raise Failure("分片行数不符")
        if list(df)==s["fields"] and df.attrs.get("unit")==k and df.attrs.get("stamp"):
            # stage already normalized this exact, hash-verified typed shard.
            piece=df.copy(deep=False)
            for name in s["extra"]:
                piece["_p_"+name]=pd.Series(rec["params"].get(name,pd.NA),index=piece.index,dtype="string")
            piece["_src"]=pd.Series("tushare/"+api,index=piece.index,dtype="string")
            piece["_fetched_utc"]=pd.Series(df.attrs["stamp"],index=piece.index,dtype="string")
            piece.attrs.clear()
        else:
            piece=normalize(s,df,rec["params"],df.attrs.get("stamp",rec["utc"]))
        if not s["multi"] and piece.duplicated(s["key"]).any():
            s=dict(s,multi=True)
            state["non_unique_unit"]=k
        if tag!="backfill" and valid_unit(s,piece,rec["params"]):
            windows.append(rec["params"])
        source_count+=len(df)
        originals.append(src)
        parts=partition(s,piece)
        for label,part in parts.items():
            # Durable shards remain available until publication. Avoid a second
            # full write/read cycle for small daily deltas. Spill larger batches.
            size=part.memory_usage(index=True,deep=True).sum()
            if buffered+size<=32_000_000:
                by_key.setdefault(label,[]).append(part)
                buffered+=size
            else:
                dest=folder/"sorted"/label/(k+".parquet")
                parquet(dest,part)
                by_key.setdefault(label,[]).append(dest)
    counts=Counter()
    allocated=0
    movable=partition_date(s) and s["date"] not in s["key"]
    if s["mode"]=="snapshot" and not source_count and file_for(root,s,"").exists():
        raise Failure("快照全部为空，保留旧表并请求核对")
    if tag!="backfill":
        empty=sum(r["state"]=="empty" for r in state["units"].values())
        state["empty_units"]=empty
        state["warnings"]=[]
        if empty:
            state["warnings"].append(f"{empty} 个空单位保留原行")
        if s["mode"]=="snapshot" and empty and file_for(root,s,"").exists():
            # A missing member group cannot justify removing an older member.
            s=dict(s,retain_unseen=True)
        if partition_date(s):
            covered=Coverage(s,windows)
            unverified=len(state["units"])-empty-len(windows)
            if unverified:
                state["warnings"].append(f"{unverified} 个单位未核实筛选口径，不撤行")
            for f in (root/"raw/tushare"/api).glob("*.parquet"):
                key=f.stem[len(api)+1:]
                if covered.includes(key):
                    by_key.setdefault(key,[])
    if movable:
        pieces=[read_part(f) for group in by_key.values() for f in group]
        if pieces:
            snapshot=pd.concat(pieces,ignore_index=True)
            allocated=len(snapshot)
            counts.update(full_snapshot(root,s,snapshot,update))
    for label,paths in ([] if movable else sorted(by_key.items())):
        df=(pd.concat([read_part(x) for x in paths],ignore_index=True)
            if paths else normalize(s,pd.DataFrame(),{},utc()))
        allocated+=len(df)
        if s["mode"]=="snapshot" and not s["multi"] and df.duplicated(s["key"]).any():
            s=dict(s,multi=True)
            state["non_unique_unit"]="across_units"
        receipt=folder/"publish"/(label+".json" if label else "snapshot.json") if tag!="backfill" else None
        counts.update(publish(root,s,df,update=update,covered=covered,include=[label],receipt=receipt))
    if allocated!=source_count or (not update and counts["rows"]+counts["dedup"]!=source_count):
        raise Failure("分片及分区总行数不符")
    for rec in state["units"].values():
        if rec["state"]=="ready":
            rec["state"]="merged"
    state.update(state="done",finished_utc=utc(),stats=dict(counts),source_rows=source_count,
                 multi=s["multi"],detail="")
    state["published"]=sorted(f.name for f in (root/"raw/tushare"/api).glob("*.parquet"))
    if tag!="backfill" and s["mode"]=="snapshot" and state.get("non_unique_unit"):
        # A key that first repeats on an update must also be treated as a
        # multiset by checks and subsequent runs, even if the next batch is unique.
        baseline=root/"_log/backfill"/(api+".json")
        prior=load(baseline)
        if prior and not prior.get("multi"):
            save(baseline,dict(prior,multi=True,non_unique_unit=state["non_unique_unit"],
                               multi_since=tag))
    save(check,state)
    if tag!="backfill":
        for receipt in (folder/"publish").glob("*.json"):
            receipt.unlink()
    for src in originals+[p for group in by_key.values() for p in group if not isinstance(p,pd.DataFrame)]:
        src.unlink(missing_ok=True)
    return state
