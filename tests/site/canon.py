"""逐值对账用的规范摘要（Python 一侧，Node 一侧在 reconcile.mjs，两边写法必须一致）。

每一列按行序编成字节流，算 SHA-256：
- 64 位整数（I）、时间（T，统一成纳秒整数）、小数（D）：每个值 9 字节 = 类型标记 1 字节 + 8 字节小端。
  空值的标记是 0、后 8 字节全 0。小数按 IEEE 754 原样（-0 与 0 不同）；NaN 统一写成 0x7FF8000000000000。
- 文字（S）：两条流。头：每个值 5 字节 = 标记 'S' + UTF-8 字节数（4 字节小端），空值是 0 + 0；
  体：所有非空值的 UTF-8 字节首尾相接。摘要写成「头的 SHA-256:体的 SHA-256」。
这样类型、空值、大整数、日期文字、小数的每一位都在摘要里：任何一个值不同，摘要就不同。
"""
import hashlib

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

NAN = np.uint64(0x7FF8000000000000)


def kind(t):
    if pa.types.is_dictionary(t):
        t = t.value_type
    if pa.types.is_string(t) or pa.types.is_large_string(t):
        return "S"
    if pa.types.is_timestamp(t):
        return "T"
    if pa.types.is_int64(t):
        return "I"
    if pa.types.is_float64(t):
        return "D"
    return "X:" + str(t)


def column(arr):
    """一列（Array 或 ChunkedArray）→ (类型, 空值个数, 摘要)。"""
    if isinstance(arr, pa.ChunkedArray):
        arr = arr.combine_chunks() if arr.num_chunks else pa.array([], type=arr.type)
    if pa.types.is_dictionary(arr.type):
        arr = arr.cast(arr.type.value_type)
    k = kind(arr.type)
    n = len(arr)
    valid = np.ones(n, dtype=bool) if arr.null_count == 0 else \
        np.asarray(arr.is_valid().to_numpy(zero_copy_only=False), dtype=bool)
    nulls = int(n - valid.sum())
    if k in ("I", "T", "D"):
        rec = np.zeros(n, dtype=[("t", "u1"), ("v", "<u8")])
        rec["t"] = np.where(valid, ord(k), 0)
        if k == "D":
            f = np.asarray(arr.fill_null(0.0).to_numpy(zero_copy_only=False), dtype="<f8")
            bits = f.view("<u8").copy()
            bits[np.isnan(f)] = NAN
        else:
            ints = arr.cast(pa.timestamp("ns")).cast(pa.int64()) if k == "T" else arr
            bits = np.asarray(ints.fill_null(0).to_numpy(zero_copy_only=False), dtype="<i8").view("<u8")
        rec["v"] = np.where(valid, bits, np.uint64(0))
        return k, nulls, hashlib.sha256(rec.tobytes()).hexdigest()
    if k == "S":
        raw = arr.cast(pa.large_binary())
        offsets = np.frombuffer(raw.buffers()[1], dtype="<i8")[raw.offset: raw.offset + n + 1]
        head = np.zeros(n, dtype=[("t", "u1"), ("n", "<u4")])
        head["t"] = np.where(valid, ord("S"), 0)
        head["n"] = np.where(valid, np.diff(offsets), 0)
        kept = raw.drop_null() if nulls else raw
        body = b""
        if len(kept):
            o = np.frombuffer(kept.buffers()[1], dtype="<i8")[kept.offset: kept.offset + len(kept) + 1]
            data = kept.buffers()[2]
            body = memoryview(data)[int(o[0]): int(o[-1])] if data is not None else b""
        return k, nulls, hashlib.sha256(head.tobytes()).hexdigest() + ":" + hashlib.sha256(body).hexdigest()
    raise ValueError(f"对账不支持的类型：{arr.type}")


def table(t):
    return {"rows": t.num_rows, "columns": [[name, *column(t.column(name))] for name in t.column_names]}


def file(path):
    return table(pq.read_table(path))


def query(root, detail, start=None, end=None, codes=None, fields=None, limit=20000):
    """与 eaqs-data.js 的 Database.query 同样的取数（挑文件 → 过滤 → 按完整主键稳定排序 → 截断；
    默认字段是业务字段），返回 (摘要, 总行数, 是否截断, 列名)。"""
    shape = detail["shape"]
    date, code = shape["date"], shape["code"]
    files = [f for f in detail["files"] if f["rows"]]
    if date:
        files = [f for f in files if not f["first"] or not f["last"] or
                 ((not start or f["last"] >= start) and (not end or f["first"] <= end))]
    names = [f["field"] for f in detail["fields"]]
    if fields:
        wanted = list(dict.fromkeys(c for c in [date, code, *fields] if c))
        columns = [c for c in wanted if c in names]
    else:
        columns = [c for c in names if c not in ("_src", "_fetched_utc") and not c.startswith("_p_")]
    key = [k for k in shape["key"] if k in names]
    need = list(dict.fromkeys([*columns, *key]))  # 排序要用主键，主键列不在结果里也要读
    parts = []
    for f in files:
        t = pq.read_table(root / f["path"])
        mask = None
        def both(m):
            return m if mask is None else pc.and_kleene(mask, m)
        if date and start:
            mask = both(pc.greater_equal(t[date], start))
        if date and end:
            mask = both(pc.less_equal(t[date], end))
        if code and codes:
            mask = both(pc.is_in(t[code], value_set=pa.array(codes, type=t.schema.field(code).type)))
        if mask is not None:
            t = t.filter(pc.fill_null(mask, False))
        present = [c for c in need if c in t.column_names]
        t = t.select(present)
        for c in need:
            if c not in present:
                t = t.append_column(c, pa.nulls(t.num_rows))
        parts.append(t.select(need))
    if parts:
        t = pa.concat_tables(parts, promote_options="default")
    else:  # 一个文件都没挑中：列的类型照这张表第一个文件
        schema = pq.read_schema(root / detail["files"][0]["path"])
        t = pa.table({c: pa.array([], type=schema.field(c).type) for c in need})
    if key:
        t = t.take(pc.sort_indices(t, sort_keys=[(k, "ascending") for k in key], null_placement="at_end"))
    t = t.select(columns)
    total = t.num_rows
    return table(t.slice(0, limit)), total, total > limit, columns
