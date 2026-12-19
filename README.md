# EAQS-db 行情数据库

以 A 股为主的本地行情数据库。tushare 为主源（190 个接口），数据存为 Parquet 文件，用 DuckDB 做只读查询，自带 MCP 服务。

整个文件夹就是部署包：拷走或从 GitHub 克隆后，`setup`、`doctor` 两条命令通过就能用。程序里不写绝对路径，文件夹可以改名、放到任何位置。

> 自带的 `data/` 是一周试跑数据，只用于展示数据库格式和看板。数据来自 tushare 等来源，版权归来源方。

## 快速开始

需要 Python 3.13。Linux、macOS 用 `./eaqs`，Windows 用 `eaqs.cmd`，下文写作 `eaqs`。

```
eaqs setup     # 当前 Python 符合 requirements.lock 就直接用；不符合就在包里建 .venv 按锁定版本安装
eaqs doctor    # 自检，最后一行应是 EAQS OK
eaqs test      # 全部测试：采集、取数、运维三组，最后一行应是 EAQS OK
```

PATH 里没有合适的 Python 时，第一次用 Python 的完整路径运行 `eaqs.py setup`，之后启动器会记住这个解释器（记在 `runtime/python.txt`）。整个文件夹拷到另一台机器时，记下的解释器在那台机器上不存在，启动器会自动跳过它；在新机器上重跑一次 `setup` 即可。

## 常用命令

| 命令 | 用途 |
|---|---|
| `eaqs doctor [--online]` | 自检包结构、依赖、配置、数据、写锁、磁盘、令牌；`--online` 再向 tushare 做一次最便宜的调用 |
| `eaqs update [--morning]` | 每日更新：取数 → 入库 → 清单 → 目录 → 校验 → 状态 → 看板，漏跑的交易日自动补齐 |
| `eaqs check` | 校验全部表并刷新状态 |
| `eaqs status` | 刷新状态和状态页 |
| `eaqs mcp` | 启动只读 MCP 服务（默认 stdio，服务名 `eaqs-db`） |
| `eaqs backfill …` | 全量或分批下载（见 [采集程序说明](docs/engine.md)） |

自检类命令的最后一行只有三种：`EAQS OK …`（成功）、`EAQS NEXT: <一条命令>`（照做后重试）、`EAQS HUMAN: <故障码> <一句话>`（交给负责人）。

## 目录

```
eaqs  eaqs.cmd  eaqs.py   启动器和唯一入口
eaqs_db/                  采集、入库、校验、数据目录（路径都由 eaqs_db/paths.py 算）
eaqs_api/                 只读取数和 MCP
ops/                      准备环境、自检、测试
tests/                    全部测试（engine 采集、api 取数、ops 运维）
tools/                    采集合同生成器
docs/                     说明
config/eaqs.toml          配置：只有相对路径和开关
requirements.lock         依赖的确切版本
data/                     自带的一周库（公开）

以下只在本机，不进仓库：
db/                       本机工作库
config/local.toml         本机设置（用哪个库、令牌文件在哪）
secrets/                  令牌
runtime/                  日志、导出、临时文件，可随时删
```

## 配置

`config/eaqs.toml` 里的路径都相对于包根。本机设置写在 `config/local.toml`，同名项以它为准，例如：

```toml
[paths]
db = "db"          # 用本机工作库，而不是自带的一周库
```

令牌放在 `secrets/tushare_token.txt`，或用环境变量 `TUSHARE_TOKEN`。令牌不进仓库，也不要写进命令行。

## 说明文档

- [采集程序说明](docs/engine.md)：下载、更新、校验、数据目录
- [取数说明](docs/api.md)：七个取数函数、只读 SQL、MCP 服务
