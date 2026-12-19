# Source: a-share-market-state 252990b8450fa9a14018f9edc149ed06a80e61a7 mstate/collect/client.py
"""tushare HTTP 客户端（沿用 _jobs/20261214-01-p2-fetch/p2_fetch.py 的做法）。

- 只连 https://api.tushare.pro；不用 tushare 包。
- token：先看环境变量 TUSHARE_TOKEN，没有再从 --token-file 读（文件里恰好一个 ≥32 位字母数字串）。只放内存，不写盘、不打印；repr 不带 token。
- 每次调用追加一行到 <日志目录>/calls.jsonl：UTC 时间、接口、参数、返回码、原文信息、行数、has_more、耗时（不含 token）。
- 限频：「每分钟 / 频率超限」等 61 秒重试；「每小时 / 每天 / 总量」或无权限就停用该接口并记下原文。网络错误退避重试。
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import time
from pathlib import Path

import hashlib
import sqlite3
import shutil
import threading
import requests
import pandas as pd
pd.set_option("compute.use_numexpr", False)

from . import paths

URL = "https://api.tushare.pro"


def utc() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds")


def read_token(token_file: str | os.PathLike | None) -> str:
    t = os.environ.get("TUSHARE_TOKEN", "").strip()
    if t:
        return t
    if not token_file:
        raise SystemExit("没有 tushare token：放进 secrets/tushare_token.txt（或 config 的 tushare.token_file），"
                         "或设环境变量 TUSHARE_TOKEN，或用 --token-file 指向放 token 的文件")
    txt = Path(token_file).read_text("utf-8-sig", errors="ignore")
    c = sorted(set(re.findall(r"(?<![0-9A-Za-z])[0-9A-Za-z]{32,}(?![0-9A-Za-z])", txt)))
    if len(c) != 1:
        raise SystemExit(f"token 文件里应恰好有 1 个 token 样的字符串，找到 {len(c)} 个")
    return c[0]


HEAVY = {"dc_member","etf_sh_cons","etf_sz_cons","index_weight","cyq_chips"}


class Failure(RuntimeError):
    def __init__(self, message, kind="data"):
        super().__init__(message)
        self.kind = kind


def classify(code, msg):
    if code == 0:
        return "ok"
    if re.search(r"小时|每天|每日|每周|每月|/天|/日|/小时|总量|当天|日上限",msg):
        return "quota"
    if re.search("分钟|频率|访问频繁|限频",msg) or code==429:
        return "minute"
    if re.search("权限|积分不足|未开通|token",msg,re.I):
        return "denied"
    return "network" if code<0 else "error"


def rate(s):
    caps = [int(n) for n in re.findall(r"\d+",s["minute_doc"])]
    return max(1,min(300,int(min(caps)*.8) if caps else int(s["rate"])))


def ramp(elapsed):
    return 2 if elapsed<600 else 4 if elapsed<1200 else 8


class Budget:
    """Durable pre-dispatch reservations. Independent of the raw data store."""
    def __init__(self, path, cap=None, heavy=None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True,exist_ok=True)
        self.cap, self.heavy = cap, heavy
        self.mu = threading.Lock()
        self.db = sqlite3.connect(self.path, timeout=30, check_same_thread=False, isolation_level=None)
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS sent(n INTEGER PRIMARY KEY, api TEXT, ts REAL, owner INTEGER,
          status TEXT, conc INTEGER, speed INTEGER);
        CREATE INDEX IF NOT EXISTS sent_ts ON sent(ts);
        CREATE INDEX IF NOT EXISTS sent_api ON sent(api,ts);
        CREATE INDEX IF NOT EXISTS sent_status ON sent(status);
        CREATE TABLE IF NOT EXISTS stopped(api TEXT PRIMARY KEY, until REAL, reason TEXT);
        """)
        self.started = time.time()
        self.level = 2
        self.last_change = self.started
        # Carry the clean ramp across an immediately resumed bounded run.
        if cap and self.db.execute("select count(*) from sent").fetchone()[0]:
            newest=self.db.execute("select max(ts) from sent").fetchone()[0]
            last_limit=self.db.execute("select max(ts) from sent where status in ('minute','quota')").fetchone()[0]
            if 0<=self.started-newest<60 and not last_limit:
                recent=[r[0] for r in self.db.execute("select ts from sent where ts>=? order by ts desc",(self.started-1260,))]
                for ts in recent:
                    if self.last_change-ts>=60:
                        break
                    self.last_change=ts
        self.slow = {}
        self.dead = {}
        with self.mu:
            import psutil
            for (pid,) in self.db.execute("select distinct owner from sent where status='busy'").fetchall():
                if not psutil.pid_exists(pid):
                    self.db.execute("update sent set status='interrupted' where owner=? and status='busy'",(pid,))

    def start_update(self):
        # Start short jobs with parallel interfaces, keeping per-interface
        # serialization and both rolling quota checks in _try.
        with self.mu:
            self.level=8
            self.last_change=time.time()

    def concurrency(self):
        return min(8, self.level * (2**max(0,min(3,int((time.time()-self.last_change)//600)))))

    def _try(self,s):
        db=self.db
        api=s["api"]
        now=time.time()
        if api in self.dead:
            raise Failure(self.dead[api],"quota")
        until=db.execute("select until,reason from stopped where api=?",(api,)).fetchone()
        if until and now<until[0]:
            if until[0]-now>65:
                raise Failure(until[1],"quota")
            return until[0]-now
        n=db.execute("select ifnull(max(n),0) from sent").fetchone()[0]
        if self.cap and n>=self.cap:
            raise Failure("调用总闸已到","budget")
        if self.heavy and api in HEAVY:
            if db.execute("select count(*) from sent where api=?",(api,)).fetchone()[0]>=self.heavy:
                raise Failure("重表试验调用上限","budget")
        busy=[t[0] for t in db.execute("select api from sent where status='busy'")]
        if api in busy or len(busy)>=self.concurrency():
            return .1
        speed=max(1,rate(s)//(2**self.slow.get(api,0)))
        for stmt, args, limit in [
            ("select count(*),min(ts) from sent where ts>?",(now-60.1,),600),
            ("select count(*),min(ts) from sent where api=? and ts>?",(api,now-60.1),speed)]:
            k,first=db.execute(stmt,args).fetchone()
            if k>=limit:
                return max(.025,first+60.11-now)
        last=db.execute("select max(ts) from sent where api=?",(api,)).fetchone()[0]
        if last and (wait:=last+60.01/speed-now)>0:
            return wait
        if shutil.disk_usage(self.path.parent).free<paths.stop_bytes():
            raise Failure(f"磁盘可用空间低于 {paths.stop_gb():g} GB","disk")
        db.execute("insert into sent values(?,?,?,?,?,?,?)",
                   (n+1,api,now,os.getpid(),"busy",len(busy)+1,speed))
        return (n+1,len(busy)+1,speed)

    def reserve(self,s):
        while True:
            with self.mu:
                self.db.execute("BEGIN IMMEDIATE")
                try:
                    val=self._try(s)
                    self.db.commit()
                except BaseException:
                    self.db.rollback()
                    raise
            if isinstance(val,tuple):
                return val
            time.sleep(min(val,2))

    def finish(self, n, api, status, msg):
        with self.mu:
            if status=="minute":
                self.slow[api]=self.slow.get(api,0)+1
                self.level=max(1,self.concurrency()//2)
                self.last_change=time.time()
                self.db.execute("insert or replace into stopped values(?,?,?)",(api,time.time()+61,msg))
            if status in ("quota","denied"):
                self.dead[api]=msg
                if status=="quota":
                    until=time.time()+ (3600 if "小时" in msg else 86400)
                    self.db.execute("insert or replace into stopped values(?,?,?)",(api,until,msg))
            if status not in ("ok","minute") and re.search("账号|账户|用户总|总频率",msg):
                self.level=max(1,self.concurrency()//2)
                self.last_change=time.time()
            self.db.execute("update sent set status=? where n=?",(status,n))

    def close(self):
        self.db.close()


class TS:
    def __init__(self, token, logdir, budget, label="backfill"):
        self._token=token
        self.logdir=Path(logdir)
        self.logdir.mkdir(parents=True,exist_ok=True)
        self.budget=budget
        self.label=label
        self.local=threading.local()
        self.count=0
        self.mu=threading.Lock()

    def __repr__(self):
        return "TS(https://api.tushare.pro)"

    def __call__(self, s, params):
        api=s["api"]
        if not re.fullmatch("[a-z0-9_]+",api) or any(
                not re.fullmatch("[a-z0-9_]+",k) or re.search("token|auth|secret|url|path",k) or
                not re.fullmatch(r"[\w .,+:/-]{1,150}",str(v)) for k,v in params.items()):
            raise Failure("未允许的参数")
        if self._token in json.dumps(params):
            raise Failure("拒绝敏感参数")
        if not hasattr(self.local,"http"):
            self.local.http=requests.Session()
            self.local.http.trust_env=False
        fields=s["fields"]
        for attempt in range(3):
            n,conc,speed=self.budget.reserve(s)
            self.local.calls=getattr(self.local,"calls",0)+1
            start=time.monotonic()
            stamp=utc()
            code, msg, data, http = -1,"",{},0
            try:
                with self.local.http.post(URL,json={"api_name":api,"token":self._token,"params":params,
                                            "fields":",".join(fields)},timeout=(10,55),allow_redirects=False) as r:
                    http=r.status_code
                    if http!=200:
                        code=429 if http==429 else -1
                        msg="HTTP "+str(http)
                    elif self._token.encode() in r.content:
                        code,msg=-2,"响应含敏感内容，拒绝保存"
                    else:
                        obj=r.json()
                        code=int(obj["code"])
                        msg=str(obj.get("msg") or "")
                        data=(obj.get("data") or {}) if not code else {}
                        if not isinstance(data,dict):
                            raise ValueError("bad data")
                        if self._token in json.dumps(data,ensure_ascii=False):
                            data,code,msg={},-2,"响应含敏感内容，拒绝保存"
            except (requests.RequestException,ValueError,KeyError,TypeError,AttributeError) as ex:
                code,msg,data=-1,type(ex).__name__,{}
            msg=re.sub(r"https?://\S+|[0-9A-Za-z]{32,}","[redacted]",msg.replace(self._token,"[redacted]"))
            state=classify(code,msg)
            cols=data.get("fields") or []
            items=data.get("items") or []
            more=data.get("has_more")
            rec=dict(n=n,utc=stamp,api=api,params=params,code=code,msg=msg,rows=len(items),
                     has_more=more,sec=round(time.monotonic()-start,5),status=state,url=URL,
                     phase=self.label,concurrent=conc,per_min=speed,http=http,
                     missing=[x for x in fields if x not in cols] if items else [],
                     extra=[x for x in cols if x not in fields])
            try:
                with self.mu:
                    self.count+=1
                    with (self.logdir/(stamp[:10].replace("-","")+".jsonl")).open("a",encoding="utf-8") as h:
                        h.write(json.dumps(rec,ensure_ascii=False,separators=(",",":"))+"\n")
            finally:
                self.budget.finish(n,api,state,msg)
            if code==0:
                if len(set(cols))!=len(cols) or any(len(v)!=len(cols) for v in items):
                    raise Failure("返回字段重复或行宽不一致")
                if rec["extra"] or set(rec["missing"])-set(s["missing"]):
                    raise Failure("返回列不符 "+str(rec["missing"]+rec["extra"]))
                frame=pd.DataFrame(items,columns=cols or fields,dtype=object)
                frame.attrs["utc"]=stamp
                return frame,more
            if attempt<2 and (state=="minute" or code==-1):
                time.sleep(61 if state=="minute" else 2**attempt)
                continue
            raise Failure(msg or "code="+str(code),state)


def split_dates(p):
    a,b=p.get("start_date"),p.get("end_date")
    if a and b and len(a)==len(b)==8 and a<b:
        lo,hi=dt.date.fromisoformat(a),dt.date.fromisoformat(b)
        mid=lo+(hi-lo)//2
        return [dict(p,end_date=mid.strftime("%Y%m%d")),dict(p,start_date=(mid+dt.timedelta(days=1)).strftime("%Y%m%d"))]
    return []


def _combine(parts):
    out=pd.concat(parts,ignore_index=True)
    # pandas discards attrs for mismatched pages. Keep collection time from
    # the first nonempty child, as for ordinary offset pages.
    stamp=next((p.attrs.get("utc") for p in parts if len(p) and p.attrs.get("utc")),None)
    if stamp:
        out.attrs["utc"]=stamp
    return out


def fetch(s, params, call):
    """Return only complete units. Discard the prefix if repartitioning."""
    pages=[]
    seen=set()
    pos=0
    while True:
        ask=dict(params,offset=pos) if pos else dict(params)
        frame,more=call(s,ask)
        size=len(frame)
        if not size:
            if pos and need_more and not more:
                # Some endpoints flag every exactly full page. Require an overlapping end witness.
                edge,_=call(s,dict(params,offset=pos-1,limit=2))
                if len(edge)==1 and edge.reset_index(drop=True).equals(pages[-1].tail(1).reset_index(drop=True)):
                    break
                smaller=split_dates(params)
                if smaller:
                    return _combine([fetch(s,v,call) for v in smaller])
                raise Failure("声明有下一页但尾行复核失败")
            if more:
                raise Failure("源端声明有下一页但返回空页")
            break
        if pos or more or size>=s["limit"]:
            digest=hashlib.sha256(pd.util.hash_pandas_object(frame.astype("string"),index=False).values.tobytes()).digest()
            if digest in seen:
                raise Failure("偏移返回重复页，未合并")
            seen.add(digest)
        pages.append(frame)
        pos+=size
        need_more=bool(more)
        if not need_more and (size<s["limit"] or (more is False and s["offset"])):
            break
        # A concentrated fund announcement day alone can exceed 100000.
        # Only that contract was verified past the normal offset guard.
        single_day=params.get("start_date") and params["start_date"]==params.get("end_date")
        ceiling=s.get("single_day_max_offset",100000) if single_day else 100000
        if not s["offset"] or pos>ceiling or (pos>=90000 and split_dates(params)):
            children=split_dates(params)
            if not children and s["api"]=="fut_weekly_monthly" and "exchange" not in params:
                children=[dict(params,exchange=x) for x in ("CFFEX","SHFE","DCE","CZCE","INE","GFEX")]
            if not children:
                raise Failure(f"最小窗口仍触顶或偏移超过 {ceiling}")
            return _combine([fetch(s,p,call) for p in children])
    if not pages:
        return frame
    out=pd.concat(pages,ignore_index=True) if len(pages)>1 else pages[0]
    if s["api"]=="fund_portfolio" and pos>1000000:
        # The verified 20260331 announcement day broke the old 1M guard.
        # Confirm continuity at that boundary and require an independent end witness.
        boundary=0
        for page in pages:
            boundary+=len(page)
            if boundary>1000000:
                break
        for n in (boundary-1,pos-1,pos):
            sample,more=call(s,dict(params,offset=n,limit=2))
            expected=out.iloc[n:n+2].reset_index(drop=True)
            if len(sample)!=len(expected) or (n>=pos-1 and more) or (
                    len(sample) and not sample.reset_index(drop=True).equals(expected)):
                raise Failure("公募持仓跨百万行边界或尾页复核不符")
    out.attrs["utc"]=pages[0].attrs.get("utc",utc())
    return out
