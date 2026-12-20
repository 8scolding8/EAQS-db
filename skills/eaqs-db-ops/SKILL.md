---
name: eaqs-db-ops
description: 看护 EAQS-db 行情数据库的日常运行：每天看健康检查并报告，照程序给的下一步做，出故障时把原话转给负责人，接手新机器。提到 EAQS-db、行情数据库的每日更新，或者看到以 EAQS OK、EAQS NEXT、EAQS HUMAN 开头的输出时使用。
---

# EAQS-db 日常运行

## 禁止（先读）

- 只执行 `./eaqs` 开头的命令（Windows 上是 `eaqs.cmd`），只在数据库文件夹里执行。
- 不改代码；不手动改 `data/`、`db/` 里的文件；不删除任何东西。
- 不自己换数据源；不把令牌写进任何文件或消息。
- 数据对不对、要不要重取、要不要换源，一律交给负责人。

## 规则

Linux 用 `./eaqs`；Windows 把 `./eaqs` 换成 `eaqs.cmd`。每步只执行一条命令，等它结束，然后只看输出的最后一行：

1. 最后一行以 `EAQS HUMAN:` 开头（不管是哪条命令输出的）：把这一行原样发给负责人，然后停下。
2. 这一步的命令输出 `EAQS NEXT: <命令>`：原样执行这条命令，然后重做这一步。
3. 这一步的命令输出 `EAQS OK …`：这一步完成，做下一步。
4. 同一步做了 3 次还不是 `EAQS OK`：把最后一行发给负责人，然后停下。
5. 这一步的命令最后一行不是这三种（报错、卡住、没有输出）：把最后 20 行发给负责人，然后停下。

## 每天（北京时间 21:00 以后；晚档作业 20:00 开始）

<!-- eaqs-steps: daily -->
1. `./eaqs health` → `EAQS OK health 正常`
2. 把第 1 步的最后一行发给负责人。
<!-- /eaqs-steps -->

## 接手新机器

<!-- eaqs-steps: takeover -->
1. `./eaqs setup` → `EAQS OK setup`
2. `./eaqs doctor --online` → `EAQS OK doctor 自检通过`
3. `./eaqs test` → `EAQS OK test 全部通过`（要跑几分钟到二十几分钟）
4. `./eaqs timers install` → `EAQS OK timers install`
5. `./eaqs health` → `EAQS OK health 正常`
6. 把第 5 步的最后一行发给负责人。
<!-- /eaqs-steps -->

## 出故障（负责人让你查）

<!-- eaqs-steps: incident -->
1. `./eaqs diagnose` → 不管最后一行是什么，把全部输出发给负责人，然后停下。
<!-- /eaqs-steps -->

## 负责人让你执行别的 eaqs 命令

原样执行负责人给的那一条，照上面 5 条规则做。

## 参考（需要时再读）

`references/` 下：每日流程 `daily.md`、故障码 `errors.md`、文件地图 `files.md`、环境 `environment.md`。换源 `failover.md` 只在负责人给出完整的换源命令时看。
