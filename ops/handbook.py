"""eaqs docs build|check：由故障码表（ops/errors.toml）生成两份文档，保证与程序说的是同一套（第二版计划 9.2）。

  docs/RUNBOOK.md                        给人看的完整故障手册：每个码的程序自动做的、怎么查、怎么解决、什么时候找人，
                                         加上三种大故障
  skills/eaqs-db-ops/references/errors.md 给接手的 agent 看的故障码表：只说看到这个码时它该做什么

两份文件开头都写明「由 eaqs docs build 生成，不要手改」。改故障码表以后运行 eaqs docs build；
eaqs docs check 只核对（运维测试也核对），不一致时给 EAQS NEXT: … docs build。
"""
import argparse

from eaqs_db import paths
from . import faults
from .protocol import line, next_step, ok

RUNBOOK = "docs/RUNBOOK.md"
AGENT = "skills/eaqs-db-ops/references/errors.md"
STAMP = "<!-- 由 eaqs docs build 从 ops/errors.toml 生成，不要手改；改了故障码表再运行一次 eaqs docs build -->"
FIRST = {"human": "找人（EAQS HUMAN）", "next": "照做一条命令（EAQS NEXT）", "warn": "提醒（作业照常 EAQS OK）",
         "info": "只记下"}
AGENT_DOES = {"human": "把 `EAQS HUMAN:` 那一行原样发给负责人，停下",
              "next": "原样执行 `EAQS NEXT:` 后面的命令，再重做这一步",
              "warn": "不用做什么：最后一行仍是 `EAQS OK`，提醒写在括号里，照常报告",
              "info": "不用做什么"}
GROUPS = (("E1", "取数（tushare 和网络）"), ("E2", "数据和来源"), ("E3", "写锁、断点、磁盘、文件"),
          ("E4", "环境和包"), ("E5", "看板、MCP、定时器、测试"), ("E6", "发布到公开仓库"), ("E9", "其他"))

PROTOCOL = """\
## 最后一行约定

eaqs 的准备、自检、作业、健康检查、诊断类命令，最后一行只有三种（`ops/protocol.py`）：

| 最后一行 | 退出码 | 意思 |
|---|---|---|
| `EAQS OK …` | 0 | 成功。有提醒时跟在括号里，例如 `EAQS OK 晚档完成（提醒 1 条：E140）` |
| `EAQS NEXT: <一条命令>` | 3 | 原样执行这条命令，再重做当前步骤 |
| `EAQS HUMAN: <故障码> <一句话>` | 4 | 要人处理：把这一行原样交给负责人 |

一个步骤最多自动处理 3 轮（作业的跑前检查、接手的 agent 都照这个数），之后一律转人。
每天的情况先看 `eaqs health`；出了问题用 `eaqs diagnose`，它按下表的码逐条列出证据、怎么查、怎么解决、什么时候找人。
"""

BIG = """\
## 三种大故障（由人决定，程序不自己做）

**tushare 整体不可用超过 1 个交易日**

- 看板全局提示「数据截至 X」，每天的 `eaqs health` 和当日结论照实写。
- 程序只做重试、晚些再取、第二天补，不会拿备用源的数填上。
- 要不要对关键数据集打开备用源，由人决定，走换源命令：
  `eaqs failover open <数据集> --to <备用源> --from <日期> --reason <原因> --approved-by <批准人>`。
- tushare 恢复后 `eaqs failover close <数据集>`：先向 tushare 补取这段日子，对外读数回到纯 tushare，出一份逐值对账表。

**某个接口永久下线**

- 由人决定永久换源：登记接缝日（`sources/registry.toml`），接缝日之前的历史仍是 tushare 的，不重建。
- 价格、成交量、利率这类客观数据，换算单位后按接缝日接上；各家自己算的指标（市盈率、资金流向分类等）不拼接，只作为另一条序列并标明。

**工作站整机损坏**

1. 新机器上取代码（克隆仓库或拷文件夹），照 `docs/HANDOVER.md` 的「新机器从零到跑通」做到全部 `EAQS OK`。
2. 从备份恢复 `db/`，在 `config/local.toml` 写 `[paths] db = "db"`，放好令牌。
3. `eaqs doctor --online`、`eaqs verify`，都是 `EAQS OK` 后装定时器（`eaqs timers install`）。
4. 漏掉的交易日下一次作业会逐日补齐，不用手动补。
"""


def _group(code):
    for prefix, name in GROUPS:
        if code.startswith(prefix):
            return name
    return GROUPS[-1][1]


def _cell(text):
    return str(text).replace("|", "\\|").replace("\n", " ")


def runbook(table):
    out = ["# EAQS-db 故障手册", "", STAMP, "",
           f"故障码共 {len(table)} 个，出自 `ops/errors.toml`（作业、健康检查、诊断都按它说话）。"
           "每个码至少有一个故障注入测试（测试名以 `test_E<码>` 开头），接手用的零智能代理在这些故障下的表现见 "
           "`tests/ops/test_zero_agent.py`。", "", PROTOCOL, "## 故障码一览", "",
           "| 码 | 故障 | 第一次出现 | 什么时候找人 |", "|---|---|---|---|"]
    for code, e in table.items():
        out.append(f"| [{code}](#{code.lower()}) | {_cell(e['title'])} | {FIRST[e['first']]} | {_cell(e['escalate'])} |")
    out.append("")
    current = None
    for code, e in table.items():
        group = _group(code)
        if group != current:
            out += [f"## {group}", ""]
            current = group
        out += [f"### {code}", "", f"**{e['title']}**", "",
                f"- 第一次出现：{FIRST[e['first']]}",
                f"- 程序自动做的：{e['auto']}",
                f"- 怎么查：{e['check']}",
                f"- 怎么解决：{e['fix']}",
                f"- 什么时候找人：{e['escalate']}", ""]
    out.append(BIG)
    return "\n".join(out).rstrip("\n") + "\n"


def agent_errors(table):
    out = ["# 故障码（给接手的 agent）", "", STAMP, "",
           "你不用记这张表，也不用判断：每条命令只看最后一行，照 SKILL.md 的 5 条规则做。",
           "这张表只帮你看懂负责人可能问的「这个码是什么」。完整的手册在包里的 `docs/RUNBOOK.md`。", "",
           "| 码 | 是什么 | 程序自己会做的 | 你要做的 |", "|---|---|---|---|"]
    for code, e in table.items():
        out.append(f"| {code} | {_cell(e['title'])} | {_cell(e['auto'])} | {AGENT_DOES[e['first']]} |")
    out += ["", "同一个码第一次出现时多半只是提醒；连续出现到上表「什么时候找人」的条件，程序自己会改成 `EAQS HUMAN`，"
                "你照规则 1 转给负责人就行。"]
    return "\n".join(out) + "\n"


def render():
    table = faults.table()
    return {RUNBOOK: runbook(table), AGENT: agent_errors(table)}


def stale():
    """→ 与故障码表不一致的文件（相对包根）。"""
    out = []
    for rel, text in render().items():
        f = paths.HOME / rel
        if not f.is_file() or f.read_text(encoding="utf-8") != text:
            out.append(rel)
    return out


def main(argv):
    p = argparse.ArgumentParser(prog="eaqs docs", description="由故障码表生成故障手册和技能的故障码参考")
    p.add_argument("action", choices=("build", "check"))
    a = p.parse_args(argv)
    if a.action == "check":
        bad = stale()
        for rel in bad:
            line("不符", f"{rel} 与 ops/errors.toml 不一致")
        if bad:
            return next_step("docs build")
        return ok(f"docs check：{len(render())} 份文档与故障码表一致")
    for rel, text in render().items():
        f = paths.HOME / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        with f.open("w", encoding="utf-8", newline="\n") as h:
            h.write(text)
        line("写入", rel)
    return ok(f"docs build：由故障码表生成 {len(render())} 份文档")
