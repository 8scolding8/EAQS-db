"""换源：eaqs failover open / close / status（第二版计划 3.2 第 6、7 条，3.3；S2）。

- 取数失败不等于换源，程序不会自己换源。只有这条命令、写明原因和批准人，备用源的数据才进对外读数：
    eaqs failover open <tushare 表> --to <备用源> --from <YYYYMMDD> --reason <原因> --approved-by <姓名>
- 换源期间对外读到的是「接缝日之前 tushare，接缝日起备用源」，每行带来源标记 _src；数据目录的 seam、
  failover_to 两列，校验结果、状态页、看板和取数结果都带同一句提示：
  「tushare 自 X 起不可用，X 起为备用源 ××（临时）」。
- 恢复：eaqs failover close <tushare 表> [--approved-by <姓名>]。备用源顶过的每一天 tushare 都要先补回来，
  缺的话停下并给出补取命令；补齐了就出一份「备用源对 tushare」逐值对账表（_log/failover/），
  对外读数回到纯 tushare。备用源那段仍留在 standby/ 作留痕，不删。
- 记录：当前状态 _log/failover.json；全部历史 _log/failover-history.jsonl（只追加）。
"""
import datetime as dt
import json

import numpy as np
import pandas as pd
pd.set_option("compute.use_numexpr", False)
import pyarrow.parquet as pq

from .catalog import SPECS
from .client import utc
from .files import atomic, load, save
from .layout import folder, src_tag
from .store import partition_date

STATE = "_log/failover.json"
HISTORY = "_log/failover-history.jsonl"


class FailoverError(ValueError):
    """换源命令停下的原因，可以直接给人看。next 是建议先执行的一条命令（没有为 None）。"""

    def __init__(self, message, next=None):
        super().__init__(message)
        self.next = next


def day(text):
    return f"{text[:4]}-{text[4:6]}-{text[6:]}" if len(text) == 8 else text


def notice(dataset, switch):
    """各处共用的一句提示：校验结果、状态页、看板与取数函数、MCP（eaqs_api._core.failover_notice）逐字相同。
    批准人、原因另记在换源记录里（failover status、看板「来源与修订」）。"""
    start = day(switch["from"])
    return f"tushare 自 {start} 起不可用，{start} 起为备用源 {switch['standby']}（临时）"


def state(root):
    return load(root / STATE, {})


def _history(root, record):
    path = root / HISTORY
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as h:
        h.write(json.dumps(record, ensure_ascii=False) + "\n")


def dates_from(files, column, start):
    """这些分区里 column >= start 的不同日期（排好序）。"""
    out = set()
    for f in files:
        values = pq.read_table(f, columns=[column])[column].to_pylist()
        out.update(v for v in values if v is not None and v >= start)
    return sorted(out)


def open_switch(root, reg, dataset, to, start, reason, approved_by, *, now=None):
    from sources import STANDBY
    if dataset not in SPECS:
        raise FailoverError(f"{dataset} 不是 tushare 的表：换源只用于 tushare 的表")
    ident = f"{to}.{dataset}"
    item = reg.get(ident)
    if not item or item["role"] != STANDBY or item.get("backs") != dataset:
        raise FailoverError(f"{ident} 没有在来源登记表登记为 {dataset} 的备用源")
    reason, approved_by = (reason or "").strip(), (approved_by or "").strip()
    if not reason or not approved_by:
        raise FailoverError("要写 --reason（为什么换）和 --approved-by（谁批准的）")
    current = state(root)
    if dataset in current:
        old = current[dataset]
        raise FailoverError(f"{dataset} 已在换源中（自 {day(old['from'])} 起用 {old['standby']}），要改先 close")
    column = partition_date(SPECS[dataset])
    if not column:
        raise FailoverError(f"{dataset} 是快照表，没有日期，不能按接缝日换源")
    files = sorted(folder(root, ident, standby=True).glob("*.parquet"))
    days = dates_from(files, column, start)
    if not days:
        raise FailoverError(f"备用库 {folder(root, ident, True).relative_to(root).as_posix()} 在 {day(start)} 及以后没有数据")
    now = now or utc()
    switch = {"standby": ident, "to": to, "source_name": reg.source_name(to), "from": start,
              "reason": reason, "approved_by": approved_by, "opened_utc": now}
    switch["notice"] = notice(dataset, switch)
    current[dataset] = switch
    save(root / STATE, dict(sorted(current.items())))
    _history(root, dict(event="open", dataset=dataset, utc=now, **switch))
    return dict(switch, standby_days=len(days), first=days[0], last=days[-1])


def _frame(files, column, days, fields):
    parts = []
    for f in files:
        names = pq.ParquetFile(f).schema_arrow.names
        t = pq.read_table(f, columns=[k for k in fields if k in names], filters=[(column, "in", days)])
        parts.append(t.to_pandas())
    if not parts:
        return pd.DataFrame(columns=fields)
    return pd.concat(parts, ignore_index=True)


def reconcile(root, dataset, switch, days, *, now):
    """备用源对 tushare 逐值对账：接缝日起备用源顶过的日子，按主键对上，逐字段比。"""
    spec = SPECS[dataset]
    column = partition_date(spec)
    key = list(spec["key"])
    standby_files = sorted(folder(root, switch["standby"], standby=True).glob("*.parquet"))
    tushare_files = sorted(folder(root, dataset).glob("*.parquet"))
    standby_names = set().union(*(pq.ParquetFile(f).schema_arrow.names for f in standby_files))
    fields = [k for k in spec["types"] if k in standby_names and k not in key and k != column]
    keys = list(dict.fromkeys([*key, column]))
    t = _frame(tushare_files, column, days, [*keys, *fields])
    s = _frame(standby_files, column, days, [*keys, *fields])
    both = t.merge(s, on=keys, how="outer", suffixes=("_tushare", "_standby"), indicator=True)
    rows, per_field = [], {}
    matched = both[both["_merge"] == "both"]
    for k in fields:
        a, b = matched[k + "_tushare"], matched[k + "_standby"]
        same = (a == b) | (a.isna() & b.isna())
        numeric = spec["types"][k] != "str"
        diff = (pd.to_numeric(b, errors="coerce") - pd.to_numeric(a, errors="coerce")) if numeric else None
        per_field[k] = dict(compared=int(len(matched)), equal=int(same.sum()), differ=int((~same).sum()),
                            max_abs_diff=(None if diff is None or diff.abs().isna().all()
                                          else float(diff.abs().max())))
        part = matched[keys].copy()
        part["field"] = k
        part["tushare"] = a.astype(object).where(a.notna(), None).to_numpy()
        part["standby"] = b.astype(object).where(b.notna(), None).to_numpy()
        part["same"] = np.where(same, "是", "否")
        part["diff"] = diff.to_numpy() if diff is not None else None
        rows.append(part)
    table = pd.concat(rows, ignore_index=True) if rows else pd.DataFrame(columns=[*keys, "field"])
    stamp = dt.datetime.fromisoformat(now).strftime("%Y%m%dT%H%M%SZ")
    base = root / "_log/failover" / f"{dataset}_{stamp}"
    csv = base.with_name(base.name + "_reconcile.csv")
    with atomic(csv) as tmp:
        table.to_csv(tmp, index=False, encoding="utf-8-sig")
    summary = dict(dataset=dataset, standby=switch["standby"], **{"from": switch["from"]}, days=len(days),
                   first=days[0] if days else None, last=days[-1] if days else None,
                   tushare_rows=int(len(t)), standby_rows=int(len(s)), matched_keys=int(len(matched)),
                   only_tushare=int((both["_merge"] == "left_only").sum()),
                   only_standby=int((both["_merge"] == "right_only").sum()), fields=per_field,
                   csv=csv.relative_to(root).as_posix(), utc=now)
    save(base.with_name(base.name + "_reconcile.json"), summary)
    return summary


def close_switch(root, dataset, approved_by=None, *, now=None):
    current = state(root)
    switch = current.get(dataset)
    if not switch:
        raise FailoverError(f"{dataset} 不在换源中")
    column = partition_date(SPECS[dataset])
    needed = dates_from(sorted(folder(root, switch["standby"], standby=True).glob("*.parquet")), column, switch["from"])
    have = set(dates_from(sorted(folder(root, dataset).glob("*.parquet")), column, switch["from"]))
    lacking = [d for d in needed if d not in have]
    if lacking:
        span = day(lacking[0]) + ("" if len(lacking) == 1 else " 至 " + day(lacking[-1]))
        raise FailoverError(f"tushare 还缺备用源顶过的 {len(lacking)} 天（{span}），补回来才能恢复",
                            next=f"update --apis {dataset} --start {lacking[0]}")
    now = now or utc()
    summary = reconcile(root, dataset, switch, needed, now=now)
    del current[dataset]
    save(root / STATE, dict(sorted(current.items())))
    _history(root, dict(event="close", dataset=dataset, utc=now, approved_by=(approved_by or "").strip() or None,
                        standby=switch["standby"], **{"from": switch["from"]}, reconcile=summary["csv"],
                        matched_keys=summary["matched_keys"]))
    return summary


def refresh_all(root):
    """换源状态变了：重建数据目录、校验、状态页和看板（含看板网页读的站点数据，换源、恢复后网页马上跟着变）。"""
    from .dashboard import render
    from .overview import reference_date, status
    from .refresh import refresh
    from .site import build, ready
    end = reference_date(root) or dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d")
    refresh(root, end, {})
    status(root, end=end)
    render(root)
    if ready(root):
        build(root)


def tag(dataset, switch):
    """换源期间对外读数的两段：(tushare 的来源标记, 备用源的来源标记, 接缝日)。"""
    return "tushare/" + dataset, src_tag(switch["standby"]), switch["from"]
