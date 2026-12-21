"""Command line. Data root from config/eaqs.toml (or absolute EAQS_DB_DIR); no authentication for local checks."""
import argparse
import math
import time
from collections import Counter
import datetime as dt
import os
from pathlib import Path
import sys

from . import paths
from .catalog import SPECS
from .client import Budget,TS,read_token
from .files import Lock
from .overview import status,manifest
from .runner import Collector
from .checks import check


def date(s):
    if len(s)!=8 or not s.isdigit():
        raise argparse.ArgumentTypeError("日期应为 YYYYMMDD")
    dt.date.fromisoformat(s)
    return s


def parse(args=None):
    p=argparse.ArgumentParser(prog="eaqs")
    sub=p.add_subparsers(dest="command",required=True)
    for name in ["backfill","update"]:
        q=sub.add_parser(name)
        group=q.add_mutually_exclusive_group(required=name=="backfill")
        group.add_argument("--apis")
        if name=="update":
            q.add_argument("--morning",action="store_true",help="仅更新隔日发布的表")
            q.add_argument("--lock-timeout",type=float,default=1800,help="等待写锁的秒数")
            q.add_argument("--weekly-days",type=int,default=60,help="公告回看自然日数")
            q.add_argument("--force-snapshots",nargs="?",const="all",metavar="API,...",
                           help="强制重取所有快照或指定的快照表，仍遵守 --apis 范围")
        if name=="backfill":
            group.add_argument("--all",action="store_true")
            group.add_argument("--batch",type=int,choices=range(1,6))
            q.add_argument("--retry-failed",action="store_true")
        q.add_argument("--end",type=date,default=None if name=="update" else dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d"))
        q.add_argument("--start",type=date)
        q.add_argument("--max-minutes",type=float)
        q.add_argument("--token-file",type=Path)
        q.add_argument("--legacy-root",type=Path)
        q.add_argument("--max-calls",type=int)
    refetch=sub.add_parser("refetch",help="重取一张 tushare 表的一段日子（校验失败时用；等于 update --apis 表 --start --end）")
    refetch.add_argument("api",help="接口名，如 daily")
    refetch.add_argument("--start",type=date,required=True)
    refetch.add_argument("--end",type=date,required=True)
    catalog=sub.add_parser("catalog",help="从实际分区生成表目录和字段目录")
    catalog.add_argument("--xlsx",type=Path,help="另存两页 Excel 目录，目标文件必须不存在")
    for name in ["check","manifest","dashboard","migrate-snapshots"]:
        sub.add_parser(name)
    st=sub.add_parser("status",help="刷新状态；加 --table 只看一张表的校验结果")
    st.add_argument("--table",help="数据集编号，如 daily")
    site=sub.add_parser("site",help="生成看板网页要读的站点数据（数据根里的 _site/）")
    site.add_argument("action",choices=["build"])
    ingest=sub.add_parser("ingest",help="文件型来源入库（替代源、用户上传、备用源；按来源登记表）")
    ingest.add_argument("datasets",nargs="?",help="数据集编号，逗号分隔，如 eastmoney.cn_bond_10y")
    ingest.add_argument("--all",action="store_true",help="登记表里全部非 tushare 数据集")
    ingest.add_argument("--from",dest="source_dir",type=Path,help="导入目录（原文件的上级目录）；不写就用数据根里的留档")
    ingest.add_argument("--force",action="store_true",help="原文件和登记都没变也重写")
    failover=sub.add_parser("failover",help="换源（必须有人批准）：open / close / status")
    actions=failover.add_subparsers(dest="action",required=True)
    opening=actions.add_parser("open",help="tushare 某张表自某日起临时改用备用源")
    opening.add_argument("dataset")
    opening.add_argument("--to",required=True,help="备用源的来源编号，如 tencent")
    opening.add_argument("--from",dest="start",type=date,required=True,help="接缝日 YYYYMMDD：这天起用备用源")
    opening.add_argument("--reason",required=True)
    opening.add_argument("--approved-by",required=True)
    closing=actions.add_parser("close",help="tushare 补齐后恢复纯 tushare，出逐值对账表")
    closing.add_argument("dataset")
    closing.add_argument("--approved-by")
    actions.add_parser("status")
    sub.add_parser("sources",help="核对来源登记表并列出非 tushare 数据集")
    a=p.parse_args(args)
    if a.command=="refetch":
        if a.api not in SPECS:
            p.error("接口名未登记（refetch 只用于 tushare 的表）")
        return parse(["update","--apis",a.api,"--start",a.start,"--end",a.end])
    if a.command=="ingest" and bool(a.datasets)==bool(a.all):
        p.error("写数据集编号，或者写 --all（二选一）")
    if a.command in ("update","backfill"):
        if a.apis is not None:
            a.names=list(dict.fromkeys(k.strip() for k in a.apis.split(",")))
            if set(a.names)-set(SPECS):
                p.error("接口名未登记")
        else:
            a.names=[k for k,s in SPECS.items() if not getattr(a,"batch",None) or s["batch"]==a.batch]
        a.force=set()
        if getattr(a,"force_snapshots",None) is not None:
            snapshots={k for k,s in SPECS.items() if s["mode"]=="snapshot"}
            a.force=snapshots.intersection(a.names) if a.force_snapshots=="all" else {
                v.strip() for v in a.force_snapshots.split(",")}
            if not a.force or not a.force<=snapshots.intersection(a.names):
                p.error("强制名单必须是本次更新范围内的快照表")
        if a.command=="update":
            if a.lock_timeout<0 or not math.isfinite(a.lock_timeout) or a.weekly_days<1:
                p.error("等待时长或回看天数不合法")
            if a.morning:
                if a.force or (a.apis and any(not SPECS[k]["morning"] for k in a.names)):
                    p.error("晨档仅支持隔日发布接口")
                a.names=[k for k in a.names if SPECS[k]["morning"]]
        if a.start and a.end and a.start>a.end:
            p.error("起点晚于截止日")
        if a.max_minutes is not None and a.max_minutes<0 or a.max_calls is not None and a.max_calls<=0:
            p.error("运行限制不合法")
    return a


def main(args=None):
    a=parse(args)
    path=os.environ.get("EAQS_DB_DIR")
    if path is not None and (not path or not Path(path).is_absolute()):
        raise SystemExit("环境变量 EAQS_DB_DIR 须为绝对路径；不设时按 config 的 paths.db")
    try:
        root=paths.data_root()
    except ValueError as e:
        raise SystemExit(str(e)) from None
    if root.resolve()!=root or root==root.parent:
        raise SystemExit("数据目录不能是卷根或重定向路径")
    if a.command in ("update","backfill","ingest","failover","sources"):
        # 登记闸门（第二版计划 3.2 第 2 条）：登记表不合规就停下，不更新、不入库、不换源
        from sources import RegistryError,check as gate
        try:
            reg=gate(root=root)
        except RegistryError as e:
            print("来源登记表不合规（sources/registry.toml，以及数据根里的本机登记表 registry.local.toml）：")
            for x in e.problems:
                print("  - "+x)
            print("EAQS HUMAN: E206 来源登记表不合规（见上），改好之前不更新、不入库、不换源",flush=True)
            return 4
    if a.command=="sources":
        return sources_report(root,reg)
    if a.command=="ingest":
        return ingest_command(root,reg,a)
    if a.command=="failover":
        return failover_command(root,reg,a)
    if a.command=="catalog":
        from .dictionary import build,export_book
        if a.xlsx and (a.xlsx.suffix.lower()!=".xlsx" or a.xlsx.exists() or
                       a.xlsx.resolve()!=a.xlsx.absolute()):
            raise SystemExit("请选择未占用且无重定向的 .xlsx 路径")
        with Lock(root):
            print("tables and fields",build(root))
            if a.xlsx:
                print("xlsx",export_book(root,a.xlsx))
        return 0
    if a.command=="migrate-snapshots":
        if not (root/"raw/tushare").is_dir() or any(
                p.resolve()!=p.absolute() for p in (root/"raw/tushare",root/"_log",root/"_log/writer.lock",
                                                     root/"_manifest",root/"_status")):
            raise SystemExit("请指定已有且无重定向的数据根")
        from .migrate import migrate
        with Lock(root):
            print(migrate(root))
        return 0
    if a.command=="dashboard":
        from .dashboard import render
        return render(root)
    if a.command=="site":
        from .site import main as site_main
        return site_main(root)
    if a.command=="status":
        if a.table:
            return table_status(root,a.table)
        from .dashboard import render
        print(status(root)["summary"])
        render(root)
        return 0
    if a.command=="check":
        from contextlib import ExitStack
        from .checks import check_concurrent
        with ExitStack() as stack:
            try:
                stack.enter_context(Lock(root))
            except RuntimeError:
                results=check_concurrent(root)
            else:
                results=check(root)
                status(root)
        counts=Counter(x["level"] for x in results.values())
        print(counts)
        return int(bool(counts["FAIL"]))
    if a.command=="manifest":
        with Lock(root):
            print("files",len(manifest(root)))
        return 0
    run=collect(root,a)
    print(run)
    return int(run["state"]!="done")


def collect(root,a,now=None):
    """update、backfill 的执行部分：等写锁、取数、入库、收尾，返回运行记录（多日补齐时是最后一天的）。
    eaqs job 直接调它。now 是北京时间（模拟时钟用；平时 None，即现在）。写锁等不到抛 RuntimeError。"""
    with Lock(root,timeout=getattr(a,"lock_timeout",0)):
        if a.command=="update" and not a.apis:
            a.names=[k for k in a.names if any((root/"raw/tushare"/k).glob("*.parquet"))]
            if not a.names:
                raise SystemExit("没有可更新的表，请先 backfill")
        # 旧原始库只在显式指定时使用（--legacy-root 或 config 的 update.legacy_root），默认不找。
        configured=a.legacy_root or paths.legacy_root()
        source=configured if configured and configured.is_dir() else None
        if configured and not source:
            raise SystemExit("找不到指定的原始库")
        if source and (source.resolve()==root or root.is_relative_to(source.resolve()) or source.resolve().is_relative_to(root)):
            raise SystemExit("源目录与目标重叠")
        budget=Budget(root/"_log/quota.sqlite",cap=a.max_calls)
        try:
            ts=TS(read_token(a.token_file or paths.token_file()),root/"_log/calls",budget,a.command)
            initial=ts.count
            began=time.monotonic()
            targets=[a.end]
            if a.command=="update" and not a.end:
                from .schedule import latest_session,catch_up
                a.end=latest_session(root,ts,a.morning,now)
                targets=[a.end] if a.start or a.apis or a.force else catch_up(root,ts,a.end,a.morning,a.names)
                if a.start and a.start>a.end:
                    raise SystemExit("起点晚于最近交易日")
            elif a.command=="update" and a.morning:
                from .schedule import latest_session
                when=dt.datetime.fromisoformat(a.end)+dt.timedelta(hours=20)
                latest_session(root,ts,False,when)
            for number,target in enumerate(targets):
                left=None if a.max_minutes is None else max(0,a.max_minutes-(time.monotonic()-began)/60)
                run=Collector(root,source,ts).run(a.names,target,start=a.start,update=a.command=="update",
                            morning=getattr(a,"morning",False),weekly_days=getattr(a,"weekly_days",60),
                            calendar_calls=0 if number else ts.count-initial,
                            retry=getattr(a,"retry_failed",False),minutes=left,force=a.force)
                if run["state"]!="done":
                    break
        finally:
            budget.close()
    return run


def table_status(root,api):
    """eaqs status --table <表>：这一张表的数据区间、校验结果和每条问题（规则、日期、原因）。只读。"""
    from .files import load
    checks=load(root/"_log/checks.json",{})
    entry=next((t for t in load(root/"_status/status.json",{}).get("tables",[]) if t.get("api")==api),None)
    if api not in checks and entry is None:
        print(f"没有这张表：{api}（编号见看板的数据目录，或 eaqs sources）")
        return 2
    ck=checks.get(api,{})
    print(f"{api}  {(entry or {}).get('name','')}")
    if entry:
        print(f"  数据：{entry.get('first_date') or '—'} 至 {entry.get('last_date') or '—'}，{entry.get('rows',0):,} 行，"
              f"{entry.get('files',0)} 个文件；按发布规律应截至 {entry.get('expected_last') or '—'}")
    level=ck.get("level","未校验")
    print(f"  校验：{level}  {ck.get('reason','')}".rstrip())
    for issue in ck.get("issues",[]):
        if issue.get("level")!="OK":
            print(f"    [{issue.get('level')}] {issue.get('rule')} {issue.get('period','')}：{issue.get('reason','')}")
    print(f"EAQS OK status {api}：校验 {level}",flush=True)
    return 0


def sources_report(root,reg):
    """eaqs sources：登记表合规（闸门已过），列出非 tushare 数据集和入库状态。"""
    from .files import load
    from .failover import state
    summary=reg.summary()
    print(f"来源登记表合规：tushare {summary['tushare']} 张表（在用来源固定是 tushare），"
          f"替代源 {summary['substitute']}，用户上传 {summary['upload']}，备用源 {summary['standby']}"
          f"（其中 {len(reg.local)} 个登记在本机登记表）")
    for ident,item in sorted(reg.datasets.items()):
        receipt=load(root/"_log/ingest"/(ident+".json"))
        done=f"已入库 {receipt['rows']} 行，{receipt.get('first_date') or '—'} 至 {receipt.get('last_date') or '—'}" if receipt else "未入库"
        where="本机登记表" if ident in reg.local else "sources/registry.toml"
        print(f"  {ident}  {item['role']}  {item['visibility']}  {item['name']}  {done}  （{where}）")
    for api,switch in sorted(state(root).items()):
        print(f"  换源中 {api}：{switch['notice']}")
    print("EAQS OK 来源登记表合规",flush=True)
    return 0


def ingest_command(root,reg,a):
    from .ingest import run
    names=[k.strip() for k in (a.datasets or "").split(",") if k.strip()]
    if a.all:
        names=sorted(reg.datasets)
    unknown=[k for k in names if reg.get(k) is None]
    if unknown:
        print("登记表里没有这些数据集："+"、".join(unknown)+"（tushare 的表用 update、backfill，不用 ingest）")
        return 2
    if a.source_dir is not None and not a.source_dir.is_dir():
        print("导入目录不存在")
        return 2
    with Lock(root):
        done,errors=run(root,reg,names,a.source_dir,force=a.force)
    for r in done:
        span=f"{r['first_date']} 至 {r['last_date']}" if r.get("first_date") else "无日期列"
        print(f"  {r['dataset']}  {'已写入' if r['state']=='written' else '没有变化'}  {r['rows']} 行  {span}  {r['files']} 个分区")
    for e in errors:
        print(f"  {e['dataset']}  失败：{e['error']}")
    if errors:
        print(f"EAQS HUMAN: E207 {len(errors)} 个数据集入库失败（原文件或登记对不上，见上），其余已入库",flush=True)
        return 4
    print(f"EAQS OK 入库 {len(done)} 个数据集",flush=True)
    return 0


def failover_command(root,reg,a):
    from .failover import FailoverError,close_switch,open_switch,refresh_all,state
    launcher="eaqs.cmd" if os.name=="nt" else "./eaqs"
    if a.action=="status":
        current=state(root)
        for api,switch in sorted(current.items()):
            print(f"  {api}：{switch['notice']}；原因：{switch['reason']}；批准人：{switch['approved_by']}；"
                  f"开始于 {switch['opened_utc']}")
        print("EAQS OK "+(f"{len(current)} 张表在换源中" if current else "没有换源，全部 tushare 表读的都是 tushare"),flush=True)
        return 0
    try:
        with Lock(root):
            if a.action=="open":
                out=open_switch(root,reg,a.dataset,a.to,a.start,a.reason,a.approved_by)
                refresh_all(root)
                print(f"  {out['notice']}；备用源从 {out['first']} 到 {out['last']} 共 {out['standby_days']} 天")
                print(f"EAQS OK 已换源：{a.dataset} 自 {a.start} 起读 {out['standby']}（临时）",flush=True)
            else:
                out=close_switch(root,a.dataset,a.approved_by)
                refresh_all(root)
                print(f"  对账：{out['days']} 天，对上 {out['matched_keys']} 行，只有 tushare 有 {out['only_tushare']} 行，"
                      f"只有备用源有 {out['only_standby']} 行；对账表 {out['csv']}")
                print(f"EAQS OK 已恢复：{a.dataset} 读的都是 tushare",flush=True)
    except FailoverError as e:
        print("  "+str(e))
        if e.next:
            print(f"EAQS NEXT: {launcher} {e.next}",flush=True)
            return 3
        print("EAQS HUMAN: E208 换源命令没有执行（见上一行）",flush=True)
        return 4
    return 0


if __name__=="__main__":
    sys.exit(main())
