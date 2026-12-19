"""文件型来源入库：eaqs ingest（第二版计划 3.4「入库约定」；S2）。

  eaqs ingest <数据集[,数据集…]> [--from <导入目录>] [--force]
  eaqs ingest --all [--from <导入目录>] [--force]

- 只入库登记了的非 tushare 数据集（sources/registry.toml 加数据根里的本机登记表 registry.local.toml）：
  替代源、用户上传写进 raw/<来源>/<名称>/；
  备用源写进 standby/<来源>/<名称>/（平时不对外读，只在 eaqs failover open 批准后顶上）。
  开头先过登记闸门，不合规报 E206 停下。
- 原文件（含说明文件）先复制到数据根 files/<来源>/<名称>/ 留档、核对 SHA-256，再从留档读。
  不带 --from 就直接用留档重新入库（登记改了、或要重建时用）。
- 有日期列的按年分区：<名称>_<YYYY>.parquet；没有日期列的只有一个 <名称>.parquet。新分区先写进
  _log/ingest-stage/<数据集>/，整体换上；换下来的旧分区、被替换的旧留档移到 _log/backup/ingest/<数据集>/<时间>/。
- 回执 _log/ingest/<数据集>.json：原文件名、大小、SHA-256，行数、起止日、分区、登记摘要。原文件没变时
  「第一次收到的时间」received_utc 不变，fetched = "ingest" 的数据集每行的采集时间也就不变，重复入库结果逐字节相同。
  回执里只有相对数据根的路径和文件名，不记导入目录在哪。
- 原文件、登记、分区和留档都没变时跳过（--force 强制重写）。写完重建清单、数据目录、校验、状态页和看板。
"""
import datetime as dt
import json
import os
import shutil
import time

import pandas as pd
pd.set_option("compute.use_numexpr", False)

from .client import utc
from .files import atomic, load, parquet, save, sha
from .layout import archive, folder


class IngestError(ValueError):
    """入库停下的原因，可以直接给人看。"""


def receipt_path(root, ident):
    return root / "_log/ingest" / (ident + ".json")


def originals(item, source_dir, root):
    """(数据文件, 说明文件)：给了导入目录就从那里取，否则取留档。缺文件报错。"""
    from sources.localfile import archived, files
    shelf = archive(root, item["id"])
    if source_dir is None:
        data, docs = archived(item, shelf)
        where = "留档 " + shelf.relative_to(root).as_posix() + " "
    else:
        data, docs = files(item, source_dir)
        where = "导入目录"
    lost = [p.name for p in [*data, *docs] if not p.is_file()]
    if lost:
        raise IngestError(f"{item['id']}：{where}里找不到原文件 {'、'.join(lost)}")
    return data, docs


def describe(data, docs):
    return [dict(name=p.name, kind=kind, bytes=p.stat().st_size, sha256=sha(p))
            for kind, paths in (("data", data), ("doc", docs)) for p in paths]


def split_years(item, df):
    """{文件名: 子表}：有日期列按年（日期前 4 位），没有日期列一个文件。"""
    part = item["part"]
    if not item["date"]:
        return {f"{part}.parquet": df}
    years = df[item["date"]].astype("string").str.slice(0, 4)
    if not years.str.fullmatch(r"\d{4}").fillna(False).all():
        raise IngestError(f"{item['id']}：日期列 {item['date']} 有不能按年分区的值")
    return {f"{part}_{y}.parquet": g.reset_index(drop=True) for y, g in df.groupby(years, sort=True)}


def intact(root, item, receipt, standby):
    """数据分区和留档都与回执一致。"""
    home = folder(root, item["id"], standby)
    want = {p["path"]: p["sha256"] for p in receipt.get("partitions", [])}
    have = {f.relative_to(root).as_posix(): f for f in home.glob("*.parquet")}
    if set(want) != set(have) or any(sha(have[k]) != v for k, v in want.items()):
        return False
    shelf = archive(root, item["id"])
    return all((shelf / e["name"]).is_file() and sha(shelf / e["name"]) == e["sha256"]
               for e in receipt.get("files", []))


def ingest_one(root, item, source_dir=None, *, force=False, now=None):
    """入库一个数据集，返回摘要。原文件或登记不对就抛 IngestError，数据根不动。"""
    from sources import STANDBY
    from sources.localfile import FileSourceError, archived, read
    ident = item["id"]
    standby = item["role"] == STANDBY
    now = now or utc()
    old = load(receipt_path(root, ident))
    data, docs = originals(item, source_dir, root)
    entries = describe(data, docs)
    same = bool(old) and [(e["name"], e["sha256"]) for e in old.get("files", [])] == [
        (e["name"], e["sha256"]) for e in entries]
    if same and not force and old.get("spec_sha256") == item["spec_sha256"] and intact(root, item, old, standby):
        return dict(dataset=ident, state="unchanged", rows=old["rows"], first_date=old.get("first_date"),
                    last_date=old.get("last_date"), files=len(old.get("partitions", [])))
    received = old["received_utc"] if same and old.get("received_utc") else now
    stamp = dt.datetime.fromisoformat(now).strftime("%Y%m%dT%H%M%S%fZ")
    backup = root / "_log/backup/ingest" / ident / stamp
    shelf = archive(root, ident)
    # 1 留档：从导入目录复制；同名旧档内容不同的先移到备份
    if source_dir is not None:
        for p, e in zip([*data, *docs], entries):
            target = shelf / p.name
            if target.is_file() and sha(target) == e["sha256"]:
                continue
            if target.exists():
                (backup / "files").mkdir(parents=True, exist_ok=True)
                os.replace(target, backup / "files" / p.name)
            with atomic(target) as tmp:
                shutil.copyfile(p, tmp)
            if sha(target) != e["sha256"]:
                raise IngestError(f"{ident}：{p.name} 复制到留档后 SHA-256 变了，请重试")
    data, docs = archived(item, shelf)
    # 2 按登记读留档
    try:
        df, stats = read(item, data, fetched_utc=received)
    except FileSourceError as exc:
        raise IngestError(str(exc)) from None
    if not len(df):
        raise IngestError(f"{ident}：原文件读出来 0 行，不入库")
    # 3 分区先写进暂存目录，再整体换上
    pieces = split_years(item, df)
    stage = root / "_log/ingest-stage" / ident
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    for name, piece in pieces.items():
        parquet(stage / name, piece)
    home = folder(root, ident, standby)
    if home.exists():
        backup.mkdir(parents=True, exist_ok=True)
        os.replace(home, backup / "data")
    home.parent.mkdir(parents=True, exist_ok=True)
    os.replace(stage, home)
    parts = [dict(path=(home / name).relative_to(root).as_posix(), rows=len(piece), sha256=sha(home / name))
             for name, piece in pieces.items()]
    date = item["date"]
    first = str(df[date].min()) if date else None
    last = str(df[date].max()) if date else None
    save(receipt_path(root, ident), dict(
        dataset=ident, role=item["role"], source=item["source"], utc=now, received_utc=received,
        spec_sha256=item["spec_sha256"], files=entries, rows=len(df), first_date=first, last_date=last,
        partitions=parts, stats=stats, from_archive=source_dir is None))
    return dict(dataset=ident, state="written", rows=len(df), first_date=first, last_date=last, files=len(parts))


def run(root, reg, idents, source_dir=None, *, force=False):
    """入库若干数据集，再重建清单、数据目录、校验、状态页和看板。返回 (摘要列表, 出错列表)。"""
    from .dashboard import render
    from .overview import reference_date, status
    from .refresh import refresh
    started = utc()
    clock = time.monotonic()
    done, errors = [], []
    for ident in idents:
        try:
            done.append(ingest_one(root, reg.get(ident), source_dir, force=force))
        except IngestError as exc:
            errors.append(dict(dataset=ident, error=str(exc)))
    end = reference_date(root) or dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d")
    phases = {}
    refresh(root, end, phases)
    rec = dict(utc=started, end=end, command="ingest", ok=not errors, calls=0,
               datasets=[r["dataset"] for r in done], written=[r["dataset"] for r in done if r["state"] == "written"],
               phases=phases, secs=round(time.monotonic() - clock, 3), revised_cells=0, revisions=0,
               fails=[e["dataset"] for e in errors], state="done" if not errors else "failed",
               detail="；".join(e["error"] for e in errors)[:500])
    with (root / "_log/runs.jsonl").open("a", encoding="utf-8") as h:
        h.write(json.dumps(rec, ensure_ascii=False) + "\n")
    status(root, end=end)
    render(root)
    return done, errors
