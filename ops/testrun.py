"""eaqs test：跑全部测试（采集、取数、运维、看板四组，各在独立的解释器里跑）。

- 取数测试和看板测试只读一周试跑库：默认用自带的 data/，没有就用配置的数据根；--data 可另指（相对包根）。
- 看板测试里的逐值对账要用 Node（读数模块是网页的 JavaScript）。找不到 Node 就跳过这几项；
  设了 EAQS_REQUIRE_NODE=1 就不许跳过（GitHub 上的自动验证这样设）。EAQS_NODE 可指定 Node 的位置。
- 临时文件写在 runtime/tmp 和测试目录下的临时子目录，不写系统临时目录。
- 子进程不带 TUSHARE_TOKEN，也不带外面设的 EAQS_* 变量；采集和运维测试的 EAQS_DB_DIR 指向一个
  空目录，万一有测试忘了指定临时数据根，也碰不到真实的库。
- 测试只写临时目录，磁盘停线按 GitHub 上那台机器的设定用 1 GB（EAQS_STOP_GB=1），结果不随这台机器的磁盘余量变；
  测停线本身的用例自己另设。
"""
import argparse
import os
import re
import subprocess
import sys

from eaqs_db import paths
from .protocol import human, ok

SUITES = {"engine": "采集", "api": "取数", "ops": "运维", "site": "看板"}
PASS = ("EAQS_REQUIRE_NODE", "EAQS_NODE")  # 看板测试要的两个设置，照传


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
    base.update(TMP=str(tmp), TEMP=str(tmp), TMPDIR=str(tmp), EAQS_STOP_GB="1")
    counts, failed = {}, []
    for suite in (list(SUITES) if a.suite == "all" else [a.suite]):
        env = dict(base)
        if suite in ("api", "site"):
            data = test_data(a.data)
            if not (data / "catalog/tables.parquet").is_file():
                return human("E401", f"找不到一周试跑库：{paths.relative(data)}")
            env["EAQS_DB_DIR"] = str(data)
            if suite == "site":
                env.update({k: os.environ[k] for k in PASS if k in os.environ})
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
