"""eaqs test：跑全部测试（采集、取数、运维三组，各在独立的解释器里跑）。

- 取数测试只读一周试跑库：默认用自带的 data/，没有就用配置的数据根；--data 可另指（相对包根）。
- 临时文件写在 runtime/tmp 和测试目录下的临时子目录，不写系统临时目录。
- 子进程不带 TUSHARE_TOKEN，也不带外面设的 EAQS_* 变量；采集和运维测试的 EAQS_DB_DIR 指向一个
  空目录，万一有测试忘了指定临时数据根，也碰不到真实的库。
"""
import argparse
import os
import re
import subprocess
import sys

from eaqs_db import paths
from .protocol import human, ok

SUITES = {"engine": "采集", "api": "取数", "ops": "运维"}


def test_data(given):
    if given:
        return paths.resolve(given)
    bundled = paths.HOME / "data"
    return bundled if (bundled / "catalog/tables.parquet").is_file() else paths.data_root()


def main(argv):
    p = argparse.ArgumentParser(prog="eaqs test")
    p.add_argument("suite", nargs="?", choices=("all", *SUITES), default="all")
    p.add_argument("--data", help="取数测试用的一周试跑库（相对包根或绝对路径）")
    a = p.parse_args(argv)
    tmp = paths.runtime("tmp")
    tmp.mkdir(parents=True, exist_ok=True)
    base = {k: v for k, v in os.environ.items() if k != "TUSHARE_TOKEN" and not k.startswith("EAQS_")}
    base.update(TMP=str(tmp), TEMP=str(tmp), TMPDIR=str(tmp))
    counts, failed = {}, []
    for suite in (list(SUITES) if a.suite == "all" else [a.suite]):
        env = dict(base)
        if suite == "api":
            data = test_data(a.data)
            if not (data / "catalog/tables.parquet").is_file():
                return human("E401", f"找不到一周试跑库：{paths.relative(data)}")
            env["EAQS_DB_DIR"] = str(data)
        else:
            env["EAQS_DB_DIR"] = str(tmp / f"{suite}-tests-no-db")
        proc = subprocess.Popen([sys.executable, "-I", "-B", "-X", "utf8", str(paths.HOME / "tests" / suite / "run.py")],
                                cwd=paths.HOME, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                encoding="utf-8", errors="replace")
        ran = None
        for text in proc.stdout:
            print(text, end="", flush=True)
            m = re.match(r"Ran (\d+) tests? in ", text)
            if m:
                ran = int(m.group(1))
        if proc.wait():
            failed.append(suite)
        counts[suite] = ran or 0
    summary = "，".join(f"{SUITES[s]} {n} 项" for s, n in counts.items())
    if failed:
        return human("E530", f"测试未通过（{'、'.join(SUITES[s] for s in failed)}）：{summary}；见上面的输出")
    return ok(f"test 全部通过：{summary}，共 {sum(counts.values())} 项")
