"""eaqs verify：逐个数据文件算 SHA-256，与清单（_manifest/manifest.parquet）核对（第二版计划第十节 E320）。

doctor 只比文件大小（快）；verify 读全部文件算摘要（一周库几秒，全量库要几分钟），找出被删、被改、损坏的文件。
只读：不改数据、不改清单。要等写锁（更新正在跑时清单会变），最多等 --lock-wait 分钟（默认 60）。
- 清单里有、盘上没有，或者摘要、大小对不上 → EAQS HUMAN: E320（从备份恢复该文件，或向 tushare 重取该分区）
- 盘上有、清单里没有 → EAQS NEXT: manifest（重新生成清单，再 verify）
"""
import argparse
import os

from eaqs_db import paths
from .protocol import human, line, next_step, ok


def compare(root):
    """→ (缺的, 改了的, 多出来的, 核对了几个文件)。路径都是相对数据根的写法。"""
    import pyarrow.parquet as pq
    from eaqs_db.files import sha
    from eaqs_db.layout import data_files
    listed = {r["path"]: r for r in pq.read_table(root / "_manifest/manifest.parquet",
                                                  columns=["path", "bytes", "sha256"]).to_pylist()}
    on_disk = {f.relative_to(root).as_posix(): f for f, _, _ in data_files(root)}
    gone = sorted(set(listed) - set(on_disk))
    changed = []
    for path in sorted(set(listed) & set(on_disk)):
        f = on_disk[path]
        if f.stat().st_size != listed[path]["bytes"] or sha(f) != listed[path]["sha256"]:
            changed.append(path)
    extra = sorted(set(on_disk) - set(listed))
    return gone, changed, extra, len(set(listed) & set(on_disk))


def main(argv):
    p = argparse.ArgumentParser(prog="eaqs verify", description="逐个数据文件算摘要，与清单核对（找出被删、被改、损坏的文件）")
    p.add_argument("--lock-wait", type=float, default=60, help="等写锁的分钟数（默认 60）")
    a = p.parse_args(argv)
    if not 0 <= a.lock_wait <= 24 * 60:
        p.error("--lock-wait 应在 0～1440 分钟")
    env = os.environ.get("EAQS_DB_DIR")
    if env is not None and not os.path.isabs(env):
        return human("E401", "环境变量 EAQS_DB_DIR 须为绝对路径")
    try:
        root = paths.data_root()
    except ValueError as exc:
        return human("E401", f"配置有误：{exc}")
    if not (root / "_manifest/manifest.parquet").is_file():
        return human("E401", f"数据根 {paths.relative(root)} 没有清单（_manifest/manifest.parquet），先用 eaqs doctor 查")
    from eaqs_db.files import Lock
    print(f"EAQS-db 文件核对（数据根 {paths.relative(root)}）", flush=True)
    try:
        with Lock(root, timeout=a.lock_wait * 60):
            gone, changed, extra, checked = compare(root)
    except RuntimeError:
        return human("E300", f"写锁被占，等了 {a.lock_wait:g} 分钟还没放（eaqs health 看占锁的进程）")
    if gone or changed:
        for path in gone[:20]:
            line("失败", f"清单里有、盘上没有：{path}")
        for path in changed[:20]:
            line("失败", f"摘要或大小与清单不符（被改或损坏）：{path}")
        more = len(gone) + len(changed) - min(len(gone), 20) - min(len(changed), 20)
        if more > 0:
            line("失败", f"……另有 {more} 个")
        return human("E320", f"数据文件与清单对不上：缺 {len(gone)} 个、被改或损坏 {len(changed)} 个"
                             "（从备份恢复这些文件，或向 tushare 重取对应分区）")
    if extra:
        line("失败", f"有 {len(extra)} 个数据文件不在清单里，例如 {extra[:3]}")
        return next_step("manifest")
    line("通过", f"{checked} 个数据文件的摘要都与清单一致")
    return ok(f"verify：{checked} 个数据文件与清单一致")
