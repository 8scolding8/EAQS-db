"""程序里不用 pyarrow 的 fill_null（和它底层的 coalesce）。

12-20 在 GitHub 的 Windows 机器上实测：按 requirements.lock 从 PyPI 装的 pyarrow 21.0.0，fill_null 会把一部分
非空值也换成填充值（与 CPU 指令集无关；同一版本在 Ubuntu 上、本机的 Anaconda 版都正常）。Windows 是支持的
平台（eaqs.cmd），所以采集、取数、运维、来源模块和工具脚本里一律不用它。要补空值，改用 numpy 或 DuckDB 的写法，
并先在 Windows 上验证。DuckDB 的 SQL 里的 coalesce 是 DuckDB 自己的实现，不在此列。
"""
from pathlib import Path
import re
import unittest

HOME = Path(__file__).resolve().parents[2]
AREAS = ("eaqs_db", "eaqs_api", "ops", "sources", "tools")
PITFALL = re.compile(r"\bfill_null\s*\(|\b(?:pc|compute)\.coalesce\s*\(|call_function\(\s*['\"](?:fill_null|coalesce)['\"]")


class ArrowPitfalls(unittest.TestCase):
    def test_no_fill_null_in_program(self):
        files = [HOME / "eaqs.py"] + [p for area in AREAS if (HOME / area).is_dir()
                                      for p in sorted((HOME / area).rglob("*.py"))]
        self.assertGreater(len(files), 20)
        hits = []
        for path in files:
            for no, text in enumerate(path.read_text("utf-8").splitlines(), 1):
                if PITFALL.search(text):
                    hits.append(f"{path.relative_to(HOME).as_posix()}:{no}: {text.strip()}")
        self.assertEqual(hits, [], "程序里用了 pyarrow 的 fill_null / coalesce（Windows 上 PyPI 版 pyarrow 21.0.0 会算错）")

    def test_pattern_catches_the_forms(self):
        for text in ("arr.fill_null(0)", "pc.fill_null(mask, False)", "pc.coalesce(a, b)",
                     "pa.compute.coalesce(a, 0)", "pc.call_function('coalesce', [a, b])"):
            self.assertTrue(PITFALL.search(text), text)
        for text in ("SELECT coalesce(a, 0) FROM t", "isfinite isnan coalesce nullif", "fill_null_forward"):
            self.assertFalse(PITFALL.search(text), text)


if __name__ == "__main__":
    unittest.main()
