"""Shared read boundary and one audit event per public call."""
from contextvars import ContextVar
from datetime import datetime, timezone
from functools import wraps
import hashlib
import inspect
import json
import os
from pathlib import Path
import re
import stat
import sys
import threading
import time
from typing import Any, TYPE_CHECKING

import pandas as pd
pd.set_option("compute.use_numexpr", False)
import pyarrow.parquet as pq

from eaqs_db import paths  # 纯标准库的路径模块；取数包与采集包的其余部分仍互不依赖
from . import _access as access

if TYPE_CHECKING:
    from ._mcp import _Reply

_tables: ContextVar[set[str] | None] = ContextVar("catalog_tables", default=None)
# The MCP adapter installs one reply budget for the lifetime of a call.
# Direct Python callers do not need an MCP dependency or a wire format.
service_reply: ContextVar["_Reply | None"] = ContextVar("service_reply", default=None)
_audit_lock = threading.Lock()


def number(key, default, minimum, maximum, cast=int):
    try:
        value = cast(os.environ.get(key, str(default)))
    except (TypeError, ValueError, OverflowError):
        value = None
    if value is None or not minimum <= value <= maximum:
        raise QueryError(f"{key} 超出允许范围")
    return value


class QueryError(ValueError):
    """Safe for presentation to a caller."""


def utc(stamp=None):
    instant = (datetime.now(timezone.utc) if stamp is None
               else datetime.fromtimestamp(stamp, timezone.utc))
    return instant.isoformat(timespec="milliseconds")


def redirected(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0)
                                             & stat.FILE_ATTRIBUTE_REPARSE_POINT)


# 没设环境变量时的默认位置（相对包根，见 eaqs_db/paths.py）。设了空字符串仍按错误处理；
# 只有审计日志目录允许设成空字符串来关闭日志（沿用原行为）。
_RUNTIME_DEFAULTS = {"EAQS_DB_EXPORT_DIR": "exports", "EAQS_DB_API_LOG_DIR": "logs"}


def _default(name):
    try:
        if name == "EAQS_DB_DIR":
            return paths.data_root()
        return paths.runtime(_RUNTIME_DEFAULTS[name])
    except ValueError as exc:
        raise QueryError(f"配置有误：{exc}") from None


def configured(name):
    value = os.environ.get(name)
    if value is None and (name == "EAQS_DB_DIR" or name in _RUNTIME_DEFAULTS):
        value = str(_default(name))
    if not value:
        raise QueryError(f"请设置 {name} 为独立的本地绝对目录")
    path = Path(value)
    if (value.startswith(("//", "\\")) or not path.is_absolute()
            or ".." in path.parts or any(p.rstrip(" .") != p for p in path.parts[1:])):
        raise QueryError(f"{name} 需要本地绝对目录")
    if any(redirected(p) for p in (*reversed(path.parents), path)):
        raise QueryError(f"{name} 不允许目录重定向")
    return path.resolve()


def root():
    path = configured("EAQS_DB_DIR")
    if not path.is_dir():
        raise QueryError("数据根不存在，请检查 EAQS_DB_DIR 或 config 的 paths.db")
    return path


def external(name, *, create=True):
    target = configured(name)
    if target.is_relative_to(root()):
        raise QueryError(f"{name} 必须在数据根以外")
    if create:
        target.mkdir(parents=True, exist_ok=True)
    return target


def source(base, relative):
    # relative originates from a constant or a validated manifest entry.
    parts = Path(relative)
    if parts.anchor or ".." in parts.parts or ":" in str(relative):
        raise QueryError("拒绝无效的登记文件路径")
    path = base
    for part in parts.parts:
        path /= part
        if redirected(path):
            raise QueryError("拒绝重定向的数据路径")
    try:
        info = path.lstat()
    except OSError:
        raise QueryError("数据目录或登记文件缺失，请核对目录与清单") from None
    if not stat.S_ISREG(info.st_mode) or not path.resolve().is_relative_to(base):
        raise QueryError("数据目录或登记文件缺失，请核对目录与清单")
    if info.st_nlink != 1:
        raise QueryError("拒绝硬链接文件，要求每个登记文件只有一个链接")
    return path


def identifier(value):
    if type(value) is not str or not re.fullmatch("[A-Za-z0-9_]+", value):
        raise QueryError("表名或列名非法，只允许数据目录中的标识符")
    return value


def table_id(value):
    """数据集编号：tushare 的表是接口名（daily）；其他来源写成「来源.名称」（eastmoney.cn_bond_10y）。"""
    if type(value) is not str or not re.fullmatch(r"[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)?", value):
        raise QueryError("表名非法：tushare 的表用接口名，其他来源写成「来源.名称」")
    return value


def failover_notice(record):
    """换源期间（数据目录的 failover_to、seam 两列有值）的提示；平时为 None。"""
    standby = record.get("failover_to") or ""
    seam = record.get("seam") or ""
    if not standby or not re.fullmatch("[0-9]{8}", seam):
        return None
    day = f"{seam[:4]}-{seam[4:6]}-{seam[6:]}"
    return f"tushare 自 {day} 起不可用，{day} 起为备用源 {standby}（临时）"


def catalog(base):
    rows = pq.ParquetFile(source(base, "catalog/tables.parquet")).read().to_pylist()
    index = {table_id(row["api"]): row for row in rows}
    if len(index) != len(rows):
        raise QueryError("数据目录有重复表名")
    # 第十二节「能看什么」：调用者看不到的数据集当作没登记（不透露它存在）。本机直接调用时全都能看。
    who = access.current()
    if not who.full:
        index = {k: v for k, v in index.items() if who.sees(v.get("visibility"))}
    return index


def definition(base, table):
    record = catalog(base).get(table_id(table))
    if record is None:
        raise QueryError("数据目录未登记此表")
    touched = _tables.get()
    if touched is not None:
        touched.add(record["api"])
    fields = pq.read_table(source(base, "catalog/fields.parquet"), partitioning=None,
                           filters=[("api", "=", record["api"])]).to_pylist()
    fields.sort(key=lambda field: field["ordinal"])
    names = {identifier(field["field"]) for field in fields}
    keys = [key.strip() for key in record["key"].split("+")]
    date = record["date"] if record["mode"] != "snapshot" else None
    if date in ("无", ""):
        date = None
    if (not fields or len(names) != len(fields) or not set(keys) <= names
            or (date and date not in names)):
        raise QueryError("数据目录的字段、主键或日期列不一致")
    out = dict(record, fields=fields, primary_key=keys, date_field=date)
    notice = failover_notice(record)
    if notice:
        out["notice"] = notice
    return out


def as_frame_or_dict(frame, meta, as_dataframe):
    if type(as_dataframe) is not bool:
        raise QueryError("as_dataframe 必须是布尔值")
    if as_dataframe:
        frame.attrs.update(meta)
        return frame
    # No JSON text round-trip: keep full float precision and integer values.
    clean = frame.astype(object).where(frame.notna(), None)
    clean = clean.replace([float("inf"), float("-inf")], None)
    return dict(meta, columns=list(frame.columns), rows=clean.to_dict("records"))


def audit_warning():
    # The server disables general-purpose logging. Only a fixed code goes to stderr.
    print("AUDIT_WRITE_FAILED", file=sys.stderr, flush=True)


def _open_log(*, counters=False):
    if os.environ.get("EAQS_DB_API_LOG_DIR") == "":
        return  # 显式设成空字符串才关闭审计日志；没设时写到 runtime/logs
    try:
        name = "eaqs_rejections.jsonl" if counters else "eaqs_api.jsonl"
        path = external("EAQS_DB_API_LOG_DIR") / name
        if redirected(path) or (path.exists() and (not path.is_file() or path.stat().st_nlink != 1)):
            raise QueryError("拒绝不安全的日志文件")
        return path.open("a", encoding="utf-8")
    except Exception:
        audit_warning()
        raise


def write_event(stream, entry):
    line = json.dumps(entry, ensure_ascii=False, allow_nan=False) + "\n"
    with _audit_lock:
        if stream.write(line) != len(line):
            raise OSError("incomplete audit record")
        stream.flush()


def _audit(stream, function, params, result, elapsed, tables):
    summary: dict[str, object] = {"provided": sorted(k for k, v in params.items() if v is not None)}
    summary["tables"] = sorted(tables)
    sql = params.get("sql")
    if isinstance(sql, str):
        summary["sql_length"] = len(sql)
        summary["sql_sha256"] = hashlib.sha256(sql.encode("utf-8", "surrogatepass")).hexdigest()
    for key in ("codes", "fields"):
        value = params.get(key)
        if isinstance(value, (tuple, list, str)):
            summary[key + "_count"] = 1 if isinstance(value, str) else len(value)
    if type(params.get("limit")) is int:
        summary["limit"] = params["limit"]
    if isinstance(result, pd.DataFrame):
        size, rejected = len(result), result.attrs.get("truncated", False)
    elif isinstance(result, dict):
        rows = result.get("rows")
        size = len(rows) if isinstance(rows, list) else rows if isinstance(rows, int) and function == "export" else 1
        rejected = result.get("truncated", False)
    else:
        size, rejected = 0, True
    who = access.current()
    # 第十二节「留痕」：谁、何时、哪个入口、读了哪些表、多少行；查询的具体值不记（SQL 只记长度和摘要）
    entry = dict(utc=utc(), function=function, tool=function, params=summary, returned_rows=size,
                 elapsed_ms=round(elapsed * 1000, 3), rejected=rejected, who=who.who, entry=who.entry)
    write_event(stream, entry)


def public(function):
    signature = inspect.signature(function)

    @wraps(function)
    def call(*args, **kwargs):
        started = time.perf_counter()
        params: dict[str, Any] = {}
        result, stream = None, None
        tables: set[str] = set()
        token = _tables.set(tables)
        try:
            stream = _open_log()
            try:
                params = signature.bind(*args, **kwargs).arguments
            except TypeError:
                raise QueryError("参数缺失或不受支持") from None
            result = function(*args, **kwargs)
            reply = service_reply.get()
            if reply is not None:
                result = reply.prepare(result)
            return result
        except QueryError:
            raise
        except Exception:
            raise QueryError("读取或处理失败，请检查数据目录、清单、文件及目录权限") from None
        finally:
            _tables.reset(token)
            if stream is not None:
                try:
                    with stream:
                        _audit(stream, function.__name__, params, result, time.perf_counter() - started, tables)
                except Exception:
                    audit_warning()
                    if result is not None:
                        raise QueryError("操作已执行但审计日志未写入，请先核对结果和日志目录") from None
    return call
