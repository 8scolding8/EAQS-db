# EAQS-db 交接

给接手这台机器日常运行的 agent 和人。按 9B 级别的小模型设计：接手的 agent 只要会「执行一条命令，看最后一行」。
判断都在程序里：每条命令的最后一行只有 `EAQS OK`、`EAQS NEXT`、`EAQS HUMAN` 三种（见 [故障手册](RUNBOOK.md) 开头）。

## 一、交接提示词

搬到新机器、程序已经能跑（下面第二节做完）以后，把这段原样发给接手的 agent：

```text
你现在接手 EAQS-db 行情数据库的日常运行。只按下面做，不要自己发挥。
禁止：执行 eaqs 以外的命令；改代码；改 data/ 或 db/ 里的文件；换数据源；把令牌写进任何文件或消息；删除任何东西。
所有命令都在数据库文件夹里执行。Linux 用 ./eaqs，Windows 用 eaqs.cmd。
1. 读 skills/eaqs-db-ops/SKILL.md。
2. 执行 ./eaqs doctor --online，看最后一行：
   EAQS OK 开头 → 做第 3 步。
   EAQS NEXT: 后面是一条命令 → 原样执行它，再重做第 2 步。第 2 步最多做 3 次。
   EAQS HUMAN: 开头 → 把这一行原样发给负责人，然后停下。
   不是这三种 → 把最后 20 行发给负责人，然后停下。
3. 执行 ./eaqs health，把最后一行告诉负责人。
4. 以后每天按 SKILL.md 的「每天」一节做。
```

技能文件夹 `skills/eaqs-db-ops/` 是自足的，可以整个拷进 agent 读技能的地方（Claude Code 是 `~/.claude/skills/` 或项目里的 `.claude/skills/`；Hermes 到工作站部署时对照它的官方文档放）。

## 二、新机器从零到跑通

### 1. 先准备（人做）

- 取得整个文件夹：`git clone` 公开仓库，或者把整个文件夹拷过去（可以改名、放在任何位置，路径里可以有空格和中文）。
- 装 Python 3.13。机器上有好几个 Python，或者 `py -3.13`、`python` 找不到它时，第一次 setup 用 3.13 的完整路径：在包根执行 `<3.13 的完整路径> eaqs.py setup`，或者先把环境变量 `EAQS_PYTHON` 设成这个路径再执行 `./eaqs setup`。setup 会记下这个解释器（不满足锁定版本时改为在包里建 `.venv`），以后直接用 `./eaqs`，不用再设 `EAQS_PYTHON`（设着会盖过 `.venv` 和记下的解释器）。
- 装 Node 24（只有看板的逐值对账测试要用；没有 Node 时测试跳过那几项）。
- 磁盘、网络、令牌见 [环境清单](ENVIRONMENT.md)。

### 2. 照着执行

下面这一段用的是包里自带的一周库 `data/`：不要令牌，不向 tushare 取数（setup 装依赖时要联网）。

<!-- eaqs-steps: fresh -->
1. `./eaqs setup` → `EAQS OK setup`
2. `./eaqs doctor` → `EAQS OK doctor 自检通过`
3. `./eaqs test` → `EAQS OK test 全部通过`（要跑几分钟到二十几分钟）
4. `./eaqs recheck` → `EAQS OK recheck 重新校验与库里存的结果相同`
5. `./eaqs health` → `EAQS OK health 正常`
<!-- /eaqs-steps -->

每一步都照 SKILL.md 的 5 条规则看最后一行。全部 `EAQS OK` 就说明程序在这台机器上装好了，结果与发布那台机器逐字相同。

**这一段就是测试。** GitHub 上的自动验证每次推送都在全新的 Ubuntu 和 Windows 机器上，先装好 Python（就是上面「先准备」那一步），再用零智能代理 `tools/zero_agent.py` 原样执行这一段：它只会 5 条规则，不懂数据库。文档里的步骤和程序的输出有一处对不上，自动验证就变红。在自己的机器上照样跑一遍：

```text
python tools/zero_agent.py docs/HANDOVER.md --block fresh
```

最后一行 `ZERO-AGENT DONE …` 就是全部通过。`eaqs ci-local` 也是走这一遍（复现 GitHub 上变红时用）。

### 3. 换成正式库，开始每天更新（工作站上，人和 agent 配合）

1. 人：把 tushare 令牌放进包里的 `secrets/tushare_token.txt`（文件里只有一个令牌），或设环境变量 `TUSHARE_TOKEN`。不要把令牌发到聊天里。
2. 人：正式库从备份恢复（或拷贝）到包里的 `db/`，在 `config/local.toml` 写：

   ```toml
   [paths]
   db = "db"
   ```

3. agent：照 SKILL.md 的「接手新机器」一节做（setup、doctor --online、test、timers install、health）。
   - `timers install` 只支持 Linux（systemd 用户定时器）。Windows 上它会给 `EAQS HUMAN: E520`，由人在任务计划程序里每天北京时间 08:30、20:00、23:00 各运行一次 `eaqs.cmd job morning`、`eaqs.cmd job evening`、`eaqs.cmd job late`。
   - Linux 上要让定时器在没登录时也触发，管理员要为运行作业的用户开 linger（`EAQS HUMAN: E520` 会写明）。
4. agent：以后每天按 SKILL.md 的「每天」一节做。

## 三、分工

| 谁 | 做什么 |
|---|---|
| 系统定时器 | 每天北京时间 08:30 晨档、20:00 晚档、23:00 补档触发 `eaqs job …`：取数、入库、校验、重建看板、写当日结论（数据根里的 `_status/today.txt`）。漏跑的交易日下一次逐日补齐 |
| 接手的 agent | 每天 `./eaqs health`，把最后一行报给负责人；看到 `EAQS NEXT` 照做；看到 `EAQS HUMAN` 原样转给负责人 |
| 负责人 | 处理 `EAQS HUMAN`（照 [故障手册](RUNBOOK.md) 查）；数据对不对、要不要重取、要不要换源都由人定 |

## 四、怎么证明小模型也能接手

- **文档即测试**：上面「照着执行」一段由 GitHub 上的自动验证原样执行（见第二节）。
- **零智能代理**：`tools/zero_agent.py` 只会 SKILL.md 的 5 条规则。运维测试 `tests/ops/test_zero_agent.py` 让它在故障码表里全部 31 种故障注入下，跑 SKILL.md 的「每天」「出故障」「接手新机器」三段步骤，以及负责人给的单条命令（入库、换源、看板服务、核对数据文件、发布、重新校验）：该照做的照做后回到 `EAQS OK`，只有提醒的照常做完，该找人的停在正确的码上，交出去的就是程序写的那一行。没有一种需要它自己判断。
- **还没做的**：真的小模型实测，留到工作站在 Hermes 加选定的本地模型上做一次交接演练。
