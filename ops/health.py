"""eaqs health：一眼看现在好不好（第二版计划第八节）。只读、不联网，几秒钟。

依次看：最近一次定时作业和它的结论 → 定时作业有没有按时（E520）→ 数据截至哪天 → 依赖（E400）→ 写锁（E300）
→ 上次更新没完成（E301）→ 看板刷新了没有（E500）→ 磁盘（E310）→ 来源纯度（E205）→ 校验失败的表（E200）。
数据类的问题（取数失败、迟到、改动超阈值……）沿用最近一次作业的结论，提醒也带上；上面按现状看的几种，
作业因此停下而现在已经好了的，记一条提醒（这一档没做完，下一档会接着做）。
最后一行按约定（ops/protocol.py）。判断和作业、诊断用的是同一套（ops/faults.py）。
"""
import argparse
import datetime as dt
import os

from eaqs_db import paths
from . import faults
from .faults import BJ, Finding
from .protocol import human, line

# 这几种看现状，不沿用作业当时的结论（定时器按时没有，下面 cadence 按作业记录重新数）
RECHECKED = {"E300", "E301", "E310", "E205", "E400", "E500", "E520"}


def assess(root, now):
    """→ (给人看的行 [(级别, 文字)], Finding 列表)。"""
    from eaqs_db.files import load
    rows, found = [], []
    records = faults.history(root)
    env = faults.environment(root, now)
    codes = {f.code for f in env}
    if records:
        last = records[-1]
        when = dt.datetime.fromisoformat(last["started"]).astimezone(BJ)
        name = {"evening": "晚档", "late": "补档", "morning": "晨档"}.get(last.get("slot"), last.get("slot"))
        rows.append(("通过" if last.get("ending") == "OK" else "提醒",
                     f"最近一次作业：{when:%m-%d %H:%M}（北京时间）{name}，{last.get('verdict', '—')}；{last.get('line', '')}"))
        cleared = None
        for f in last.get("findings") or []:
            code, level = f.get("code"), f.get("level")
            if level not in ("human", "next", "warn"):
                continue
            if code in RECHECKED:
                # 依赖、写锁、上次没完成、磁盘、来源纯度、看板按现状重新看（下面 environment）。作业因此停下、
                # 现在已经好了的，仍提醒一句：这一档没做完的事，每天报告的最后一行里要看得到（下一档作业会接着做）
                if level != "warn" and code not in codes and cleared is None:
                    cleared = Finding(code, "warn", f"最近一次作业报了 {code}（{f.get('text', '')[:80]}），现在已经没有这个问题")
                continue
            if code == "E200" and level == "human":
                continue  # 校验失败按现状重新数（下面 check_problems），不重复报
            # 数据类的问题沿用作业的结论，提醒也带上（每天报告的最后一行里看得到，例如迟到 E140）
            found.append(Finding(code, level, "最近一次作业：" + f.get("text", ""),
                                 tables=f.get("tables") or [], command=f.get("command") or ""))
        if cleared:
            found.append(cleared)
            rows.append(("提醒", cleared.text))
        late = faults.cadence(records, now)
        if late:
            found.append(late)
            rows.append(("失败" if late.level == "human" else "提醒", late.text))
        else:
            rows.append(("通过", "定时作业按时（上次作业之后没有该叫没叫的）"))
    else:
        rows.append(("提醒", "还没有定时作业的记录（定时器装了吗？Linux 上用 eaqs timers status 看）"))
    status = load(root / "_status/status.json", {}) or {}
    upd = status.get("last_update") or {}
    rows.append(("通过", f"数据截至 {upd.get('end') or '—'}；最近一次更新 {upd.get('utc') or '—'}（UTC），"
                         f"{'成功' if upd.get('ok') else '没成功' if upd.get('ok') is False else '—'}"))
    found += env
    if "E300" not in codes:
        rows.append(("通过", "写锁空闲"))
    if "E500" not in codes:
        rows.append(("通过", faults.site_fresh(root)[1]))
    if "E310" not in codes:
        from eaqs_db.files import disk
        rows.append(("通过", f"磁盘可用 {disk(root) / 1e9:.1f} GB（停线 {paths.stop_gb():g} GB）"))
    for f in env:
        rows.append(({"human": "失败", "next": "失败", "warn": "提醒", "info": "提醒"}[f.level], f"{f.code} {f.text}"))
    _, fails, warns, _ = faults.check_problems(root)
    if fails:
        found.append(Finding("E200", "human", f"{len(fails)} 张表校验失败：{'、'.join(sorted(fails)[:5])}"
                                              f"（eaqs status --table <表> 看原因）", tables=sorted(fails)))
        rows.append(("失败", found[-1].text))
    else:
        rows.append(("通过", f"校验：没有失败的表（提醒 {len(warns)} 张）"))
    return rows, sorted(found, key=lambda f: (-faults.RANK[f.level], f.code))


def main(argv, now=None):
    p = argparse.ArgumentParser(prog="eaqs health", description="一眼看现在好不好：最近一次作业、定时器、写锁、看板、磁盘")
    p.parse_args(argv)
    env = os.environ.get("EAQS_DB_DIR")
    if env is not None and not os.path.isabs(env):
        return human("E401", "环境变量 EAQS_DB_DIR 须为绝对路径")
    try:
        root = paths.data_root()
    except ValueError as exc:
        return human("E401", f"配置有误：{exc}")
    if not (root / "_status/status.json").is_file():
        return human("E401", f"数据根 {paths.relative(root)} 不完整（没有 _status/status.json），先用 eaqs doctor 查")
    now = (now or dt.datetime.now(BJ)).astimezone(BJ)
    print(f"EAQS-db 健康检查（北京时间 {now:%m-%d %H:%M}，数据根 {paths.relative(root)}）", flush=True)
    rows, found = assess(root, now)
    for level, text in rows:
        line(level, text)
    code, last = faults.ending(found, "health 正常")
    print(last, flush=True)
    return code
