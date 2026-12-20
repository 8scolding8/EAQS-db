"""eaqs diagnose：出问题时看是哪一种（第二版计划第十节）。只读、不联网。

读最近一次定时作业（没有作业就读最近一次更新）以来的运行记录、检查点、调用日志，加上校验结果和现状
（写锁、上次没完成、磁盘、来源纯度、登记表、看板），按故障码（ops/errors.toml）逐条列出：
码和级别、证据（tushare 原话、哪些表、多少次）、怎么查、怎么解决、什么时候找人。
最后一行是最要紧的一条：找人（EAQS HUMAN）优先，其次照做（EAQS NEXT），都没有就是 EAQS OK。
「要不要找人」的升级规则和作业用的是同一套（ops/faults.py），作业的结论和事后诊断的结论一致。
"""
import argparse
import datetime as dt
import os

from eaqs_db import paths
from . import faults
from .faults import BJ, Finding
from .protocol import human


def window(root):
    """→ (这次看的运行记录, 当前作业记录或 None, 更早的作业记录, 起点 UTC)。"""
    from eaqs_db.overview import history as runs_history
    records = faults.history(root)
    runs = [r for r in runs_history(root) if r.get("command") == "update"]
    if records:
        current = records[-1]
        since = current.get("started_utc") or ""
        picked = [r for r in runs if r.get("utc", "") >= since]
        return picked, current, records[:-1], since
    picked = runs[-1:]
    return picked, None, [], (picked[0].get("utc", "") if picked else "")


def assess(root, now):
    """→ (说明行, Finding 列表)。"""
    picked, current, past, since = window(root)
    notes = []
    if current:
        when = dt.datetime.fromisoformat(current["started"]).astimezone(BJ)
        notes.append(f"看最近一次作业：{when:%m-%d %H:%M}（北京时间）{current.get('slot')}，"
                     f"结论「{current.get('line', '')}」；那之后的更新 {len(picked)} 次")
    elif picked:
        notes.append(f"还没有定时作业的记录，看最近一次更新：截至 {picked[0].get('end')}，{picked[0].get('state')}")
    else:
        notes.append("还没有更新记录")
    last = {}
    for r in picked:
        last[r.get("tag")] = r
    problems = {}
    for r in last.values():
        if r.get("state") != "done":
            problems.update(faults.run_failures(root, r))
    star = ((current or {}).get("problems") or {}).get("*") or []
    if star:
        problems.setdefault("*", (star[0], f"作业确认交易日或开始更新时就失败了（原话见作业日志 {current.get('log', '')}）"))
    late, fails, warns, empty = faults.check_problems(root)
    me = dict(slot=(current or {}).get("slot"), date=(current or {}).get("date", ""),
              late={k: dict(due=v["due"], last=v["last"]) for k, v in late.items()})
    found = faults.judge(problems, late, fails, warns, faults.revision_problems(root, list(last.values())), me, past)
    counts, messages, apis = faults.call_summary(root, since) if since else ({}, {}, {})
    for f in found:  # 调用日志里的原话作为证据
        state = {"E102": "denied", "E111": "quota", "E110": "minute", "E120": "network", "E121": "error"}.get(f.code)
        if state and counts.get(state):
            said = "；".join(f"「{m[:120]}」{n} 次" for m, n in messages[state].most_common(3))
            f.evidence.append(f"调用日志：{counts[state]} 次，接口 {'、'.join(sorted(a for a in apis[state] if a)[:8])}；原话 {said}")
    if counts.get("minute") and not any(f.code == "E110" for f in found):
        found.append(Finding("E110", "info", f"限流 {counts['minute']} 次，程序已自动等待并降速（不用处理）"))
    if empty:
        found.append(Finding("E141", "info", f"{len(empty)} 张表有请求过但来源为空的单位（不算停更）", tables=sorted(empty)))
    found += faults.environment(root, now)
    try:
        from sources import RegistryError, check
        check(root=root)
    except RegistryError as exc:
        found.append(Finding("E206", "human", "来源登记表不合规：" + "；".join(exc.problems[:3]), list(exc.problems)))
    return notes, sorted(found, key=lambda f: (-faults.RANK[f.level], f.code))


def main(argv, now=None):
    p = argparse.ArgumentParser(prog="eaqs diagnose", description="按故障码列出最近的问题：证据、怎么查、怎么解决、什么时候找人")
    p.parse_args(argv)
    env = os.environ.get("EAQS_DB_DIR")
    if env is not None and not os.path.isabs(env):
        return human("E401", "环境变量 EAQS_DB_DIR 须为绝对路径")
    try:
        root = paths.data_root()
    except ValueError as exc:
        return human("E401", f"配置有误：{exc}")
    if not (root / "_log").is_dir():
        return human("E401", f"数据根 {paths.relative(root)} 不完整（没有 _log/），先用 eaqs doctor 查")
    now = (now or dt.datetime.now(BJ)).astimezone(BJ)
    print(f"EAQS-db 诊断（数据根 {paths.relative(root)}）", flush=True)
    notes, found = assess(root, now)
    for n in notes:
        print("  " + n, flush=True)
    if not found:
        print("  没有发现故障", flush=True)
    for f in found:
        entry = faults.table()[f.code]
        print(f"  {f.line()}", flush=True)
        for e in f.evidence[:8]:
            print(f"      证据  {e}", flush=True)
        if len(f.evidence) > 8:
            print(f"      证据  ……共 {len(f.evidence)} 条", flush=True)
        print(f"      怎么查  {entry['check']}", flush=True)
        print(f"      怎么办  {entry['fix']}；程序自动做的：{entry['auto']}；找人：{entry['escalate']}", flush=True)
    code, last = faults.ending(found, "diagnose：没有要人处理的故障")
    print(last, flush=True)
    return code
