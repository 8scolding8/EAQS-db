"""One durable checkpoint per complete query unit, empty response or error."""
import json
import hashlib
import time

import pandas as pd
pd.set_option("compute.use_numexpr",False)
from . import paths
from .files import save,load,parquet,sha,disk
from .client import fetch,Failure,utc


def unit_id(params):
    return hashlib.sha256(json.dumps(params,sort_keys=True,separators=(",",":")).encode()).hexdigest()[:24]


def stage(root,s,plan,call,*,retry=False,deadline=None,stop=None,tag="backfill"):
    api=s["api"]
    folder=root/"_parts"/"tushare"/api/tag
    f=root/"_log"/tag/(api+".json")
    state=load(f,dict(api=api,units={},state="pending",started_utc=utc(),secs=0.0))
    rows=state["units"]
    count=len(plan)
    if len({unit_id(p) for p in plan})!=count:
        raise ValueError("重复取数单位")
    # Large code directories used to reserialize the entire checkpoint on
    # every request. Keep a short append journal between atomic snapshots.
    journal=f.with_suffix(".pending.jsonl")
    if journal.exists():
        with journal.open("rb+") as h:
            while True:
                pos=h.tell()
                line=h.readline()
                if not line:
                    break
                if not line.endswith(b"\n"):
                    h.truncate(pos)  # Only a torn final record can be discarded.
                    break
                key,entry=json.loads(line)
                if unit_id(entry["params"])!=key:
                    raise Failure("分片记录签名不符")
                rows[key]=entry
    retired=set(rows)-{unit_id(p) for p in plan}
    if retired and api=="cyq_chips":
        from .catalog import stock_intervals,outside_listing
        intervals=stock_intervals(root)
        for key in sorted(retired):
            rec=rows[key]
            absent=(rec["state"]=="empty" or
                    (rec["state"]=="failed" and rec.get("kind")=="error" and
                     "指定数据不存在" in rec.get("detail","")))
            if not absent or rec.get("rows") or not outside_listing(rec["params"],intervals):
                raise Failure("未证明旧单位在上市期外，保留原检查点")
            state.setdefault("outside_listing",{})[key]=rows.pop(key)
    elif retired:
        raise Failure("检查点与本次取数范围不符")
    state.update(total=count,detail="",state="running")
    start=time.monotonic()
    old=state["secs"]
    def checkpoint():
        state["secs"]=round(old+time.monotonic()-start,4)
        state["updated_utc"]=utc()
        save(f,state)
        if journal.exists():
            journal.unlink()
    checkpoint()
    for params in plan:
        k=unit_id(params)
        item=rows.get(k,{})
        path=folder/(k+".parquet")
        if item.get("state") in ("empty","merged"):
            continue
        if item.get("state")=="ready" and path.is_file() and sha(path)==item["sha"]:
            continue
        if retry and item.get("state")!="failed":
            continue
        if deadline and time.monotonic()>=deadline or stop and stop.is_set():
            state["state"]="paused"
            break
        if disk(root)<paths.stop_bytes():
            state.update(state="paused",detail=f"磁盘可用空间低于 {paths.stop_gb():g} GB")
            if stop:stop.set()
            break
        n0=getattr(call,"count",0)
        t=time.monotonic()
        item=dict(params=params,utc=utc(),rows=0)
        try:
            # Recover an orphan written immediately before an interrupted checkpoint.
            if path.exists():
                frame=pd.read_parquet(path)
                if frame.attrs.get("unit")!=k:
                    raise Failure("分片签名不符，保留原件")
            else:
                frame=fetch(s,params,call)
                if len(frame):
                    from .store import normalize
                    stamp=frame.attrs.get("utc",utc())
                    frame=normalize(s,frame,params,stamp)[s["fields"]]
                    frame.attrs.update(unit=k,params=params,stamp=stamp)
                    parquet(path,frame)
            if len(frame):
                item.update(state="ready",sha=sha(path),rows=len(frame),bytes=path.stat().st_size)
            else:
                item["state"]="empty"
        except Failure as ex:
            item.update(state="failed",detail=str(ex),kind=ex.kind)
            state["detail"]=str(ex)
            if ex.kind in ("quota","budget","denied","disk","minute","network"):
                state["state"]="failed"
                if stop and ex.kind in ("disk","budget"):
                    stop.set()
        except Exception as ex:
            item.update(state="failed",detail=type(ex).__name__,kind="local")
            state.update(state="failed",detail=type(ex).__name__)
            rows[k]=item
            checkpoint()
            raise
        item.update(sec=round(time.monotonic()-t,4),calls=getattr(call,"count",0)-n0)
        rows[k]=item
        if count>256 and len(rows)%256 and state["state"]!="failed":
            with journal.open("ab") as h:
                h.write((json.dumps([k,item],ensure_ascii=False,separators=(",",":"))+"\n").encode())
        else:
            checkpoint()
        if state["state"]=="failed":
            break
    else:
        valid=[rows.get(unit_id(p),{}).get("state") for p in plan]
        state["state"]=("failed" if "failed" in valid else "paused" if None in valid else "staged")
        if not state["detail"]:
            state["detail"]=next((x.get("detail","") for x in rows.values() if x["state"]=="failed"),"")
    checkpoint()
    return state
