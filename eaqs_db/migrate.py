"""Offline snapshot layout upgrade. Run under the normal writer lock."""
import re

import pandas as pd
pd.set_option("compute.use_numexpr", False)
import pyarrow as pa
import pyarrow.parquet as pq

from .catalog import SPECS
from .checks import check
from .client import Failure
from .files import atomic, load, save, sha
from .overview import manifest, status
from .store import file_for


def _local(path):
    if path.resolve()!=path.absolute():
        raise Failure("迁移路径不可重定向")
    return path


def _legacy(api,name):
    if not re.fullmatch(re.escape(api)+r"_(?:\d{4}|\d{6})\.parquet",name):
        raise Failure(api+" 存在无法识别的旧文件")


def _archive(root,plan):
    """Retire only the exact inputs of the verified, already published file."""
    api=plan["api"]
    spec=SPECS[api]
    if spec["mode"]!="snapshot":
        raise Failure("迁移记录不是快照")
    target=_local(file_for(root,spec,""))
    if not target.exists():  # Interrupted before the atomic publish. All originals must remain.
        if {p.name:sha(_local(p)) for p in target.parent.glob("*.parquet")}!=plan["files"]:
            raise Failure(api+" 中断后旧分区不完整")
        return
    if sha(target)!=plan["result"]:
        raise Failure(api+" 新快照摘要不符")
    backup=_local(root/"_log/snapshot-migration"/api)
    backup.mkdir(parents=True,exist_ok=True)
    for name,digest in plan["files"].items():
        _legacy(api,name)
        if not re.fullmatch("[0-9a-f]{64}",digest):
            raise Failure(api+" 分区摘要格式不符")
        src=_local(target.parent/name)
        dst=_local(backup/(src.stem+"_"+digest+".parquet"))
        if src.exists():
            if dst.exists() or sha(src)!=digest:
                raise Failure(api+" 归档冲突或旧分区已变化")
            src.rename(dst)
        if not dst.is_file() or sha(dst)!=digest:
            raise Failure(api+" 缺少可核验的备份")


def _verify_inputs(root,api,files):
    # Newer updates supersede baselines. Old DB-1 baselines only recorded counts.
    cp=load(_local(root/"_log/backfill"/(api+".json")),{})
    if cp and (cp.get("api")!=api or cp.get("state")!="done"):
        raise Failure(api+" 检查点未完成或身份不符")
    for f in sorted((root/"_log/updates").glob("*/"+api+".json"),reverse=True):
        record=load(_local(f))
        if record.get("state")=="done" and record.get("api")==api:
            cp=record
            break
    names={f.name for f in files}
    if cp.get("published") and set(cp["published"])!=names:
        raise Failure(api+" 检查点与分区清单不符")
    stats=cp.get("stats",{})
    if (stats.get("files",len(files))!=len(files) or
            ("rows" in stats and stats["rows"]!=sum(pq.ParquetFile(f).metadata.num_rows for f in files))):
        raise Failure(api+" 检查点与分区文件数或行数不符")


def _convert(spec,files,target,journal):
    api=spec["api"]
    hashes={f.name:sha(f) for f in files}
    raw=pa.concat_tables([pq.ParquetFile(f).read() for f in files])
    keys=raw.select(spec["key"]).to_pandas()
    order=keys.sort_values(spec["key"],kind="stable",na_position="last").index
    ordered=raw.take(pa.array(order.to_numpy()))
    with atomic(target) as tmp:
        pq.write_table(ordered,tmp,compression="zstd",compression_level=3,row_group_size=500000)
        saved=pq.ParquetFile(tmp).read()
        if len(saved)!=len(raw) or not saved.equals(ordered,check_metadata=True):
            raise Failure(api+" 行数、列类型、元数据或值发生变化")
        if target.exists() or any(sha(f)!=hashes[f.name] for f in files):
            raise Failure(api+" 转换期间源文件发生变化")
        plan=dict(api=api,files=hashes,result=sha(tmp))
        save(journal,plan)
    return plan


def _checkpoint(root,api,target):
    path=_local(root/"_log/backfill"/(api+".json"))
    cp=load(path)
    if cp is None:
        return None
    if cp.get("api")!=api:
        raise Failure(api+" 检查点身份不符")
    if cp.get("state")!="done":
        raise Failure(api+" 检查点未完成，请先核对")
    stats=dict(cp.get("stats",{}),files=1,rows=pq.ParquetFile(target).metadata.num_rows)
    current=dict(cp,published=[target.name],stats=stats)
    if cp!=current:
        return path,current
    return None


def migrate(root):
    journal=_local(root/"_log/snapshot-migration/pending.json")
    pending=load(journal,{})
    if pending:
        _archive(root,pending)
        save(journal,{})
    changed=0
    tables={}
    for api,s in SPECS.items():
        if s["mode"]!="snapshot":
            continue
        target=_local(file_for(root,s,""))
        files=sorted(_local(p) for p in target.parent.glob("*.parquet"))
        if not files:
            cp=load(_local(root/"_log/backfill"/(api+".json")),{})
            if cp.get("state")=="done" and (cp.get("published") or cp.get("stats",{}).get("rows")):
                raise Failure(api+" 完成检查点缺少全部快照文件")
            continue
        if target in files and len(files)!=1:
            raise Failure(api+" 新旧快照混存且无可验证的迁移记录")
        if target not in files:
            for f in files:
                _legacy(api,f.name)
            _verify_inputs(root,api,files)
            plan=_convert(s,files,target,journal)
            _archive(root,plan)
            save(journal,{})
            changed+=1
        cp_change=_checkpoint(root,api,target)
        if cp_change:
            if not journal.exists():
                save(journal,{})
            save(*cp_change)
        tables[api]=target
    if not journal.exists() and tables:
        # An existing single-file table may predate its manifest and checks.
        if not all((root/p).is_file() for p in ("_manifest/manifest.parquet","_status/status.json","_log/checks.json")):
            save(journal,{})
    if journal.exists():
        manifest(root)
        checks=check(root)
        status(root)
        failed=[a for a in tables if checks[a]["level"]=="FAIL"]
        if failed:
            raise Failure("迁移后快照校验失败 "+",".join(failed))
        journal.unlink()
    return dict(tables=len(tables),converted=changed)
