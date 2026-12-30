"""Durable request identity, machine-readable and operator-facing reports."""
import time
import re
from .files import load,save,atomic
from .catalog import SPECS
from .schedule import reports


def begin_update(log,apis,end,start,force,morning,weekly_days):
    request=dict(apis=sorted(apis),end=end,start=start,force=sorted(force),morning=morning,weekly_days=weekly_days)
    path=log/"pending-update.json"
    prior=load(path,{})
    if prior.get("request")==request:
        if not re.fullmatch(r"updates/[0-9]+",prior["tag"]):
            raise ValueError("更新检查点路径不合法")
        if "ended" in prior:  # 这一次重新开始：跑到一半被停掉的话，要能看出来（不再是「跑完了」）
            save(path,dict(request=request,tag=prior["tag"]))
        return prior["tag"]
    tag="updates/"+str(time.time_ns())
    save(path,dict(request=request,tag=tag))
    return tag


def end_update(log,rec,ended):
    """这次更新跑到了最后，但没全部做完（有表失败，或暂停）：检查点留给下一档接着做，同时记下「跑完了」。
    检查（health、doctor）据此区分两种情况：跑完、有表没取成（各表的故障码由作业另报，下一档接着取）；
    跑到一半被停掉（E301，照做 update 从检查点续上）。"""
    path=log/"pending-update.json"
    prior=load(path,{})
    if prior.get("tag")==rec["tag"]:
        save(path,dict(prior,ended=ended,state=rec["state"],fails=sorted(rec["fails"])))


def finish_update(log,rec,apis,states,checks,morning):
    tables={}
    financial=0.
    totals=dict(added=0,changed=0,withdrawn=0,timestamp_rows=0)
    lines=[]
    out=log/"reports"/rec["tag"].split("/")[-1]
    previous_attempt=out.with_suffix(".json").exists()
    if previous_attempt or out.with_suffix(".txt").exists():
        out=out.with_name(out.name+"-"+str(time.time_ns()))
    for api in apis:
        s=states.get(api,{})
        accounted=previous_attempt and s.get("reused",False)
        stats=s.get("stats",{}) if s.get("state")=="done" and not accounted else {}
        metrics={k:int(stats.get(k,0)) for k in totals}
        for k in totals:
            totals[k]+=metrics[k]
        state=s.get("state","skipped" if api in rec["skipped"] else "failed" if api in rec["fails"] else "paused")
        sec=s.get("run_secs",s.get("duration",s.get("secs",0)))
        calls=s.get("run_calls",0)
        if api=="trade_cal":
            calls+=rec["phases"].get("resolve_calendar",{}).get("calls",0)
        if reports(SPECS[api]):
            financial+=sec
        why=rec["skipped"].get(api) or s.get("detail") or ("依赖失败" if api in rec["fails"] else rec["detail"] if not s else "")
        if s.get("reused"):
            why="沿用本批已完成检查点"
        warnings=s.get("warnings",[])
        tier=s.get("tier","未执行")
        tables[api]=dict(state=state,tier=tier,calls=calls,secs=sec,reason=why,warnings=warnings,
                         quality=checks[api]["level"],**metrics)
        lines.append(f"{api} {tier} {state} {calls} 次 {sec:.3f} 秒，新增 {metrics['added']} 行，改 {metrics['changed']} 格，"
                     f"来源已撤 {metrics['withdrawn']} 行，计算日期更新 {metrics['timestamp_rows']} 行 {why} {' '.join(warnings)}".rstrip())
    rec.update(**totals,revised_cells=totals["changed"],revisions=totals["changed"],
               mode="晨档" if morning else "晚档",financial_secs=round(financial,4),
               report=out.relative_to(log).as_posix()+".json")
    save(out.with_suffix(".json"),dict(rec,tables=tables))
    head=(f"{rec['mode']} 更新至 {rec['end']}，{rec['state']}，共 {rec['calls']} 次，"
          f"采集与收尾 {rec['secs']} 秒，财报表累计 {financial:.3f} 秒（含并行重叠）")
    with atomic(out.with_suffix(".txt")) as temp:
        temp.write_text("\n".join([head,*lines])+"\n",encoding="utf-8")
