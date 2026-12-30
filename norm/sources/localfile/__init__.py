"""文件型来源：按登记把原文件整理成入库约定的表（第二版计划 3.4「入库约定」）。

- 原文件支持 parquet、csv、xlsx；登记了几个文件就按顺序上下拼接；xlsx 读一页，或读全部页（页名用 "#sheet" 取）。
- 字段按登记改成英文名，原列名记在数据目录里；数值和单位不改。csv 里的数字按文本逐个转成浮点数
  （Python 的 float，与原文逐位对应），parquet 和 xlsx 里本来就是数字的原样保留。
- 日期列统一成 8 位文本（月度 6 位，季度如 2026Q3）；带时分秒的日期视为错误，不截断。
- 每行加 _src（来源/名称）和 _fetched_utc（采集时间）两列。
- 转不过来的格子、主键缺失或重复，都报错停下，不猜、不补、不去重。
"""
import datetime as dt
import math
from pathlib import Path
import re

import numpy as np
import pandas as pd
pd.set_option("compute.use_numexpr", False)
import pyarrow.parquet as pq

DAY = re.compile(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?:[ T]00:00(?::00(?:\.0+)?)?)?")
DAY8 = re.compile(r"(\d{4})(\d{2})(\d{2})")
MONTH = re.compile(r"(\d{4})-?(\d{2})")
DTYPES = {"str": "string", "float": "float64", "int": "Int64"}


class FileSourceError(ValueError):
    """原文件和登记对不上。说明可以直接给人看。"""


def _missing(v):
    return v is None or v is pd.NaT or (isinstance(v, float) and math.isnan(v)) or (
        isinstance(v, np.floating) and np.isnan(v)) or (isinstance(v, str) and not v.strip())


def missing(series):
    """空值掩码：NaN、None、NaT、空白文本都算空。"""
    mask = series.isna()
    if series.dtype == object or pd.api.types.is_string_dtype(series):
        mask |= series.astype("string").str.strip().eq("").fillna(False)
    return mask.astype(bool)


def _day(v, where):
    if isinstance(v, np.datetime64):
        v = pd.Timestamp(v)
    if isinstance(v, (pd.Timestamp, dt.datetime)):
        if (v.hour, v.minute, v.second, v.microsecond) != (0, 0, 0, 0) or getattr(v, "nanosecond", 0):
            raise FileSourceError(f"{where}：日期 {v} 带时分秒，不能当日期")
        return v.date() if isinstance(v, dt.datetime) else v.to_pydatetime().date()
    if isinstance(v, dt.date):
        return v
    if isinstance(v, str):
        text = v.strip()
        m = DAY.fullmatch(text) or DAY8.fullmatch(text)
        if m:
            try:
                return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            except ValueError:
                pass
    raise FileSourceError(f"{where}：{v!r} 不是日期")


def _period(v, convert, where):
    if convert == "month6" and isinstance(v, str):
        m = MONTH.fullmatch(v.strip())
        if m and 1 <= int(m.group(2)) <= 12:
            return m.group(1) + m.group(2)
    d = _day(v, where)
    if convert == "date8":
        return d.strftime("%Y%m%d")
    if convert == "month6":
        return d.strftime("%Y%m")
    return f"{d.year}Q{(d.month - 1) // 3 + 1}"


def _by_value(series, convert):
    """同一个值只转一次（日期、价格大量重复）。返回 object 序列，缺失为 None。"""
    values = series.astype(object)
    empty = missing(series).to_numpy()
    out = pd.Series([None] * len(values), index=values.index, dtype=object)
    present = values[~empty]
    if len(present):
        table = {v: convert(v) for v in pd.unique(present)}
        out[~empty] = present.map(table).to_numpy()
    return out


def _float(v, where):
    if isinstance(v, bool):
        raise FileSourceError(f"{where}：{v!r} 不是数字")
    if isinstance(v, (int, float, np.integer, np.floating)):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v.strip())
        except ValueError:
            pass
    raise FileSourceError(f"{where}：{v!r} 不是数字")


def _int(v, where):
    if isinstance(v, bool):
        raise FileSourceError(f"{where}：{v!r} 不是整数")
    if isinstance(v, (int, np.integer)):
        return int(v)
    if isinstance(v, str) and re.fullmatch(r"-?\d+", v.strip()):
        return int(v.strip())
    number = _float(v, where)
    if not number.is_integer():
        raise FileSourceError(f"{where}：{v!r} 不是整数")
    return int(number)


def _str(v):
    if isinstance(v, str):
        return v
    if isinstance(v, (float, np.floating)) and float(v).is_integer():
        return str(int(v))
    return str(v)


def convert(series, field, where):
    """一列原值 → 登记的类型。"""
    kind, conv = field["type"], field.get("convert")
    if conv:
        out = _by_value(series, lambda v: _period(v, conv, where))
        return out.astype("string")
    if kind == "str":
        return _by_value(series, _str).astype("string")
    if kind == "float":
        if pd.api.types.is_float_dtype(series) or pd.api.types.is_integer_dtype(series):
            return series.astype("float64")
        return _by_value(series, lambda v: _float(v, where)).astype("float64")
    return _by_value(series, lambda v: _int(v, where)).astype("Int64")


def files(item, folder):
    """(数据文件, 说明文件) 的绝对路径；folder 是导入目录（原文件的上级目录）或数据根里的留档目录。"""
    folder = Path(folder)
    spec = item["file"]
    data = [folder / p for p in spec["paths"]]
    docs = [folder / p for p in spec.get("docs", [])]
    return data, docs


def archived(item, archive):
    """留档目录里按文件名找原文件。"""
    archive = Path(archive)
    spec = item["file"]
    return ([archive / Path(p).name for p in spec["paths"]],
            [archive / Path(p).name for p in spec.get("docs", [])])


def _frames(path, spec):
    """一个原文件 → [(页名或 None, DataFrame)]，单元格保留原样。"""
    kind = spec["format"]
    if kind == "parquet":
        return [(None, pq.read_table(path).to_pandas())]
    if kind == "csv":
        return [(None, pd.read_csv(path, dtype=str, keep_default_na=False, na_values=[""],
                                   encoding=spec.get("encoding", "utf-8-sig")))]
    sheets = pd.read_excel(path, sheet_name=None if spec.get("sheets") == "*" else spec["sheet"],
                           header=0, dtype=object, engine="openpyxl")
    if isinstance(sheets, pd.DataFrame):
        return [(spec["sheet"], sheets)]
    skip = set(spec.get("skip_sheets", []))
    return [(name, frame) for name, frame in sheets.items() if name not in skip]


def _column(frame, sheet, source, where):
    if source == "#sheet":
        if sheet is None:
            raise FileSourceError(f"{where}：只有 xlsx 能用 #sheet")
        return pd.Series(sheet, index=frame.index, dtype=object)
    if re.fullmatch(r"#\d+", source):
        n = int(source[1:])
        if n >= frame.shape[1]:
            raise FileSourceError(f"{where}：原表只有 {frame.shape[1]} 列，没有第 {n + 1} 列")
        return frame.iloc[:, n]
    if source not in frame.columns:
        raise FileSourceError(f"{where}：原表没有列「{source}」（有：{'、'.join(map(str, frame.columns[:20]))}）")
    return frame[source]


def read(item, paths, fetched_utc=None):
    """按登记读原文件。返回 (表, 统计)。fetched = "ingest" 时 fetched_utc 必填。"""
    spec = item["file"]
    fields = item["fields"]
    parts = []
    stats = dict(files=len(paths), rows_read=0, blank_rows=0, null_rows=0)
    for path in paths:
        for sheet, frame in _frames(path, spec):
            label = Path(path).name + (f"「{sheet}」页" if sheet and spec.get("sheets") == "*" else "")
            stats["rows_read"] += len(frame)
            raw = {f["name"]: _column(frame, sheet, f["from"], f"{label} 字段 {f['name']}") for f in fields}
            real = [f["name"] for f in fields if f["from"] != "#sheet"]
            blank = pd.Series(True, index=frame.index)
            for name in real:
                blank &= missing(raw[name])
            stats["blank_rows"] += int(blank.sum())
            keep = ~blank
            columns = {}
            for f in fields:
                columns[f["name"]] = convert(raw[f["name"]][keep].reset_index(drop=True), f,
                                             f"{label} 字段 {f['name']}（原列「{f['from']}」）")
            fetched = item["fetched"]
            if fetched.startswith("column:"):
                source = _column(frame, sheet, fetched[7:], f"{label} 采集时间")[keep].reset_index(drop=True)
                if missing(source).any():
                    raise FileSourceError(f"{label}：采集时间列「{fetched[7:]}」有空值")
                columns["_fetched_utc"] = source.map(_str).astype("string")
            parts.append(pd.DataFrame(columns))
    df = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=[f["name"] for f in fields])
    for name in spec.get("drop_null", []):
        empty = df[name].isna()
        stats["null_rows"] += int(empty.sum())
        df = df[~empty].reset_index(drop=True)
    ident = item["id"]
    for name in item["key"] + ([item["date"]] if item.get("date") else []):
        if df[name].isna().any():
            raise FileSourceError(f"{ident}：主键或日期列 {name} 有 {int(df[name].isna().sum())} 个空值")
    dup = df.duplicated(item["key"], keep=False)
    if dup.any():
        sample = df.loc[dup, item["key"]].head(3).to_dict("records")
        raise FileSourceError(f"{ident}：主键 {'+'.join(item['key'])} 重复 {int(dup.sum())} 行，例如 {sample}")
    order = list(dict.fromkeys([*([item["date"]] if item.get("date") else []), *item["key"]]))
    df = df.sort_values(order, kind="stable").reset_index(drop=True)
    df["_src"] = pd.Series(f"{item['source']}/{item['part']}", index=df.index, dtype="string")
    if item["fetched"] == "ingest":
        if not fetched_utc:
            raise FileSourceError(f"{ident}：缺少入库时间")
        df["_fetched_utc"] = pd.Series(fetched_utc, index=df.index, dtype="string")
    names = [f["name"] for f in fields] + ["_src", "_fetched_utc"]
    df = df[names]
    for f in fields:
        df[f["name"]] = df[f["name"]].astype(DTYPES[f["type"]])
    stats["rows"] = len(df)
    return df, stats
