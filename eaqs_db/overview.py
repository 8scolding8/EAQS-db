"""Build manifest from actual parquet files. Backfill and checks are separate."""
import datetime as dt
import json

import pandas as pd
pd.set_option("compute.use_numexpr",False)
import pyarrow.parquet as pq
import pyarrow.compute as pc

from .catalog import SPECS
from .client import utc
from .layout import data_files
from .store import partition_date
from .files import disk, load, parquet, save, sha

# 前 7 列与 S1 相同；S2 起加 source（来源编号：tushare、eastmoney、user……），
# 并列出非 tushare 数据集（raw/<来源>/<名称>/）和备用源（standby/<来源>/<名称>/）的文件。
COLS=["path","api","bytes","rows","first_date","last_date","sha256","source"]
# 清单只放可搬的内容。文件修改时间换一台机器、一次复制就会变，只作本机缓存，
# 存在 _log/stat-cache.json（不对外发布）：{路径: [字节, 修改时间 ns, SHA-256]}。
STAT_CACHE="_log/stat-cache.json"


def date_columns(root):
    """(数据集编号, 是否备用源) → 日期列：tushare 按合同，其他来源按登记表（含数据根里的本机登记表）。
    登记表不合规时报错。"""
    from sources import STANDBY,load as registry
    cols={(api,False):partition_date(s) for api,s in SPECS.items()}
    for ident,item in registry(root=root).datasets.items():
        if item["role"]==STANDBY:
            cols[(ident,True)]=partition_date(SPECS[item["backs"]])
        else:
            cols[(ident,False)]=item["date"]
    return cols


def manifest(root,refresh=True,*,reuse=False):
    target=root/"_manifest/manifest.parquet"
    cached={}
    stats={}
    if (not refresh or reuse) and target.exists():
        cached={x["path"]:x for x in pd.read_parquet(target).to_dict("records")}
        stats=load(root/STAT_CACHE,{})
    records=[]
    seen={}
    dates=None
    for f,ident,standby in data_files(root):
        path=f.relative_to(root).as_posix()
        st=f.stat()
        rec=cached.get(path)
        if (rec and set(COLS)<=set(rec) and rec["bytes"]==st.st_size and isinstance(rec["sha256"],str)
                and len(rec["sha256"])==64 and stats.get(path)==[st.st_size,st.st_mtime_ns,rec["sha256"]]):
            records.append({k:rec[k] for k in COLS})
            seen[path]=stats[path]
            continue
        if dates is None:
            dates=date_columns(root)
        source=f.parent.parent.name
        # 目录名不合规或没登记的也列出来（日期列不知道），由来源纯度校验判失败
        api=ident or source+"/"+f.parent.name
        date=dates.get((ident,standby))
        pf=pq.ParquetFile(f)
        bounds=pc.min_max(pf.read(columns=[date])[date]).as_py() if date and date in pf.schema_arrow.names else {}
        digest=sha(f)
        records.append(dict(path=path,api=api,bytes=st.st_size,rows=pf.metadata.num_rows,
                         first_date=bounds.get("min"),last_date=bounds.get("max"),sha256=digest,source=source))
        seen[path]=[st.st_size,st.st_mtime_ns,digest]
    if refresh:
        parquet(target,pd.DataFrame(records,columns=COLS))
        save(root/STAT_CACHE,seen)
    return records


def table_updates(root):
    """每张表最后一次写入新数据的时间：取数据目录里的 updated_utc（数据里每行的采集时间取最大），
    不取文件修改时间。目录还没建时返回空。"""
    f=root/"catalog/tables.parquet"
    if not f.is_file():
        return {}
    rows=pq.read_table(f,columns=["api","updated_utc"]).to_pylist()
    return {r["api"]:r["updated_utc"] for r in rows}


def other_tables(root):
    """数据目录里非 tushare 的数据集（S2 起目录有 role 列；旧目录没有就返回空）。"""
    f=root/"catalog/tables.parquet"
    if not f.is_file():
        return []
    t=pq.read_table(f)
    if "role" not in t.column_names:
        return []
    return [r for r in t.to_pylist() if r["role"]!="主源"]


def last_check(root):
    """最近一次校验的运行记录（check() 每次写 _log/check-run.json）。
    记录里的摘要与当前 checks.json 不符时视为没有记录。"""
    run=load(root/"_log/check-run.json",{})
    f=root/"_log/checks.json"
    if not run or not f.is_file() or run.get("checks_sha256")!=sha(f):
        return {}
    return run


def open_days(root):
    out=set()
    for p in (root/"raw/tushare/trade_cal").glob("*.parquet"):
        d=pd.read_parquet(p,columns=["exchange","cal_date","is_open"])
        out.update(d.loc[d.exchange.eq("SSE") & d.is_open.astype("string").eq("1"),"cal_date"].dropna())
    return sorted(out)


def expected(spec,end,cal):
    from .periods import expected_date
    return expected_date(spec,end,cal)


def history(root):
    f=root/"_log/runs.jsonl"
    return [json.loads(line) for line in f.read_text("utf8").splitlines() if line] if f.exists() else []


def update_report(root,run):
    from pathlib import Path
    report=Path(run.get("report") or "")
    if report.parent!=Path("reports") or report.suffix!=".json":
        return {}
    file=root/"_log"/report
    if file.absolute()!=file.resolve():
        raise ValueError("报告路径发生重定向")
    data=load(file,{})
    return data if data.get("tag")==run.get("tag") else {}


def reference_date(root,active=None,runs=None):
    active=active or load(root/"_log/progress.json",{})
    runs=history(root) if runs is None else runs
    if active.get("state")=="running":
        return active.get("end")
    return (runs[-1].get("end") if runs else None) or active.get("end")


def status(root,*,end=None,active=None):
    log=root/"_log"
    target=root/"_status/status.json"
    runs=history(root)
    saved=load(log/"progress.json",{})
    active=active or saved
    end=end or reference_date(root,active,runs)
    checks=load(log/"checks.json",{})
    from .dictionary import table_labels
    labels=table_labels(root)
    cal=open_days(root)
    files=manifest(root,False)
    updates=table_updates(root)
    now=utc()
    revisions={}
    rf=log/"revisions.parquet"
    if rf.exists():
        r=pd.read_parquet(rf,columns=["api","utc","kind"])
        r=r[r.kind=="changed"]
        cut=(dt.datetime.now(dt.timezone.utc)-dt.timedelta(days=30)).isoformat()
        revisions=r[r.utc>=cut].groupby("api").size().to_dict()
    out=[]
    failover=load(log/"failover.json",{})
    for api,s in SPECS.items():
        ff=[r for r in files if r["api"]==api and r["path"].startswith("raw/")]
        c=load(log/"backfill"/(api+".json"),{})
        u=list(c.get("units",{}).values())
        state=c.get("state","pending")
        if state=="staged":
            state="running"
        if state=="paused":
            state="pending"
        bf=dict(state=state,units_total=c.get("total",0),
                units_done=sum(x["state"] in ("merged","empty","ready") for x in u),
                units_failed=sum(x["state"]=="failed" for x in u),detail=c.get("detail",""))
        first=min((r["first_date"] for r in ff if r["first_date"]),default=None)
        last=max((r["last_date"] for r in ff if r["last_date"]),default=None)
        updated=updates.get(api) if ff else None
        ck=checks.get(api,{})
        if not ff and ck.get("level") not in ("FAIL","WARN","未下载"):
            ck={"level":"未下载","reason":""}
        level=ck.get("level","WARN")
        switch=failover.get(api)
        out.append(dict(source="tushare",api=api,name=labels[api]["name"],group=labels[api]["group"],freq=s["freq"],mode=s["mode"],
                    first_date=first,last_date=last,
                    expected_last=ck["expected_last"] if "expected_last" in ck else expected(s,end,cal),
                    rows=sum(v["rows"] for v in ff),files=len(ff),bytes=sum(v["bytes"] for v in ff),
                    fields=len(s["fields"])+len(s["extra"])+2,updated_utc=updated,
                    check=level,check_detail=ck.get("reason","待校验"),revised_cells_30d=int(revisions.get(api,0)),
                    primary="tushare/"+api,backup=[switch["standby"]] if switch else [],
                    seam=switch["from"] if switch else None,backfill=bf,role="主源",visibility="public"))
    # 非 tushare 的在用数据集：入库了的才在数据目录里（S2）
    for row in other_tables(root):
        api=row["api"]
        ff=[r for r in files if r["api"]==api and r["path"].startswith("raw/")]
        ck=checks.get(api,{})
        out.append(dict(source=row["source_id"],api=api,name=row["name"],group=row["group"],freq=row["freq"],
                    mode=row["mode"],first_date=row["first_date"],last_date=row["last_date"],
                    expected_last=ck.get("expected_last"),rows=sum(v["rows"] for v in ff),files=len(ff),
                    bytes=sum(v["bytes"] for v in ff),fields=row["fields"],updated_utc=row["updated_utc"],
                    check=ck.get("level","WARN"),check_detail=ck.get("reason","待校验"),revised_cells_30d=0,
                    primary=row["primary"],backup=[],seam=None,
                    backfill=dict(state="done" if ff else "pending",units_total=0,units_done=0,units_failed=0,
                                  detail="文件入库（eaqs ingest）"),
                    role=row["role"],visibility=row["visibility"]))
    counts={k:sum(x["check"]==v for x in out) for k,v in zip(["ok","warn","fail","pending"],["OK","WARN","FAIL","未下载"])}
    selected=set(active.get("apis",list(SPECS)))
    done=[x for x in out if x["api"] in selected and x["backfill"]["state"]=="done"]
    started=active.get("started_utc")
    eta=None
    if started and done and len(done)<len(selected) and active.get("state")=="running":
        span=(dt.datetime.fromisoformat(now)-dt.datetime.fromisoformat(started)).total_seconds()
        eta=round(span*(len(selected)/len(done)-1)/60,1)
    elif len(done)==len(selected):
        eta=0
    bf=dict(state=active.get("state","pending"),apis_total=len(selected),apis_done=len(done),
            bytes_done=sum(x["bytes"] for x in done),bytes_est=sum(SPECS[k]["budget_bytes"] for k in selected),
            started_utc=started,eta_min=eta)
    if active.get("detail"):
        bf["detail"]=active["detail"]
    recent=next((r for r in reversed(runs) if r.get("command")=="update"),{})
    if recent.get("report"):
        recent=update_report(root,recent) or recent
    last_update={k:recent.get(k,v) for k,v in dict(utc=None,end=None,ok=None,calls=0,secs=0,revised_cells=0,fails=[]).items()}
    recent_runs=[{k:r.get(k) for k in ("utc","end","ok","calls","secs","revisions")} for r in runs[-30:]]
    total=0
    for f in root.rglob("*"):
        try:
            if f.is_file() and f not in (target,log/"writer.lock",log/"pending-update.json",log/"snapshot-migration/pending.json") and f.suffix!=".tmp":
                total+=f.stat().st_size
        except FileNotFoundError:
            continue
    checked=last_check(root)
    purity=checked.get("purity") or {}
    obj=dict(generated_utc=now,data_root_bytes=total,disk_free_bytes=disk(root),last_update=last_update,
             last_check={k:checked.get(k) for k in ("utc","end")},
             last_backup=None,summary=dict(tables=len(out),rows=sum(t["rows"] for t in out),**counts),
             backfill=bf,runs=recent_runs,tables=out,
             # 看板常显示「tushare 数据集混入其他来源的行数」；没有校验记录时为 None（未判）
             purity=dict(tushare_foreign_rows=purity.get("tushare_foreign_rows"),
                         foreign_rows=purity.get("foreign_rows"),unregistered=purity.get("unregistered",[])),
             failover=[dict(dataset=k,**v) for k,v in sorted(failover.items())])
    for _ in range(4):
        obj["data_root_bytes"]=total+len(json.dumps(obj,ensure_ascii=False,separators=(",",":")).encode("utf8"))
    save(target,obj)
    return obj
