"""逐值对账用的规范摘要（Python 一侧，Node 一侧在 reconcile.mjs，两边写法必须一致）。

每一列按行序编成字节流，算 SHA-256：
- 64 位整数（I）、时间（T，统一成纳秒整数）、小数（D）：每个值 9 字节 = 类型标记 1 字节 + 8 字节小端。
  空值的标记是 0、后 8 字节全 0。小数按 IEEE 754 原样（-0 与 0 不同）；NaN 统一写成 0x7FF8000000000000。
- 文字（S）：两条流。头：每个值 5 字节 = 标记 'S' + UTF-8 字节数（4 字节小端），空值是 0 + 0；
  体：所有非空值的 UTF-8 字节首尾相接。摘要写成「头的 SHA-256:体的 SHA-256」。
这样类型、空值、大整数、日期文字、小数的每一位都在摘要里：任何一个值不同，摘要就不同。

取值直接读 Arrow 的缓冲区（有效位图、数据、偏移），用 numpy 拼字节，不调 pyarrow 的计算函数（fill_null、cast、
drop_null 这些）。原因：12-20 在 GitHub 的 Windows 机器上实测，按 requirements.lock 从 PyPI 装的 pyarrow 21.0.0，
fill_null 把一部分非空值也换成了填充值（与 CPU 指令集无关；Ubuntu 上、本机 Anaconda 版都正常），对账因此报了
11 处不同，其实看板读数（Node）是对的。量具自己对不对，由 test_canon.py 与逐行写法逐列对照。
分块的列逐块算、接着往同一个摘要里写，不先拼接。
"""
import hashlib

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

NAN = np.uint64(0x7FF8000000000000)
NS = {"s": 1_000_000_000, "ms": 1_000_000, "us": 1_000, "ns": 1}  # 时间统一成纳秒要乘的数
I64_MAX = int(np.iinfo(np.int64).max)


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


def chunks(arr):
    """一列的各段：Array 就是一段，ChunkedArray 按块。字典编码的先还原成值（只这一处用 pyarrow 的 cast；
    pq.read_table 默认不读出字典编码，平时走不到）。"""
    parts = arr.chunks if isinstance(arr, pa.ChunkedArray) else [arr]
    return [a.cast(a.type.value_type) if pa.types.is_dictionary(a.type) else a for a in parts]


def valid_mask(a):
    """这一段每行是否非空：从有效位图直接解出来（Arrow 的位图按位小端，从 a.offset 那一位起）。"""
    n = len(a)
    if a.null_count == 0:
        return np.ones(n, dtype=bool)
    bits = np.unpackbits(np.frombuffer(a.buffers()[0], dtype=np.uint8), bitorder="little")
    return bits[a.offset: a.offset + n].astype(bool)


def words(a):
    """定宽 64 位一段的数据缓冲区原样（8 字节小端无符号）。空值格子里的内容不确定，用的时候按非空标记遮掉。"""
    n = len(a)
    buf = a.buffers()[1]
    if buf is None or n == 0:
        return np.zeros(n, dtype="<u8")
    return np.frombuffer(buf, dtype="<u8", count=buf.size // 8)[a.offset: a.offset + n]


def column(arr):
    """一列（Array 或 ChunkedArray）→ (类型, 空值个数, 摘要)。"""
    k = kind(arr.type)
    nulls = 0
    if k in ("I", "T", "D"):
        h = hashlib.sha256()
        for a in chunks(arr):
            n = len(a)
            valid = valid_mask(a)
            nulls += n - int(valid.sum())
            bits = words(a)
            if k == "T" and NS[a.type.unit] != 1:
                times, f = bits.view("<i8"), NS[a.type.unit]
                kept = times[valid]
                if kept.size and (int(kept.max()) > I64_MAX // f or int(kept.min()) < -(I64_MAX // f)):
                    raise ValueError(f"对账：时间换成纳秒超出 64 位整数（{a.type}）")
                bits = (times * f).view("<u8")  # 空值格子里乘出来的数不用管，下面遮掉
            elif k == "D":
                bits = bits.copy()
                bits[np.isnan(bits.view("<f8"))] = NAN
            rec = np.zeros(n, dtype=[("t", "u1"), ("v", "<u8")])
            rec["t"] = np.where(valid, ord(k), 0)
            rec["v"] = np.where(valid, bits, np.uint64(0))
            h.update(rec.tobytes())
        return k, nulls, h.hexdigest()
    if k == "S":
        head, body = hashlib.sha256(), hashlib.sha256()
        for a in chunks(arr):
            n = len(a)
            if n == 0:
                continue
            valid = valid_mask(a)
            nulls += n - int(valid.sum())
            width = np.dtype("<i8" if pa.types.is_large_string(a.type) else "<i4")
            ob = a.buffers()[1]
            o = np.frombuffer(ob, dtype=width, count=ob.size // width.itemsize)[a.offset: a.offset + n + 1]
            o = o.astype(np.int64)
            sizes = np.diff(o)
            rec = np.zeros(n, dtype=[("t", "u1"), ("n", "<u4")])
            rec["t"] = np.where(valid, ord("S"), 0)
            rec["n"] = np.where(valid, sizes, 0)
            head.update(rec.tobytes())
            data = a.buffers()[2]
            if data is None or o[-1] == o[0]:
                continue
            if not sizes[~valid].any():  # 空值格子不占字节（常见情形）：这一整段就是非空值首尾相接
                body.update(memoryview(data)[int(o[0]): int(o[-1])])
            else:  # Arrow 允许空值格子里留着字节：只取非空值的
                raw = np.frombuffer(data, dtype=np.uint8, count=data.size)[int(o[0]): int(o[-1])]
                body.update(raw[np.repeat(valid, sizes)].tobytes())
        return k, nulls, head.hexdigest() + ":" + body.hexdigest()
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
            t = t.filter(mask)  # 条件是空值的行不要：filter 默认就这样，与原来先 fill_null(…, False) 相同；不用 fill_null 的原因见模块说明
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
