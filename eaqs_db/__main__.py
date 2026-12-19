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
    catalog=sub.add_parser("catalog",help="从实际分区生成表目录和字段目录")
    catalog.add_argument("--xlsx",type=Path,help="另存两页 Excel 目录，目标文件必须不存在")
    for name in ["check","manifest","status","dashboard","migrate-snapshots"]:
        sub.add_parser(name)
    a=p.parse_args(args)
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
    if a.command=="status":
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
    with Lock(root,timeout=getattr(a,"lock_timeout",0)):
        if a.command=="manifest":
            print("files",len(manifest(root)))
            return 0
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
                a.end=latest_session(root,ts,a.morning)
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
        print(run)
        return int(run["state"]!="done")


if __name__=="__main__":
    sys.exit(main())
