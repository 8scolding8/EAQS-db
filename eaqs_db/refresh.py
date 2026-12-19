"""Reuse content-addressed file summaries; re-evaluate calendar decisions every time."""
import datetime as dt
import hashlib
from pathlib import Path
import time
from .files import load,save,sha
from .overview import manifest
from .checks import check
from .dictionary import build


class Cache:
    def __init__(self,root,end):
        from sources.base import LOCAL,REGISTRY
        self.target=root/"_log/file-facts.json"
        folder=Path(__file__).parent
        # 登记表（含数据根里的本机登记表）和来源校验改了也要全部重算（S2）
        local=[root/LOCAL] if (root/LOCAL).is_file() else []
        version=hashlib.sha256("".join(sha(f) for f in
            [*(folder/f for f in ("contracts.json","quality.json","checks.py","dictionary.py","periods.py",
             "market_sessions.csv","source_checks.py","layout.py")),REGISTRY,*local]).encode()).hexdigest()
        week=dt.date.fromisoformat(end).strftime("%G%V")
        prev=load(self.target,{})
        self.full=prev.get("week")!=week or prev.get("version")!=version
        self.previous={} if self.full else prev.get("files",{})
        self.data=dict(version=version,week=week,files={})
        self.hits={"catalog":0,"quality":0,"purity":0}

    def bind(self,rows):
        for r in rows:
            sig=[r[k] for k in ("bytes","sha256")]
            self.data["files"][r["path"]]={"signature":sig}

    def get(self,path,kind):
        old=self.previous.get(path,{})
        cur=self.data["files"][path]
        if old.get("signature")==cur["signature"] and kind in old:
            self.hits[kind]+=1
            cur[kind]=old[kind]
            return cur[kind]

    def put(self,path,kind,value):
        self.data["files"][path][kind]=value


def refresh(root,end,phases):
    t=time.monotonic()
    cache=Cache(root,end)
    rows=manifest(root,reuse=not cache.full)
    cache.bind(rows)
    phases["manifest"]=dict(sec=round(time.monotonic()-t,4),calls=0,full=cache.full,files=len(rows))
    t=time.monotonic()
    build(root,cache)
    phases["catalog"]=dict(sec=round(time.monotonic()-t,4),calls=0,reused=cache.hits["catalog"])
    t=time.monotonic()
    results=check(root,end,cache=cache)
    save(cache.target,cache.data)
    phases["check"]=dict(sec=round(time.monotonic()-t,4),calls=0,reused=cache.hits["quality"])
    return results
