"""Catalog validation, projection and bounded reads of manifest-selected partitions.

S2：分区位置按数据目录的 primary 列（tushare/daily、eastmoney/cn_bond_10y）找，raw/<来源>/<名称>/。
换源期间（目录的 failover_to、seam 有值）同时读 standby/<来源>/<表>/，只取
「接缝日之前、来源标记是 tushare 的行」和「接缝日起、来源标记是备用源的行」，默认字段带 _src，结果带提示。"""
from datetime import datetime
import re

import pandas as pd
pd.set_option("compute.use_numexpr", False)
import pyarrow as pa
import pyarrow.dataset as ds
import pyarrow.parquet as pq

from ._core import QueryError, as_frame_or_dict, definition, identifier, public, root, source

_PLACE = re.compile(r"([a-z][a-z0-9]*)/([a-z][a-z0-9_]*)")


def date_arg(value):
    if value is None:
        return None
    if type(value) is str and re.fullmatch("[0-9]{8}", value):
        try:
            datetime.strptime(value, "%Y%m%d")
            return value
        except ValueError:
            pass
    raise QueryError("日期必须是真实的 YYYYMMDD 字符串")


def limit_arg(limit):
    if limit is None:
        return 2000
    if type(limit) is not int or not 1 <= limit <= 20000:
        raise QueryError("limit 必须是 1 至 20000 的整数")
    return limit


def strings(values, name):
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, (list, tuple)) or not all(type(x) is str and x for x in values):
        raise QueryError(f"{name} 需要非空字符串或字符串列表")
    return list(values)


def _period(date, column):
    if column == "month":
        return date[:6]
    if column == "quarter":
        return date[:4] + "Q" + str((int(date[4:6]) - 1) // 3 + 1)
    return date


def _select(base, rows, pattern, dated, start, end):
    result = []
    for item in sorted(rows, key=lambda row: row["path"]):
        match = pattern.fullmatch(item["path"])
        if match is None:
            raise QueryError("数据清单包含非法分区路径")
        path = source(base, item["path"])
        # Integrity is table-wide. Skip out-of-range data pages only after
        # checking every registered footer, including years outside the filter.
        try:
            stored = pq.read_metadata(path).num_rows
        except Exception:
            raise QueryError("分区文件尾部元数据不可读，拒绝此表") from None
        if stored != item["rows"]:
            raise QueryError("分区实存行数与清单不一致，拒绝此表")
        if dated:
            year = match.group(1)
            if (start and year < start[:4]) or (end and year > end[:4]):
                continue
        result.append(path)
    return result


def _manifest(base, api):
    return pq.read_table(source(base, "_manifest/manifest.parquet"), partitioning=None,
                         columns=["path", "rows"], filters=[("api", "=", api)]).to_pylist()


def _place(spec):
    """编号决定位置：接口名 daily → tushare/daily；来源.名称 → 来源/名称。
    S2 以前的数据目录没有 primary 列，就按编号算；目录里写了 primary 就必须与编号一致。"""
    api = spec["api"]
    expected = api.replace(".", "/", 1) if "." in api else "tushare/" + api
    given = spec.get("primary")
    if given is not None and given != expected:
        raise QueryError("数据目录的来源位置（primary）与数据集编号不一致")
    place = _PLACE.fullmatch(expected)
    if place is None:
        raise QueryError("数据目录的来源位置（primary）不合法")
    return place


def _parts(base, spec, start, end):
    place = _place(spec)
    manifest = [r for r in _manifest(base, spec["api"]) if r["path"].startswith("raw/")]
    if (len(manifest) != spec["files"] or len({r["path"] for r in manifest}) != len(manifest)
            or sum(r["rows"] for r in manifest) != (spec["rows"] or 0)):
        raise QueryError("清单与目录的文件数或行数不一致")
    dated = spec["mode"] != "snapshot"
    origin, name = (re.escape(x) for x in place.groups())
    suffix = "_([0-9]{4})" if dated else ""
    pattern = re.compile(rf"raw/{origin}/{name}/{name}{suffix}\.parquet")
    return _select(base, manifest, pattern, dated, start, end)


def _standby_parts(base, standby, start, end):
    """换源期间顶上的备用库 standby/<来源>/<表>/ 的分区（清单里登记的，逐个核对尾部行数）。"""
    if not re.fullmatch(r"[a-z][a-z0-9]*\.[a-z][a-z0-9_]*", standby):
        raise QueryError("数据目录的备用源编号不合法")
    origin, name = (re.escape(x) for x in standby.split("."))
    rows = [r for r in _manifest(base, standby) if r["path"].startswith("standby/")]
    pattern = re.compile(rf"standby/{origin}/{name}/{name}_([0-9]{{4}})\.parquet")
    return _select(base, rows, pattern, True, start, end)


class Query:
    def __init__(self, base, table, codes=None, start=None, end=None, fields=None, code_field=None):
        spec = self.spec = definition(base, table)
        self.start, self.end = date_arg(start), date_arg(end)
        if start and end and start > end:
            raise QueryError("start 不能晚于 end")
        self.date = spec["date_field"]
        if (start or end) and not self.date:
            raise QueryError("快照或无日期列的表不能按日期筛选")
        names = [item["field"] for item in spec["fields"]]
        self.keys = spec["primary_key"]
        self.notice = spec.get("notice")
        self.switch = None
        if self.notice:
            # 换源期间：tushare 的分区加上备用库的分区，按接缝日和来源标记各取一段
            if not self.date or "_src" not in names:
                raise QueryError("换源只用于有日期列的 tushare 表")
            self.switch = dict(primary="tushare/" + spec["api"], standby=spec["failover_to"],
                               tag=spec["failover_to"].replace(".", "/", 1), seam=spec["seam"])
        if fields is None:
            self.fields = [n for n in names if n not in ("_src", "_fetched_utc")
                           and not n.startswith("_p_")]
            if self.switch:
                self.fields.append("_src")
        else:
            self.fields = strings(fields, "fields")
            if (not self.fields or len(set(self.fields)) != len(self.fields)
                    or any(identifier(f) not in names for f in self.fields)):
                raise QueryError("fields 需是数据目录已登记的非重复字段")
        self.code_field = "ts_code" if code_field is None else identifier(code_field)
        if (codes is not None or code_field is not None) and self.code_field not in names:
            raise QueryError("缺少指定代码列，主键为 " + ", ".join(self.keys)
                             + "，请用 code_field 指定已登记列")
        self.codes = None if codes is None else list(dict.fromkeys(strings(codes, "codes")))
        self.paths = _parts(base, spec, start, end)
        self.schema = None
        if self.switch:
            extra = _standby_parts(base, self.switch["standby"], start, end)
            # 按年份排，同一年 tushare 在前、备用源在后（_anchors 倒序找最新因子时先看备用源）
            year = re.compile(r"_([0-9]{4})\.parquet$")
            self.paths = sorted([*self.paths, *extra],
                                key=lambda p: (year.search(p.name).group(1), p.parts[-4] == "standby"))
            # 备用库只有登记过的字段；按 tushare 的列补齐（缺的列读成空值）
            tushare = [p for p in self.paths if p.parts[-4] != "standby"]
            self.schema = (pq.read_schema(tushare[0]) if tushare
                           else pa.schema([(f["field"], {"str": pa.string(), "float": pa.float64(),
                                                         "int": pa.int64()}[f["type"]]) for f in spec["fields"]]))

    def dataset(self, files):
        paths = [str(p) for p in files]
        if self.schema is None:
            return ds.dataset(paths, format="parquet")
        return ds.dataset(paths, format="parquet", schema=self.schema.remove_metadata())

    def source_filter(self):
        """换源期间的来源条件；平时为 None。"""
        if not self.switch:
            return None
        seam = _period(self.switch["seam"], self.date)
        before = (ds.field(self.date) < seam) & (ds.field("_src") == self.switch["primary"])
        after = (ds.field(self.date) >= seam) & (ds.field("_src") == self.switch["tag"])
        return before | after

    def scan(self, paths=None, codes=None):
        files = self.paths if paths is None else paths
        codes = self.codes if codes is None else codes
        if not files or codes == []:
            return None, None
        dataset = self.dataset(files)
        filters = []
        if codes is not None:
            filters.append(ds.field(self.code_field).isin(codes))
        if self.start:
            filters.append(ds.field(self.date) >= _period(self.start, self.date))
        if self.end:
            filters.append(ds.field(self.date) <= _period(self.end, self.date))
        if self.switch:
            filters.append(self.source_filter())
        condition = None
        for predicate in filters:
            condition = predicate if condition is None else condition & predicate
        return dataset, condition

    def read(self, limit=None, extra=()):
        columns = list(dict.fromkeys([*self.fields, *extra]))
        dataset, condition = self.scan()
        if dataset is None:
            return pd.DataFrame(columns=columns), 0
        if limit is not None:
            count = dataset.count_rows(filter=condition)
            if count > limit:
                return pd.DataFrame(columns=columns), count
        projection = list(dict.fromkeys(columns + self.keys))
        frame = dataset.to_table(columns=projection, filter=condition).to_pandas()
        if limit is not None and count != len(frame):
            raise QueryError("读取期间行数发生变化，请重新查询")
        frame = frame.sort_values(self.keys, kind="stable", ignore_index=True)
        return frame[columns], len(frame)

    def response(self, frame, count, limit, as_dataframe, **metadata):
        meta = dict(tables=[self.spec["api"]], start=self.start, end=self.end,
                    availability=self.spec["availability"], updated_utc=self.spec["updated_utc"],
                    partitions=len(self.paths), total_rows=count, truncated=count > limit,
                    limit=limit)
        meta.update(metadata)
        if self.switch:
            meta.update(notice=self.notice, failover=dict(standby=self.switch["standby"], seam=self.switch["seam"]))
        if count > limit:
            meta["message"] = "结果超上限，未返回任何行。请缩小范围或用 export 导出原表。"
        return as_frame_or_dict(frame, meta, as_dataframe)


@public
def get_data(table, codes=None, start=None, end=None, fields=None, limit=None, code_field=None,
             *, as_dataframe=False):
    """Filter on inclusive catalog dates and exact codes, then sort by the complete primary key."""
    limit = limit_arg(limit)
    query = Query(root(), table, codes, start, end, fields, code_field)
    frame, count = query.read(limit)
    return query.response(frame, count, limit, as_dataframe)
