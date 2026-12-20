"""EAQS-db 只读取数：数据根取 config 的 paths.db，或绝对路径的环境变量 EAQS_DB_DIR。"""
import hashlib
import json
import pandas as pd
pd.set_option("compute.use_numexpr", False)

from ._core import (QueryError, access, as_frame_or_dict, catalog, definition, public,
                    root, source, utc)
from ._query import get_data
from ._prices import get_prices
from ._export import export, cleanup_exports
from ._sql import query

__all__ = ["list_tables", "describe_table", "data_status", "get_data", "get_prices",
           "query", "export", "cleanup_exports", "QueryError"]

_LEVELS = {"OK": "通过", "WARN": "告警", "FAIL": "失败", "未下载": "没有数据"}


def _checks(base):
    return json.loads(source(base, "_log/checks.json").read_bytes())


def _check_run(base):
    """最近一次校验的运行记录；缺失或与当前 checks.json 的摘要不符时返回空。"""
    try:
        run = json.loads(source(base, "_log/check-run.json").read_bytes())
        current = hashlib.sha256(source(base, "_log/checks.json").read_bytes()).hexdigest()
    except (QueryError, ValueError):
        return {}
    return run if isinstance(run, dict) and run.get("checks_sha256") == current else {}


def _level(checks, api):
    level = checks.get(api, {}).get("level")
    if level not in _LEVELS:
        raise QueryError("校验记录缺失或状态未知，无法判定")
    return level


@public
def list_tables(group=None, keyword=None, with_data=None, *, as_dataframe=False):
    """List registered tables, filtered by exact group, literal keyword and data availability."""
    if (any(v is not None and type(v) is not str for v in (group, keyword))
            or (with_data is not None and type(with_data) is not bool)):
        raise QueryError("group、keyword 需为字符串，with_data 需为布尔值")
    base = root()
    tables, checks = catalog(base), _checks(base)
    cols = ["api", "name", "group", "freq", "availability", "first_date", "last_date", "rows"]
    hits = []
    for api, row in sorted(tables.items()):
        if group is not None and row["group"] != group:
            continue
        if keyword and not any(keyword.casefold() in row[k].casefold() for k in ("api", "name")):
            continue
        if with_data is not None and bool(row["rows"]) != with_data:
            continue
        level = _level(checks, api)
        # 来源如实标出：主源 tushare / 替代源 / 用户上传（S2 之前的目录没有这两列，就是 tushare）
        hits.append(dict({k: row[k] for k in cols}, role=row.get("role", "主源"), source=row["source"],
                         check=level, check_label=_LEVELS[level]))
    frame = pd.DataFrame(hits, columns=cols + ["role", "source", "check", "check_label"]).astype({"rows": "Int64"})
    return as_frame_or_dict(frame, {"total_rows": len(hits), "truncated": False}, as_dataframe)


@public
def describe_table(table, *, as_dataframe=False):
    """Return field definitions, dates, primary key, sources and non-OK checks."""
    base = root()
    description = definition(base, table)
    checks = _checks(base)
    level = _level(checks, description["api"])
    item = checks[description["api"]]
    description.update(check=level, check_label=_LEVELS[level], reason=item.get("reason"),
                       issues=[x for x in item.get("issues", []) if x["level"] != "OK"])
    if type(as_dataframe) is not bool:
        raise QueryError("as_dataframe 必须是布尔值")
    if as_dataframe:
        frame = pd.DataFrame(description.pop("fields"))
        frame.attrs.update(description)
        return frame
    return description


@public
def data_status():
    """Report latest update and check run times from run records; check results are counted by table."""
    base = root()
    tables, checks = catalog(base), _checks(base)
    status = json.loads(source(base, "_status/status.json").read_bytes())
    summary = dict(tables=len(tables), ok=0, warn=0, fail=0, pending=0)
    problems = []
    for api, row in sorted(tables.items()):
        level = _level(checks, api)
        summary["pending" if level == "未下载" else level.lower()] += 1
        if level != "OK":
            reason = checks[api].get("reason") or row["availability"]
            problems.append(dict(api=api, check=level, reason=reason))
    run = _check_run(base)
    purity = run.get("purity") or {}
    full = access.current().full
    return dict(last_update_utc=(status.get("last_update") or {}).get("utc"),
                last_check_utc=run.get("utc"),
                last_check_source="_log/check-run.json" if run else "无校验运行记录",
                generated_utc=status.get("generated_utc"),
                summary=summary, problems=problems,
                # tushare 数据集混入其他来源的行数（应为 0）；没有校验记录时为 None。
                # 看不全三种可见范围的人：未登记来源的名单不给（同看板的站点总览），换源只列他能看的数据集
                purity=dict(tushare_foreign_rows=purity.get("tushare_foreign_rows"),
                            foreign_rows=purity.get("foreign_rows"),
                            unregistered=purity.get("unregistered", []) if full else []),
                failover=[dict(dataset=x.get("dataset"), notice=x.get("notice"))
                          for x in status.get("failover", [])
                          if full or x.get("dataset") in tables])
