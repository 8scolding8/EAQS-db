"""Catalog validation, projection and bounded reads of manifest-selected partitions."""
from datetime import datetime
import re

import pandas as pd
pd.set_option("compute.use_numexpr", False)
import pyarrow.dataset as ds
import pyarrow.parquet as pq

from ._core import QueryError, as_frame_or_dict, definition, identifier, public, root, source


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


def _parts(base, spec, start, end):
    api = spec["api"]
    manifest = pq.read_table(source(base, "_manifest/manifest.parquet"), partitioning=None,
                             columns=["path", "rows"], filters=[("api", "=", api)]).to_pylist()
    if (len(manifest) != spec["files"] or len({r["path"] for r in manifest}) != len(manifest)
            or sum(r["rows"] for r in manifest) != (spec["rows"] or 0)):
        raise QueryError("清单与目录的文件数或行数不一致")
    suffix = "" if spec["mode"] == "snapshot" else "_([0-9]{4})"
    pattern = re.compile(rf"raw/tushare/{api}/{api}{suffix}\.parquet")
    result = []
    for item in sorted(manifest, key=lambda row: row["path"]):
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
        if suffix:
            year = match.group(1)
            if (start and year < start[:4]) or (end and year > end[:4]):
                continue
        result.append(path)
    return result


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
        if fields is None:
            self.fields = [n for n in names if n not in ("_src", "_fetched_utc")
                           and not n.startswith("_p_")]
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

    def scan(self, paths=None, codes=None):
        files = self.paths if paths is None else paths
        codes = self.codes if codes is None else codes
        if not files or codes == []:
            return None, None
        dataset = ds.dataset([str(p) for p in files], format="parquet")
        filters = []
        if codes is not None:
            filters.append(ds.field(self.code_field).isin(codes))
        if self.start:
            filters.append(ds.field(self.date) >= _period(self.start, self.date))
        if self.end:
            filters.append(ds.field(self.date) <= _period(self.end, self.date))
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
