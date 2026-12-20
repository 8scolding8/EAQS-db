# EAQS-db 环境清单

装一台新机器之前看这一页。装的步骤见 [交接](HANDOVER.md) 第二节。

## 机器

| 项 | 要求 |
|---|---|
| 系统 | Ubuntu（任务书定的工作站）或 Windows。两种系统每次推送都由 GitHub 上的全新机器验证一遍 |
| Python | 3.13。依赖的确切版本（含下级依赖）在 `requirements.lock`，`eaqs setup` 在包里建 `.venv` 按它安装；环境不跟着文件夹拷，每台机器各建一次 |
| Node | 24。只有看板的逐值对账测试用；没有时 `eaqs test` 跳过那几项 |
| 定时器 | Linux：`eaqs timers install` 生成 systemd 用户定时器（要为运行作业的用户开 linger）。Windows：人在任务计划程序里装 |
| 时间 | 程序自己按北京时间算（交易日、作业时刻、当日结论），不看机器的时区设置 |

## 磁盘

| 项 | 大小 |
|---|---|
| 程序加自带的一周库 `data/` | 约 0.2 GB |
| 一周的工作库 `db/` | 约 0.7 GB（数据到 12-17 时实测 665 MB、3,534 个文件） |
| 正式库（全量） | 约 31 GB（我估，没有实测依据），另外留 20 GB 余量 |
| 磁盘停线 | 数据根所在磁盘可用空间低于 20 GB（`config/eaqs.toml` 的 `[disk] stop_gb`）就停止写入，报 E310 |

## 网络

| 什么时候 | 连哪里 |
|---|---|
| 每日更新、`eaqs doctor --online` | 只连 tushare 的接口地址 `https://api.tushare.pro`（关闭重定向和环境代理） |
| 替代源 | 各自的网站；现在唯一在用的东方财富 10 年国债是文件型来源，每日更新不连它 |
| 安装 | `eaqs setup` 连 Python 包索引；取代码连 GitHub |
| 看板网页、MCP | 不连任何外部地址；`eaqs serve` 默认只监听本机 `127.0.0.1:8765` |

## 令牌和密钥（都不进仓库）

| 什么 | 放哪 | 现在 |
|---|---|---|
| tushare 令牌 | 包里的 `secrets/tushare_token.txt`（文件里只有一个令牌），或环境变量 `TUSHARE_TOKEN` | 要 |
| 看板和 MCP 的访问名单 | `secrets/access.toml`，用 `eaqs access` 管，令牌只存哈希 | 开访问权限时要 |
| 腾讯云存储的密钥、推送渠道、Hermes 的模型接口密钥 | 到工作站部署时定 | 以后 |

`eaqs doctor` 只说令牌在不在、格式对不对；`eaqs doctor --online` 用最便宜的一次调用确认令牌能用。令牌不显示、不写日志。
每次提交前的隐私扫描（`eaqs scan`）会拦下仓库文件里的令牌原文。

## 本机设置 `config/local.toml`

不进仓库，同名项以它为准。常用的几项：

```toml
[paths]
db = "db"            # 用这台机器的工作库或正式库（默认是自带的一周库 data/）

[tushare]
token_file = "secrets/tushare_token.txt"

[disk]
stop_gb = 20
```

环境变量可以临时覆盖：`EAQS_DB_DIR`（数据根，须写绝对路径）、`TUSHARE_TOKEN`（令牌）、`EAQS_PYTHON`（启动器用的 Python）。
