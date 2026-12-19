"""eaqs recheck [--keep]：在数据根的复制品上从头重新生成清单、数据目录和校验结果，与库里存的比（第二版计划 6.3 二级证明）。

- 复制品放在 runtime/recheck-<时间>/。只复制重新校验要用的：数据文件、原文件留档、检查点和运行记录、
  本机登记表（有的话）；不复制生成物（清单、数据目录、校验结果、状态、看板）、本机缓存，
  也不复制调用明细、额度库、改前备份、暂存、迁移记录。
- 比较：checks.json、check-details.json 逐字节相同；清单、数据目录（tables、fields）逐值相同。
  全新机器上克隆下来跑一遍，就证明公开库的校验结果与发布那台机器逐表相同。
- 不改数据根。复制品默认删掉；加 --keep 或结果对不上时留着给人看。
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import time

from eaqs_db import paths
from .protocol import human, line, ok

SKIP_TOP = {"_manifest", "catalog", "_status", "_dashboard", "_site", "_parts"}
SKIP_LOG = {"calls", "backup", "superseded", "ingest-stage", "snapshot-migration", "quota.sqlite", "writer.lock",
            "file-facts.json", "stat-cache.json", "checks.json", "check-details.json", "check-run.json",
            "dashboard-warnings.jsonl"}
BYTES = ("_log/checks.json", "_log/check-details.json")


def _ignore(root):
    def ignore(directory, names):
        rel = Path(os.path.relpath(directory, root)).as_posix()
        skip = SKIP_TOP if rel == "." else SKIP_LOG if rel == "_log" else set()
        return [n for n in names if n in skip or n.endswith(".tmp")]
    return ignore


def _frame_diff(a, b):
    import pandas as pd
    try:
        pd.testing.assert_frame_equal(a, b)
    except AssertionError as exc:
        return " ".join(str(exc).split())[:300]
    return None


def compare(root, copy):
    """返回 (问题列表, 摘要)。"""
    import pandas as pd
    import pyarrow.parquet as pq
    from eaqs_db.files import load, sha
    problems, info = [], {}
    for rel in BYTES:
        a, b = root / rel, copy / rel
        if not a.is_file():
            problems.append(f"库里没有 {rel}（校验没跑过）")
            continue
        if sha(a) != sha(b):
            old, new = load(a, {}), load(b, {})
            differ = sorted(k for k in set(old) | set(new) if old.get(k) != new.get(k))
            problems.append(f"{rel} 与库里存的不同：{len(differ)} 项，例如 {differ[:5]}" if differ
                            else f"{rel} 内容相同但字节不同（写法或顺序变了）")
            for k in differ[:3]:
                show = lambda v: json.dumps({x: v.get(x) for x in ("level", "reason")} if isinstance(v, dict) else v,
                                            ensure_ascii=False)[:240]
                problems.append(f"  {k}：库里 {show(old.get(k))}；重算 {show(new.get(k))}")
    info["checks"] = len(load(copy / "_log/checks.json", {}))
    s = sorted(pq.read_table(root / "_manifest/manifest.parquet").to_pylist(), key=lambda r: r["path"])
    t = sorted(pq.read_table(copy / "_manifest/manifest.parquet").to_pylist(), key=lambda r: r["path"])
    if s != t:
        ps, pt = {r["path"]: r for r in s}, {r["path"]: r for r in t}
        differ = sorted(p for p in set(ps) | set(pt) if ps.get(p) != pt.get(p))
        problems.append(f"清单与库里存的不同：{len(differ)} 个文件，例如 {differ[:3]}")
    info["files"] = len(t)
    for name in ("tables", "fields"):
        a = pd.read_parquet(root / "catalog" / f"{name}.parquet")
        b = pd.read_parquet(copy / "catalog" / f"{name}.parquet")
        diff = _frame_diff(a, b)
        if diff:
            problems.append(f"数据目录 {name}.parquet 与库里存的不同：{diff}")
        info[name] = len(b)
    return problems, info


def recheck(root, *, keep=False):
    """返回 (问题列表, 摘要)。写锁被占抛 RuntimeError。"""
    from eaqs_db.files import Lock
    from eaqs_db.overview import reference_date
    from eaqs_db.refresh import refresh
    from .publish import stamp
    started = time.monotonic()
    copy = paths.runtime(f"recheck-{stamp()}")
    with Lock(root, timeout=0):
        missing = [x for x in ("_manifest/manifest.parquet", "catalog/tables.parquet", "catalog/fields.parquet", *BYTES)
                   if not (root / x).is_file()]
        if missing:
            return [f"库里没有 {'、'.join(missing)}，没法比"], dict(copy=None)
        shutil.copytree(root, copy, ignore=_ignore(root))
        copied = time.monotonic() - started
        end = reference_date(copy)
        if end != reference_date(root):
            return [f"复制品的参考日期 {end} 与库里的 {reference_date(root)} 不同"], dict(copy=paths.relative(copy))
        t0 = time.monotonic()
        refresh(copy, end, {})
        regenerated = time.monotonic() - t0
        problems, info = compare(root, copy)
    info.update(end=end, copy=paths.relative(copy), secs=dict(copy=round(copied, 1), regenerate=round(regenerated, 1),
                                                              total=round(time.monotonic() - started, 1)))
    if not problems and not keep:
        shutil.rmtree(copy)
        info["copy"] = None
    return problems, info


def main(argv):
    p = argparse.ArgumentParser(prog="eaqs recheck",
                                description="在复制品上从头重新生成清单、数据目录和校验结果，与库里存的逐字比")
    p.add_argument("--keep", action="store_true", help="比完留下复制品（在 runtime/ 下）")
    a = p.parse_args(argv)
    env = os.environ.get("EAQS_DB_DIR")
    if env is not None and not os.path.isabs(env):
        return human("E401", "环境变量 EAQS_DB_DIR 须为绝对路径")
    try:
        root = paths.data_root()
    except ValueError as exc:
        return human("E401", f"配置有误：{exc}")
    kind = "自带的一周库" if root == paths.HOME / "data" else "工作库"
    print(f"EAQS-db 重新校验：{paths.relative(root)}（{kind}）", flush=True)
    if not root.is_dir():
        return human("E401", f"数据根 {paths.relative(root)} 不存在")
    try:
        problems, info = recheck(root, keep=a.keep)
    except RuntimeError:
        return human("E300", "写锁被占：另一个更新或下载正在运行，等它跑完再重新校验")
    if problems:
        for x in problems:
            line("失败", x)
        where = f"，复制品留在 {info['copy']}" if info.get("copy") else ""
        return human("E602", f"重新校验的结果与库里存的不同（见上）{where}")
    secs = info["secs"]
    line("通过", f"复制到 {paths.relative(paths.runtime())}/ 下从头重新生成，参考日期 {info['end']}"
                 f"（耗时 {secs['total']:.0f} 秒：复制 {secs['copy']:.0f}，重新生成 {secs['regenerate']:.0f}）")
    line("通过", f"checks.json（{info['checks']} 张表）、check-details.json 与库里存的逐字节相同")
    line("通过", f"清单 {info['files']} 个文件、数据目录 {info['tables']} 张表 {info['fields']} 个字段与库里存的逐值相同")
    if info.get("copy"):
        line("提醒", f"复制品留在 {info['copy']}")
    return ok(f"recheck 重新校验与库里存的结果相同（{info['checks']} 张表）")
