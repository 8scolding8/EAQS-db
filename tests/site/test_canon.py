"""量具自检：对账用的规范摘要（canon.py，numpy 整列写法）与逐行写法（每个值单独编码：to_pylist + struct，
不经 numpy 的整列运算，也不经 pyarrow 的计算函数）逐列相同。

12-20 GitHub 的 Windows 机器上，canon.py 原来的写法用了 pyarrow 的 fill_null；按 requirements.lock 从 PyPI 装的
pyarrow 21.0.0 在那台机器上把一部分非空值也换成了填充值，看板对账因此报了 11 处不同，其实看板读数（Node）是对的。
这组测试让量具先自己过关：canon.py 在哪台机器上算得不对，就在这里直接报出来，不会被当成看板读数的问题。
1. 真实数据：数据目录和两张空值很多的财务表，全部列；大表从不按字节对齐的第 37 行起取 4,000 行，再拆成两块。
2. 编的边界值：空值、-0、NaN、正负无穷、次正规数、64 位整数的两端、四种时间单位、空字符串、中文、
   空值格子里还留着字节的文字列（Arrow 允许这样），各从第 0、3、9 行起取，再拆成两块、空的一块。
3. 时间换成纳秒会超出 64 位整数时报错，不悄悄绕回。
不需要 Node。
"""
import hashlib
import math
import os
from pathlib import Path
import struct
import sys
import unittest

import pyarrow as pa
import pyarrow.parquet as pq

HERE = Path(__file__).resolve().parent
HOME = HERE.parents[1]
sys.path.insert(0, str(HERE))
import canon  # noqa: E402

DATA = Path(os.environ.get("EAQS_DB_DIR") or HOME / "data")
NAN = 0x7FF8000000000000
NS = {"s": 10 ** 9, "ms": 10 ** 6, "us": 10 ** 3, "ns": 1}
FILES = ["catalog/tables.parquet",  # 191 行，「行数」列有 33 个空值
         "raw/tushare/balancesheet_vip/balancesheet_vip_2026.parquet",
         "raw/tushare/fina_indicator_vip/fina_indicator_vip_2025.parquet"]


def values(arr):
    """逐个取值：时间取原始整数再换成纳秒（Python 整数，不会溢出），其余照 to_pylist。"""
    out = []
    for a in (arr.chunks if isinstance(arr, pa.ChunkedArray) else [arr]):
        if pa.types.is_timestamp(a.type):
            out += [None if v is None else v * NS[a.type.unit] for v in a.view(pa.int64()).to_pylist()]
        else:
            out += a.to_pylist()
    return out


def row_by_row(arr):
    """逐行写法：与 canon.column 同一个摘要定义，每个值单独编码。"""
    k = canon.kind(arr.type)
    vals = values(arr)
    nulls = sum(v is None for v in vals)
    if k in ("I", "T", "D"):
        h = hashlib.sha256()
        for v in vals:
            if v is None:
                h.update(bytes(9))
            elif k == "D":
                h.update(b"D" + (struct.pack("<Q", NAN) if math.isnan(v) else struct.pack("<d", v)))
            else:
                h.update(k.encode() + struct.pack("<q", v))
        return k, nulls, h.hexdigest()
    if k == "S":
        head, body = hashlib.sha256(), hashlib.sha256()
        for v in vals:
            if v is None:
                head.update(bytes(5))
            else:
                b = v.encode("utf-8")
                head.update(b"S" + struct.pack("<I", len(b)))
                body.update(b)
        return k, nulls, head.hexdigest() + ":" + body.hexdigest()
    raise ValueError(f"不支持的类型：{arr.type}")


def split(arr, at):
    """拆成两块（ChunkedArray）。"""
    return pa.chunked_array(arr.slice(0, at).chunks + arr.slice(at).chunks, type=arr.type) \
        if isinstance(arr, pa.ChunkedArray) else pa.chunked_array([arr.slice(0, at), arr.slice(at)], type=arr.type)


class Canon(unittest.TestCase):
    def same(self, arr, where):
        self.assertEqual(canon.column(arr), row_by_row(arr), f"{where}：canon.py 与逐行写法不同")

    def test_real_columns(self):
        """真实数据：三份文件的全部列。"""
        columns = nulls = 0
        for rel in FILES:
            t = pq.read_table(DATA / rel)
            for name in t.column_names:
                col = t.column(name)
                if t.num_rows > 5000:
                    part = col.slice(37, 4000)
                    self.same(part, f"{rel} 的 {name}（第 37 行起 4,000 行）")
                    self.same(split(part, 1500), f"{rel} 的 {name}（拆成两块）")
                else:
                    self.same(col, f"{rel} 的 {name}")
                    self.same(split(col, 77), f"{rel} 的 {name}（拆成两块）")
                columns += 1
                nulls += col.null_count
        self.assertGreater(columns, 100)
        self.assertGreater(nulls, 1000, "真实数据里要有足够多的空值，才算测到了空值那条路")

    def test_edge_values(self):
        """编的边界值，各从第 0、3、9 行起取（有效位图不按字节对齐），再拆成两块、空的一块。"""
        cases = {
            "64 位整数": pa.array([0, None, -1, 2 ** 63 - 1, -2 ** 63, None, 7] * 5, type=pa.int64()),
            "小数": pa.array([0.0, -0.0, None, math.nan, math.inf, -math.inf, 5e-324, None, 3.5] * 5, type=pa.float64()),
            "文字": pa.array(["", None, "a", "中文", "é", None, "x" * 300] * 5, type=pa.string()),
            "长文字": pa.array(["", None, "abc", None, "数据"] * 5, type=pa.large_string()),
        }
        for unit, f in NS.items():
            cases[f"时间（{unit}）"] = pa.array([0, None, 1_766_000_000 * 10 ** 9 // f, -5, None] * 5,
                                             type=pa.timestamp(unit, tz="UTC"))
        for name, arr in cases.items():
            for start in (0, 3, 9):
                self.same(arr.slice(start), f"{name}（第 {start} 行起）")
            self.same(split(arr, 11), f"{name}（拆成两块）")
            self.same(pa.chunked_array([], type=arr.type), f"{name}（空）")

    def test_null_slot_with_bytes(self):
        """文字列的空值格子里留着字节（Arrow 允许）：摘要里只算非空值的字节。"""
        text = b"ab" + b"XYZ" + "数".encode("utf-8")
        offsets = struct.pack("<5i", 0, 2, 5, 5, 8)  # 第 1 行是空值，但偏移给它留了 XYZ 三个字节
        arr = pa.Array.from_buffers(pa.string(), 4, [pa.py_buffer(bytes([0b1101])), pa.py_buffer(offsets),
                                                     pa.py_buffer(text)], null_count=1)
        self.assertEqual(arr.to_pylist(), ["ab", None, "", "数"])
        self.same(arr, "空值格子留着字节")
        self.same(arr.slice(1), "空值格子留着字节（第 1 行起）")
        self.assertEqual(canon.column(arr), canon.column(pa.array(["ab", None, "", "数"])))

    def test_time_overflow(self):
        """时间换成纳秒超出 64 位整数时报错（10^12 秒）。"""
        with self.assertRaises(ValueError):
            canon.column(pa.array([0, 10 ** 12, None], type=pa.timestamp("s")))


if __name__ == "__main__":
    unittest.main()
