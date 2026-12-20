"""eaqs ci-local：在这台机器上照 GitHub 自动验证（.github/workflows/verify.yml）的步骤走一遍，用来复现变红（E530）。

步骤和 GitHub 上一样，只是不重建环境：
  setup --check → 照 docs/HANDOVER.md 原样执行（零智能代理 tools/zero_agent.py 跑「fresh」一段：
  setup、doctor、test、recheck、health，只看每条命令的最后一行）
设定也和 GitHub 上那台机器一样：数据根用包里自带的一周库 data/，磁盘停线 1 GB，看板测试要求 Node（EAQS_REQUIRE_NODE=1），
不带令牌和外面设的 EAQS_* 变量。
每步在独立的解释器里跑，输出照原样显示；有一步不通过就停，最后一行 EAQS HUMAN: E530 写明是哪一步、那一步的最后一行。
"""
import argparse
import os
import subprocess
import sys

from eaqs_db import paths
from .protocol import human, line, ok

EAQS = [sys.executable, "-I", "-B", "-X", "utf8", str(paths.HOME / "eaqs.py")]
AGENT = [sys.executable, "-I", "-B", "-X", "utf8", str(paths.HOME / "tools" / "zero_agent.py")]
STEPS = (("setup --check", [*EAQS, "setup", "--check"]),
         ("照 docs/HANDOVER.md 原样执行", [*AGENT, "docs/HANDOVER.md", "--block", "fresh"]))
PASS = ("EAQS_NODE",)  # 指定 Node 位置的设置照传


def environment():
    env = {k: v for k, v in os.environ.items() if k != "TUSHARE_TOKEN" and not k.startswith("EAQS_")}
    env.update({k: os.environ[k] for k in PASS if k in os.environ})
    env.update(EAQS_DB_DIR=str(paths.HOME / "data"), EAQS_STOP_GB="1", EAQS_REQUIRE_NODE="1")
    return env


def run(argv, env):
    """→ (退出码, 最后一个非空行)。输出边跑边显示。"""
    proc = subprocess.Popen(argv, cwd=paths.HOME, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            encoding="utf-8", errors="replace")
    last = ""
    for text in proc.stdout:
        print(text, end="", flush=True)
        if text.strip():
            last = text.strip()
    return proc.wait(), last


def main(argv):
    p = argparse.ArgumentParser(prog="eaqs ci-local",
                                description="照 GitHub 自动验证的步骤在本机走一遍：setup --check，再照 docs/HANDOVER.md 原样执行")
    p.parse_args(argv)
    if not (paths.HOME / "data" / "catalog/tables.parquet").is_file():
        return human("E401", "包里没有自带的一周库 data/，GitHub 上的验证要用它；请重新克隆")
    env = environment()
    for name, args in STEPS:
        print(f"==== ci-local：{name}", flush=True)
        code, last = run(args, env)
        if code:
            line("失败", f"{name} 没通过（退出码 {code}）：{last[:300]}")
            return human("E530", f"ci-local：{name} 没通过，与 GitHub 上变红的那一步对照（它的最后一行：{last[:200]}）")
        line("通过", f"{name}：{last[:200]}")
    return ok("ci-local：setup --check、照 docs/HANDOVER.md 原样执行都通过（与 GitHub 上的步骤相同）")
