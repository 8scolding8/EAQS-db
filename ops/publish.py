"""eaqs publish [--dry-run]：从本机工作库导出公开的一周库到包里的 data/（第二版计划 6.1、6.2、7.2）。

data/ 不是手工拷的，由这条命令生成：
1. 前置条件：数据根（config 的 paths.db，本机一般是 db/）不能是 data/ 本身；写锁空闲；登记表合规；没有换源、
   没有没跑完的更新或下载；有当前的校验记录且来源纯度为 0。不满足就停下。
2. 只复制可见范围为「公开」的数据集：tushare 的表，加 sources/registry.toml 里 visibility = "public" 的
   非 tushare 数据集（数据文件、原文件留档、入库回执）。本机登记表里的数据集（用户给的文件等）一个字节都不复制。
   运行记录只带校验、数据目录和看板要用的：检查点（backfill、updates）、运行报告、progress.json、state.json、
   修订记录（只留公开数据集的行）、runs.jsonl（只留公开数据集的编号；只涉及不公开数据集的记录整条不发布）。
   调用明细、额度库、改前备份、暂存、迁移记录、写锁、本机缓存、本机登记表都不复制（只按白名单复制）。
3. 在暂存目录里重新生成清单、数据目录、校验结果、状态和看板。状态里的「磁盘可用」说的是本机，发布时清空。
4. 核对（对不上 E602）：参考日期相同；暂存的校验结果与工作库逐表相同；数据目录、清单与工作库里对应的行逐值相同；
   来源纯度为 0。
5. 上限（E601，写死）：总大小超过 1 GB、单个文件超过 50 MB（GitHub 超过 50 MB 警告、超过 100 MB 拒收）、
   交易日历或 A 股日线的日期跨度超过 publish.max_span_days（默认 31 天，最多 92 天）就拒绝。
6. 隐私扫描（ops/privacy.py，E600）：本机路径、用户目录名、令牌、邮箱、IP，以及不公开数据集的编号、名称、原文件名，
   命中一处就停下。
7. 全部通过才替换 data/：旧的 data/ 移到 runtime/publish/previous-<时间>/（不删），暂存目录改名为 data/。
   --dry-run 只做 1～6，暂存目录留在 runtime/publish/ 下给人看，data/ 不动。
结果摘要写在 runtime/publish/last.json（本机，不进仓库）。时间一律用 UTC。
"""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import shutil
import time
import uuid

from eaqs_db import paths
from .protocol import human, line, next_step, ok

MAX_BYTES = 1_000_000_000  # 写死：公开库总大小超过 1 GB 一律拒绝
MAX_FILE = 50_000_000      # 写死：单个文件超过 50 MB 拒绝
SPAN_TABLES = ("trade_cal", "daily")  # 用交易日历和 A 股日线的日期范围判断跨度
LOG_FILES = ("progress.json", "state.json")
CACHES = ("file-facts.json", "stat-cache.json", "dashboard-warnings.jsonl", "writer.lock")


class Refused(Exception):
    """发布停下：code 是故障码（或 NEXT 要执行的命令），detail 是逐条说明。"""

    def __init__(self, code, message, detail=(), command=None):
        super().__init__(message)
        self.code, self.message, self.detail, self.command = code, message, list(detail), command


def stamp():
    """目录名用的时间（UTC）加一段随机数，同一秒里跑两次也不会撞名。"""
    return dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]


def overlaps(a, b):
    a, b = Path(os.path.normpath(a)), Path(os.path.normpath(b))
    return a == b or a.is_relative_to(b) or b.is_relative_to(a)


# ---------------------------------------------------------------- 1 前置条件

def preconditions(src):
    """返回合并后的登记表（含本机登记表）。不满足就抛 Refused。调用方已持有 src 的写锁。"""
    from eaqs_db.files import load
    from eaqs_db.overview import last_check
    from sources import RegistryError, check as gate
    lack = [x for x in ("raw/tushare", "catalog/tables.parquet", "_manifest/manifest.parquet", "_log/checks.json")
            if not (src / x).exists()]
    if lack:
        raise Refused("E603", f"数据根 {paths.relative(src)} 不完整，缺：{'、'.join(lack)}")
    try:
        reg = gate(root=src)
    except RegistryError as exc:
        raise Refused("E206", "来源登记表不合规，改好之前不发布", exc.problems) from None
    switches = load(src / "_log/failover.json", {})
    if switches:
        raise Refused("E603", f"{len(switches)} 张表在换源中（{'、'.join(sorted(switches))}），换源期间不发布")
    pending = load(src / "_log/pending-update.json", {})
    if pending.get("request") and pending.get("ended"):
        raise Refused("E603", f"上次更新有 {len(pending.get('fails') or [])} 张表没取成（截至 {pending['request'].get('end')}），"
                              "下一档补齐后再发布")
    if pending.get("request"):
        raise Refused("E603", f"上次更新没有完成（截至 {pending['request'].get('end')}），跑完 update 再发布")
    if load(src / "_log/progress.json", {}).get("state") == "running":
        raise Refused("E603", "上次全量或分批下载没有完成，下载结束再发布")
    purity = last_check(src).get("purity")
    if not purity:
        raise Refused("NEXT", "工作库没有当前的校验记录（校验没跑过，或 checks.json 之后被改过）", command="check")
    if any(purity.get(k) for k in ("tushare_foreign_rows", "foreign_rows", "unregistered", "stray")):
        raise Refused("E205", "工作库来源不纯（用 doctor 查看），查清之前不发布")
    return reg


# ---------------------------------------------------------------- 2 选文件、复制

def selection(src, reg, specs):
    """要原样复制的文件 [(源文件, 暂存里的相对路径)]、公开的非 tushare 数据集、不复制的更新记录。"""
    from eaqs_db.layout import archive, folder
    from sources import STANDBY
    public = sorted(k for k, v in reg.datasets.items() if v["visibility"] == "public")
    files, skipped = [], []

    def take(f):
        files.append((f, f.relative_to(src).as_posix()))

    def take_dir(d, pattern):
        if d.is_dir():
            for f in sorted(d.glob(pattern)):
                if f.is_file() and not f.name.startswith(".") and f.suffix != ".tmp":
                    take(f)

    for api in sorted(specs):
        take_dir(src / "raw" / "tushare" / api, "*.parquet")
        cp = src / "_log" / "backfill" / f"{api}.json"
        if cp.is_file():
            take(cp)
    for run in sorted(p for p in (src / "_log" / "updates").glob("*") if p.is_dir()):
        for f in sorted(run.glob("*.json")):
            name = f.name.removesuffix(".json").removesuffix(".plan")
            (take(f) if name in specs else skipped.append(f.relative_to(src).as_posix()))
    for ident in public:
        item = reg.get(ident)
        take_dir(folder(src, ident, standby=item["role"] == STANDBY), "*.parquet")
        take_dir(archive(src, ident), "*")
        receipt = src / "_log" / "ingest" / f"{ident}.json"
        if receipt.is_file():
            take(receipt)
    take_dir(src / "_log" / "reports", "*")
    for name in LOG_FILES:
        if (src / "_log" / name).is_file():
            take(src / "_log" / name)
    return files, public, skipped


def filter_runs(text, keep, word_re):
    """runs.jsonl 只留公开数据集：datasets、written、fails 里去掉不公开的编号，skipped 只留公开的键；
    去掉后空了的记录、仍含不公开名字的记录整条不发布。没改的行原样保留。返回 (文本, 原条数, 留下条数)。"""
    out, total = [], 0
    for raw in text.splitlines():
        if not raw.strip():
            continue
        total += 1
        rec = json.loads(raw)
        changed = False
        for key in ("datasets", "written", "fails"):
            value = rec.get(key)
            if isinstance(value, list):
                # 编号只认公开的；不是编号的条目留着，仍含不公开名字的整条记录在下面去掉
                kept = [x for x in value if not isinstance(x, str) or x in keep]
                if len(kept) != len(value):
                    if not kept and key == "datasets":
                        rec = None
                        break
                    rec[key], changed = kept, True
        if rec is None:
            continue
        if isinstance(rec.get("skipped"), dict):
            kept = {k: v for k, v in rec["skipped"].items() if k in keep}
            if len(kept) != len(rec["skipped"]):
                rec["skipped"], changed = kept, True
        line_out = json.dumps(rec, ensure_ascii=False) if changed else raw
        if word_re is not None and word_re.search(line_out):
            continue
        out.append(line_out)
    return "".join(x + "\n" for x in out), total, len(out)


def copy_revisions(src_file, dst_file, keep):
    """修订记录只留公开数据集的行；一行都没去掉就原样复制。返回 (原行数, 留下行数)。"""
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq
    from eaqs_db.files import atomic
    table = pq.read_table(src_file)
    mask = pc.is_in(table["api"], value_set=pa.array(sorted(keep), pa.string()))
    kept = table.filter(mask)
    dst_file.parent.mkdir(parents=True, exist_ok=True)
    if kept.num_rows == table.num_rows:
        shutil.copyfile(src_file, dst_file)
    else:
        with atomic(dst_file) as temp:
            pq.write_table(kept, temp, compression="zstd")
    return table.num_rows, kept.num_rows


def private_words(reg):
    """不许进 data/ 的词：不公开数据集的编号、名称部分、中文名称、原文件名；只在本机登记表登记的来源。"""
    from sources import load as public_registry
    words = set()
    for ident, item in reg.datasets.items():
        if item["visibility"] == "public":
            continue
        words.update({ident, item["part"], item.get("name") or ""})
        for p in [*item["file"].get("paths", []), *item["file"].get("docs", [])]:
            words.add(Path(p).name)
    public_sources = set(public_registry().sources)
    for key, value in reg.sources.items():
        if key not in public_sources:
            words.update({key, value.get("name") or ""})
    return {w for w in words if w}


# ---------------------------------------------------------------- 3、4 重新生成并核对

def regenerate(stage, end):
    from eaqs_db.dashboard import render
    from eaqs_db.files import save
    from eaqs_db.overview import status
    from eaqs_db.refresh import refresh
    phases = {}
    refresh(stage, end, phases)
    for name in CACHES:  # 本机缓存不发布；状态里的清单在没有缓存时逐个重算摘要
        (stage / "_log" / name).unlink(missing_ok=True)
    obj = status(stage, end=end)
    obj["disk_free_bytes"] = None  # 说的是发布这台机器的磁盘，不是数据
    save(stage / "_status/status.json", obj)
    if render(stage):
        warn = stage / "_log/dashboard-warnings.jsonl"
        raise Refused("E602", "暂存库的看板生成失败", [warn.read_text("utf-8")[-300:]] if warn.is_file() else [])
    for name in CACHES:
        (stage / "_log" / name).unlink(missing_ok=True)
    return phases, obj


def _frame_diff(a, b):
    import pandas as pd
    try:
        pd.testing.assert_frame_equal(a.reset_index(drop=True), b.reset_index(drop=True))
    except AssertionError as exc:
        return " ".join(str(exc).split())[:300]
    return None


def verify(src, stage, keep, data_paths):
    """暂存的生成物与工作库比。keep 是公开数据集（tushare 表 + 公开的非 tushare 数据集）。返回问题列表。"""
    import pandas as pd
    import pyarrow.parquet as pq
    from eaqs_db.files import load
    from eaqs_db.overview import last_check
    problems = []
    a, b = load(src / "_log/checks.json", {}), load(stage / "_log/checks.json", {})
    want = {k: v for k, v in a.items() if k in keep}
    if set(b) != set(want):
        problems.append(f"校验结果的表不一样：暂存多 {sorted(set(b) - set(want))[:5]}，少 {sorted(set(want) - set(b))[:5]}")
    differ = sorted(k for k in set(b) & set(want) if b[k] != want[k])
    if differ:
        problems.append(f"{len(differ)} 张表的校验结果与工作库不同，例如 {differ[:5]}")
    a, b = load(src / "_log/check-details.json", {}), load(stage / "_log/check-details.json", {})
    if b != {k: v for k, v in a.items() if k in keep}:
        problems.append("校验明细（check-details.json）与工作库对应的部分不同")
    for name in ("tables", "fields"):
        s = pd.read_parquet(src / "catalog" / f"{name}.parquet")
        t = pd.read_parquet(stage / "catalog" / f"{name}.parquet")
        diff = _frame_diff(s[s["api"].isin(keep)], t)
        if diff:
            problems.append(f"数据目录 {name}.parquet 与工作库对应的行不同：{diff}")
    s = {r["path"]: r for r in pq.read_table(src / "_manifest/manifest.parquet").to_pylist()}
    t = {r["path"]: r for r in pq.read_table(stage / "_manifest/manifest.parquet").to_pylist()}
    if set(t) != set(data_paths):
        problems.append(f"清单里的文件与复制的数据文件不一致：多 {sorted(set(t) - set(data_paths))[:3]}，"
                        f"少 {sorted(set(data_paths) - set(t))[:3]}")
    differ = sorted(p for p in t if s.get(p) != t[p])
    if differ:
        problems.append(f"清单里 {len(differ)} 个文件与工作库的记录不同，例如 {differ[:3]}")
    purity = last_check(stage).get("purity") or {}
    if not purity or any(purity.get(k) for k in ("tushare_foreign_rows", "foreign_rows", "unregistered", "stray")):
        problems.append("暂存库的来源纯度不为 0 或没有校验记录")
    return problems


# ---------------------------------------------------------------- 5 上限

def limits(stage, max_days):
    """返回 (问题列表, 摘要)。"""
    import pyarrow.parquet as pq
    problems = []
    sizes = {f.relative_to(stage).as_posix(): f.stat().st_size for f in stage.rglob("*") if f.is_file()}
    total = sum(sizes.values())
    if total > MAX_BYTES:
        problems.append(f"总大小 {total / 1e6:.1f} MB，超过 {MAX_BYTES / 1e6:.0f} MB（写死的上限）")
    big = sorted((n, s) for n, s in sizes.items() if s > MAX_FILE)
    if big:
        problems.append(f"{len(big)} 个文件超过 {MAX_FILE / 1e6:.0f} MB，例如 {big[0][0]}（{big[0][1] / 1e6:.1f} MB）")
    rows = pq.read_table(stage / "_manifest/manifest.parquet").to_pylist()
    spans = {}
    for api in SPAN_TABLES:
        mine = [r for r in rows if r["api"] == api and r["first_date"] and r["last_date"]]
        try:
            first = min(dt.datetime.strptime(r["first_date"], "%Y%m%d") for r in mine)
            last = max(dt.datetime.strptime(r["last_date"], "%Y%m%d") for r in mine)
        except ValueError:
            problems.append(f"{api} 没有数据或日期不是 YYYYMMDD，判断不了日期跨度")
            continue
        spans[api] = dict(first=first.strftime("%Y%m%d"), last=last.strftime("%Y%m%d"), days=(last - first).days)
        if spans[api]["days"] > max_days:
            problems.append(f"{api} 的日期跨度 {spans[api]['days']} 天（{spans[api]['first']} 至 {spans[api]['last']}），"
                            f"超过 publish.max_span_days = {max_days}")
    biggest = max(sizes.items(), key=lambda x: x[1]) if sizes else ("", 0)
    return problems, dict(files=len(sizes), bytes=total, biggest=dict(path=biggest[0], bytes=biggest[1]), spans=spans)


# ---------------------------------------------------------------- 7 替换

def rename(a, b, attempts=20):
    """目录改名；Windows 上文件被杀毒或索引短暂占用时重试。"""
    for n in range(attempts):
        try:
            os.replace(a, b)
            return
        except PermissionError:
            if n == attempts - 1:
                raise
            time.sleep(.5)


def swap(stage, target, previous):
    previous.parent.mkdir(parents=True, exist_ok=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    moved = False
    if target.exists():
        rename(target, previous)
        moved = True
    try:
        rename(stage, target)
    except OSError:
        if moved:
            rename(previous, target)
        raise
    return moved


# ---------------------------------------------------------------- 入口

def publish(src, target, *, dry_run, max_days):
    """全部步骤；成功返回摘要，停下时抛 Refused。"""
    import pandas as pd
    from eaqs_db.catalog import SPECS
    from eaqs_db.files import Lock
    from eaqs_db.overview import reference_date
    from .privacy import Scanner, token_in_memory
    started = time.monotonic()
    work = paths.runtime("publish")
    stage = work / f"stage-{stamp()}"
    if stage.exists():
        raise Refused("E603", f"暂存目录已存在：{paths.relative(stage)}")
    try:
        lock = Lock(src, timeout=0).__enter__()
    except RuntimeError:
        raise Refused("E300", "工作库的写锁被占：另一个更新或下载正在运行，等它跑完再发布") from None
    try:
        reg = preconditions(src)
        end = reference_date(src)
        files, public, skipped = selection(src, reg, SPECS)
        keep = set(SPECS) | set(public)
        words = private_words(reg)
        stage.mkdir(parents=True)
        for f, rel in files:
            dst = stage / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, dst)
        revisions = (0, 0)
        if (src / "_log/revisions.parquet").is_file():
            revisions = copy_revisions(src / "_log/revisions.parquet", stage / "_log/revisions.parquet", keep)
        scanner_words = Scanner(words=words).word_re
        runs_text, runs_total, runs_kept = filter_runs(
            (src / "_log/runs.jsonl").read_text("utf-8") if (src / "_log/runs.jsonl").is_file() else "", keep, scanner_words)
        (stage / "_log").mkdir(parents=True, exist_ok=True)
        with (stage / "_log/runs.jsonl").open("w", encoding="utf-8", newline="\n") as h:
            h.write(runs_text)
        copied = time.monotonic() - started
        if reference_date(stage) != end:
            raise Refused("E602", f"暂存库的参考日期 {reference_date(stage)} 与工作库的 {end} 不同")
        t0 = time.monotonic()
        phases, status_obj = regenerate(stage, end)
        regenerated = time.monotonic() - t0
        data_paths = {rel for _, rel in files if rel.endswith(".parquet") and rel.split("/")[0] in ("raw", "standby")}
        problems = verify(src, stage, keep, data_paths)
    finally:
        lock.__exit__(None, None, None)
    if problems:
        raise Refused("E602", "暂存库与工作库对不上（暂存目录留着：" + paths.relative(stage) + "）", problems)
    problems, size = limits(stage, max_days)
    if problems:
        raise Refused("E601", "超过发布上限，不发布（暂存目录留着：" + paths.relative(stage) + "）", problems)
    t0 = time.monotonic()
    scanner = Scanner(roots=(paths.HOME, src), token=token_in_memory(), words=words)
    scanner.scan_tree(stage)
    scanned = time.monotonic() - t0
    scan = scanner.summary()
    if scanner.hits:
        raise Refused("E600", f"隐私扫描命中 {len(scanner.hits)} 处，不发布（暂存目录留着：{paths.relative(stage)}）",
                      [f"{h['where']} [{h['rule']}] {h.get('text', '')}" for h in scanner.hits[:40]])
    catalog = pd.read_parquet(stage / "catalog/tables.parquet",
                              columns=["api", "name", "source_id", "role", "files", "rows", "bytes", "first_date", "last_date"])
    datasets = [{k: (None if pd.isna(v) else (int(v) if k in ("files", "rows", "bytes") else v)) for k, v in r.items()}
                for r in catalog.to_dict("records")]
    previous = work / f"previous-{stamp()}"
    replaced = False
    if not dry_run:
        replaced = swap(stage, target, previous)
    summary = dict(utc=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), dry_run=dry_run,
                   end=end, stage=None if not dry_run else paths.relative(stage),
                   previous=paths.relative(previous) if replaced else None,
                   copied_files=len(files), public_other=public, private_count=len(reg.datasets) - len(public),
                   skipped_update_files=skipped, runs=dict(total=runs_total, kept=runs_kept),
                   revisions=dict(total=revisions[0], kept=revisions[1]), counts=status_obj["summary"],
                   size=size, max_span_days=max_days, scan=scan,
                   secs=dict(copy=round(copied, 1), regenerate=round(regenerated, 1), scan=round(scanned, 1),
                             total=round(time.monotonic() - started, 1)),
                   phases=phases, datasets=datasets)
    work.mkdir(parents=True, exist_ok=True)
    (work / "last.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    return summary


def main(argv):
    p = argparse.ArgumentParser(prog="eaqs publish",
                                description="从本机工作库导出公开的一周库到 data/（只含公开数据集，带隐私扫描和上限）")
    p.add_argument("--dry-run", action="store_true", help="只导出到 runtime/publish/ 下的暂存目录并核对、扫描，不替换 data/")
    a = p.parse_args(argv)
    env = os.environ.get("EAQS_DB_DIR")
    if env is not None and not os.path.isabs(env):
        return human("E401", "环境变量 EAQS_DB_DIR 须为绝对路径")
    try:
        src = paths.data_root()
        max_days = paths.max_span_days()
    except ValueError as exc:
        return human("E401", f"配置有误：{exc}")
    target = paths.HOME / "data"
    if overlaps(src, target):
        return human("E603", "数据根就是 data/（或与它重叠）：发布要从本机工作库导出，"
                             "在 config/local.toml 里写 [paths] db = \"db\"")
    print(f"EAQS-db 发布公开的一周库：{paths.relative(src)} → data/" + ("（试发布，不替换 data/）" if a.dry_run else ""),
          flush=True)
    try:
        s = publish(src, target, dry_run=a.dry_run, max_days=max_days)
    except Refused as r:
        for d in r.detail:
            line("失败", d)
        if r.code == "NEXT":
            line("失败", r.message)
            return next_step(r.command)
        return human(r.code, r.message)
    except Exception as exc:  # 程序出错：data/ 没被替换（替换失败时已改回）
        line("失败", f"{type(exc).__name__}: {exc}")
        return human("E602", "发布中途出错（见上一行），data/ 没有被替换；暂存目录在 runtime/publish/ 下")
    size, counts = s["size"], s["counts"]
    line("通过", f"参考日期 {s['end']}；复制 {s['copied_files']} 个文件（tushare 的表，和公开的非 tushare 数据集 "
                 f"{len(s['public_other'])} 个：{'、'.join(s['public_other']) or '无'}）；不公开的 {s['private_count']} 个不复制")
    if s["skipped_update_files"]:
        line("提醒", f"更新记录里有 {len(s['skipped_update_files'])} 个文件不是接口名，没复制，例如 {s['skipped_update_files'][:3]}")
    line("通过", f"运行记录 {s['runs']['total']} 条 → {s['runs']['kept']} 条；修订记录 {s['revisions']['total']} 行 → "
                 f"{s['revisions']['kept']} 行（只留公开数据集）")
    line("通过", f"重新生成并核对：{counts['tables']} 张表（通过 {counts['ok']}，提醒 {counts['warn']}，失败 {counts['fail']}，"
                 f"没有数据 {counts['pending']}），校验结果、数据目录、清单与工作库对应的部分逐值相同")
    spans = "，".join(f"{k} {v['days']} 天（{v['first']} 至 {v['last']}）" for k, v in size["spans"].items())
    line("通过", f"上限：{size['files']} 个文件共 {size['bytes'] / 1e6:.1f} MB（上限 {MAX_BYTES / 1e6:.0f} MB），"
                 f"最大 {size['biggest']['bytes'] / 1e6:.1f} MB（上限 {MAX_FILE / 1e6:.0f} MB）；{spans}（上限 {s['max_span_days']} 天）")
    sc = s["scan"]
    line("通过", f"隐私扫描：文本 {sc['files'].get('text', 0)} 个、Parquet {sc['files'].get('parquet', 0)} 个，命中 0 处；"
                 f"数据里的邮箱 {sc['data_mail']} 个（来源数据，只计数）")
    secs = s["secs"]
    timing = f"耗时 {secs['total']:.0f} 秒（复制 {secs['copy']:.0f}，重新生成 {secs['regenerate']:.0f}，扫描 {secs['scan']:.0f}）"
    if s["dry_run"]:
        return ok(f"publish 试发布通过，data/ 没动；暂存在 {s['stage']}；{timing}")
    if s["previous"]:
        line("通过", f"旧的 data/ 移到了 {s['previous']}（没删）")
    return ok(f"publish 已更新 data/：{size['files']} 个文件，{size['bytes'] / 1e6:.1f} MB；{timing}")
