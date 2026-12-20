"""零智能代理：只会 skills/eaqs-db-ops/SKILL.md 里那 5 条规则的「接手人」（第二版计划 9.4）。

它不懂数据库，也不理解输出的意思，只看每条命令输出的最后一行。拿它代替 agent：
- GitHub 上的自动验证用它照 docs/HANDOVER.md 原样执行。文档里的步骤和程序的输出对不上，就变红；
- 运维测试（tests/ops/test_zero_agent.py）用它在注入的各种故障下跑技能里的几个场景。
它能做完，或者在该找人的地方正确停下，就说明接手不需要聪明的模型。

5 条规则（与 SKILL.md 一一对应）：
  1. 最后一行以 EAQS HUMAN: 开头（不管是哪条命令输出的）：把这一行原样交给负责人，停下。
  2. 这一步的命令输出 EAQS NEXT: <命令>：原样执行这条命令，然后重做这一步。
  3. 这一步的命令输出 EAQS OK …：这一步完成，做下一步。
  4. 同一步做了 3 次还不是 EAQS OK：把最后一行交给负责人，停下。
  5. 这一步的命令最后一行不是这三种（报错、卡住、没有输出）：把最后 20 行交给负责人，停下。
外加 SKILL.md 禁止清单的第一条：只执行 ./eaqs（Windows 上 eaqs.cmd）开头的命令。
EAQS NEXT 给的命令不是这样开头的，不执行，把那一行交给负责人。

文档里的步骤这样写，用 HTML 注释圈出一段；只认圈内「编号. `./eaqs …` → …」这样的行：
  <!-- eaqs-steps: fresh -->
  1. `./eaqs setup` → `EAQS OK setup`
  2. `./eaqs diagnose` → 不管最后一行是什么，把全部输出发给负责人，然后停下。
  <!-- /eaqs-steps -->
箭头后面紧跟反引号里的 `EAQS OK …`：预期的最后一行（开头一致即可）。不是这样的：报告型的步骤，
跑完把全部输出交给负责人，停下。

用法（只用 Python 标准库；在包根或任何地方运行都行，命令在包根执行）：
  python tools/zero_agent.py docs/HANDOVER.md --block fresh
  python tools/zero_agent.py skills/eaqs-db-ops/SKILL.md --block daily [--timeout 3600]
命令照原样交给系统的命令行（Linux 是 /bin/sh，Windows 是 cmd）执行，环境变量照传，输出边跑边显示。
最后一行：
  ZERO-AGENT DONE …       每一步都是 EAQS OK，而且与文档写的预期一致（退出码 0）
  ZERO-AGENT HANDOFF …    转给了负责人（退出码 1）
  ZERO-AGENT MISMATCH …   做完了，但有的步骤最后一行与文档写的预期不一致，文档或程序要改（退出码 2）
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import threading
import time

HOME = Path(__file__).resolve().parent.parent
LAUNCHER = "eaqs.cmd" if os.name == "nt" else "./eaqs"   # 与 ops/protocol.py 的 launcher() 相同
ROUNDS = 3   # 规则 4
TAIL = 20    # 规则 5
OPEN = re.compile(r"<!--\s*eaqs-steps:\s*([\w-]+)\s*-->")
CLOSE = re.compile(r"<!--\s*/eaqs-steps\s*-->")
STEP = re.compile(r"^\s*\d+\.\s+`(\./eaqs(?: [^`]+)?)`\s*→\s*(.+?)\s*$")
EXPECT = re.compile(r"^`(EAQS OK[^`]*)`")
STUCK = "（卡住了：超时，已停掉）"


@dataclass
class Step:
    command: str              # 文档里的写法（./eaqs …）
    expect: str | None        # 预期的最后一行的开头；None 是报告型的步骤
    text: str                 # 文档里那一行的原文


@dataclass
class Result:
    outcome: str              # done：每一步都 EAQS OK；handoff：交给了负责人
    rule: str                 # 怎么结束的：done、1、4、5、report（报告型的步骤）、refused（不是 eaqs 的命令）
    sent: str                 # 交给负责人的内容（done 时是最后一步的最后一行）
    trace: list = field(default_factory=list)       # [(执行的命令, 它的最后一行)]
    mismatches: list = field(default_factory=list)  # [(文档里的命令, 预期, 实际的最后一行)]


def read_steps(path, block):
    """读文档里 eaqs-steps: <block> 那一段的步骤。"""
    inside = found = False
    steps = []
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        m = OPEN.search(raw)
        if m:
            inside = m.group(1) == block
            found = found or inside
            continue
        if CLOSE.search(raw):
            inside = False
            continue
        s = STEP.match(raw) if inside else None
        if s:
            e = EXPECT.match(s.group(2))
            expect = e.group(1).rstrip("…").rstrip() if e else None
            steps.append(Step(s.group(1), expect, raw.strip()))
    if not found:
        raise ValueError(f"{path} 里没有 <!-- eaqs-steps: {block} --> 这一段")
    if not steps:
        raise ValueError(f"{path} 的 eaqs-steps: {block} 一段里没有步骤")
    return steps


def local(command, launcher=LAUNCHER):
    """文档里的 ./eaqs 换成这台机器的写法（Windows 上是 eaqs.cmd）。"""
    if command == "./eaqs" or command.startswith("./eaqs "):
        return launcher + command[len("./eaqs"):]
    return command


def ours(command, launcher=LAUNCHER):
    return command == launcher or command.startswith(launcher + " ")


def lines_of(text):
    return [x.rstrip() for x in text.splitlines() if x.strip()]


def last_line(text):
    found = lines_of(text)
    return found[-1].strip() if found else ""


def tail(text, n=TAIL):
    return "\n".join(lines_of(text)[-n:])


def follow(steps, run, rounds=ROUNDS, launcher=LAUNCHER):
    """照 5 条规则走完 steps。run(命令) → (输出文字, 是否卡住)。→ Result。"""
    trace, mismatches = [], []

    def handoff(rule, sent):
        return Result("handoff", rule, sent, trace, mismatches)

    final = ""
    for step in steps:
        command = local(step.command, launcher)
        for attempt in range(1, rounds + 1):
            out, stuck = run(command)
            last = last_line(out)
            trace.append((command, STUCK if stuck else last))
            if step.expect is None:                        # 报告型：全部输出交给负责人
                return handoff("report", out.strip() + (("\n" + STUCK) if stuck else ""))
            if stuck:
                return handoff("5", tail(out) + "\n" + STUCK)
            if last.startswith("EAQS HUMAN:"):            # 规则 1
                return handoff("1", last)
            if last.startswith("EAQS OK"):                 # 规则 3
                if not last.startswith(step.expect):
                    mismatches.append((step.command, step.expect, last))
                final = last
                break
            if not last.startswith("EAQS NEXT:"):          # 规则 5
                return handoff("5", tail(out))
            if attempt == rounds:                          # 规则 4
                return handoff("4", last)
            todo = last[len("EAQS NEXT:"):].strip()        # 规则 2
            if not ours(todo, launcher):
                return handoff("refused", last)
            out, stuck = run(todo)
            trace.append((todo, STUCK if stuck else last_line(out)))
            if stuck:
                return handoff("5", tail(out) + "\n" + STUCK)
            if last_line(out).startswith("EAQS HUMAN:"):   # 规则 1：照做的那条命令也可能要找人
                return handoff("1", last_line(out))
    return Result("done", "done", final, trace, mismatches)


def _stop(proc):
    """停掉卡住的命令和它启动的进程。"""
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except OSError:
        pass
    try:
        proc.kill()
    except OSError:
        pass


def shell(timeout, cwd=HOME, echo=True):
    """真的执行：命令交给系统的命令行，在包根执行，输出边跑边显示。→ run(命令)。"""
    def run(command):
        if echo:
            print(f"$ {command}", flush=True)
        extra = {} if os.name == "nt" else {"start_new_session": True}
        proc = subprocess.Popen(command, shell=True, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, **extra)
        chunks = []

        def pump():
            for raw in proc.stdout:
                text = raw.decode("utf-8", errors="replace")
                chunks.append(text)
                if echo:
                    print(text, end="", flush=True)

        reader = threading.Thread(target=pump, daemon=True)
        reader.start()
        stuck = False
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            stuck = True
            _stop(proc)
        reader.join(10)
        return "".join(chunks), stuck
    return run


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    p = argparse.ArgumentParser(prog="zero_agent", description="零智能代理：照文档里的一段步骤执行，只按 5 条规则看最后一行")
    p.add_argument("doc", help="文档（相对包根或绝对路径），例如 docs/HANDOVER.md")
    p.add_argument("--block", required=True, help="文档里 eaqs-steps 的段名，例如 fresh、daily")
    p.add_argument("--timeout", type=float, default=3600, help="一条命令最多等多少秒，超过算卡住（默认 3600）")
    a = p.parse_args(argv)
    doc = Path(a.doc)
    doc = doc if doc.is_absolute() else HOME / doc
    try:
        steps = read_steps(doc, a.block)
    except (OSError, ValueError) as exc:
        print(f"ZERO-AGENT HANDOFF: 读不了步骤：{exc}", flush=True)
        return 1
    print(f"零智能代理：照 {a.doc} 的「{a.block}」一段执行 {len(steps)} 步，只看每条命令的最后一行", flush=True)
    for i, s in enumerate(steps, 1):
        print(f"  {i}. {local(s.command)} → {s.expect or '报告：全部输出交给负责人'}", flush=True)
    started = time.monotonic()
    r = follow(steps, shell(a.timeout))
    secs = time.monotonic() - started
    print("==== 零智能代理走过的路", flush=True)
    for command, last in r.trace:
        print(f"  {command}  →  {last}", flush=True)
    if r.outcome == "done" and not r.mismatches:
        print(f"ZERO-AGENT DONE: {len(steps)} 步都是 EAQS OK，用时 {secs:.0f} 秒；最后一行「{r.sent}」", flush=True)
        return 0
    if r.outcome == "done":
        for command, expect, last in r.mismatches:
            print(f"  [不一致] {command}：文档写「{expect}」，实际「{last}」", flush=True)
        print(f"ZERO-AGENT MISMATCH: {len(r.mismatches)} 步的最后一行与文档不一致（见上），文档或程序要改", flush=True)
        return 2
    why = {"1": "第 1 条（EAQS HUMAN）", "4": "第 4 条（同一步 3 次还不是 EAQS OK）",
           "5": "第 5 条（最后一行不是约定的三种）", "report": "报告型的步骤",
           "refused": "禁止清单（EAQS NEXT 给的不是 eaqs 的命令）"}[r.rule]
    print("==== 交给负责人的内容", flush=True)
    print(r.sent, flush=True)
    print(f"ZERO-AGENT HANDOFF: 按{why}交给负责人，用时 {secs:.0f} 秒", flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
