"""每晚更新的那几分钟（文件换了、清单还没重写），还有页面开着没刷新的时候，文件和清单写的大小不一样：
照文件现在的大小读，不报「没读到」（2026-12-24 演练每日更新时查出来的）。"""
import json
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import pyarrow as pa
import pyarrow.parquet as pq

HERE = Path(__file__).resolve().parent
HOME = HERE.parents[1]
sys.path.insert(0, str(HERE))
import servers  # noqa: E402

NODE = os.environ.get("EAQS_NODE") or shutil.which("node")


@unittest.skipUnless(NODE, "没有 Node")
class Resized(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        root, name = Path(folder.name), "raw/tushare/daily/daily_2026.parquet"
        (root / name).parent.mkdir(parents=True)
        (root / "_site").mkdir()
        (root / "_site/index.json").write_text(json.dumps(dict(version=1, tables=[dict(id="daily", visibility="public")])), "utf-8")

        def write(n):
            pq.write_table(pa.table(dict(day=[f"2026{i:04}" for i in range(n)], v=[float(i % 7) for i in range(n)])), root / name)
            return (root / name).stat().st_size
        listed, now = write(300), write(3000)
        assert listed < now, (listed, now)
        cls.now, cls.want = now, [3000, "20262999", float(sum(i % 7 for i in range(3000)))]
        with servers.eaqs(HOME / "site", root) as base:
            r = subprocess.run([NODE, str(HERE / "resized.mjs"), base, name, str(listed)], capture_output=True, text=True, encoding="utf-8", timeout=120)
        if r.returncode:
            raise AssertionError(r.stderr[-3000:])
        cls.got = json.loads(r.stdout)

    def test_file_changed_after_listing(self):
        for mode in ("auto", "whole"):
            for how in ("变大", "变小"):
                with self.subTest(mode=mode, how=how):
                    self.assertEqual(self.got[f"{mode} {how}"], self.want)
            self.assertEqual(self.got[f"{mode} 记住"], self.now)


if __name__ == "__main__":
    unittest.main()
