# EAQS-db 行情数据库

以 A 股为主的本地行情数据库。tushare 为主源（190 个接口），数据存为 Parquet 文件，用 DuckDB 做只读查询，自带 MCP 服务。

整个文件夹就是部署包：拷走或从 GitHub 克隆后，`setup`、`doctor` 两条命令通过就能用。程序里不写绝对路径，文件夹可以改名、放到任何位置。

> 自带的 `data/` 是一周试跑数据，只用于展示数据库格式和看板。数据来自 tushare 等来源，版权归来源方。
> 本仓库没有附开源许可证：公开可见，不等于授权使用。

## 快速开始

需要 Python 3.13。Linux、macOS 用 `./eaqs`，Windows 用 `eaqs.cmd`，下文写作 `eaqs`。

```
eaqs setup     # 当前 Python 符合 requirements.lock 就直接用；不符合就在包里建 .venv 按锁定版本安装
eaqs doctor    # 自检，最后一行应是 EAQS OK
eaqs test      # 全部测试：采集、取数、运维、看板四组，最后一行应是 EAQS OK
eaqs serve --open   # 本机看板：只监听本机地址，用默认浏览器打开（Windows 上可以双击「启动看板.cmd」）
```

看板组里的逐值对账要用 Node（18 以上）；没有 Node 时这几项跳过，其余照跑。

新机器从零到跑通、交给 agent 日常运行的完整步骤见 [交接说明](docs/HANDOVER.md)。

PATH 里没有合适的 Python 时，第一次用 Python 的完整路径运行 `eaqs.py setup`，之后启动器会记住这个解释器（记在 `runtime/python.txt`）。整个文件夹拷到另一台机器时，记下的解释器在那台机器上不存在，启动器会自动跳过它；在新机器上重跑一次 `setup` 即可。

## 常用命令

| 命令 | 用途 |
|---|---|
| `eaqs doctor [--online]` | 自检包结构、依赖、配置（含访问设置）、数据、写锁、磁盘、令牌；`--online` 再向 tushare 做一次最便宜的调用 |
| `eaqs update [--morning]` | 每日更新：取数 → 入库 → 清单 → 目录 → 校验 → 状态 → 看板，漏跑的交易日自动补齐 |
| `eaqs check` | 校验全部表并刷新状态 |
| `eaqs status` | 刷新状态和状态页 |
| `eaqs site build` | 生成看板网页要读的站点数据（数据根里的 `_site/`）；更新、入库、换源、发布后都会自动重建 |
| `eaqs serve [--open] [--port 8765] [--data <目录>] [--no-mcp]` | 本机看板服务：默认只监听 127.0.0.1，只读；提供 `site/` 下的网页、数据文件的分段读和只读 MCP（同一地址的 `/mcp`） |
| `eaqs mcp` | 启动只读 MCP 服务（stdio，服务名 `eaqs-db`），由 AI 客户端按登记的命令启动 |
| `eaqs mcp config [claude-code\|hermes\|json]` | 按这台电脑打印把 `eaqs-db` 接到 AI 客户端的写法（与看板「接到 AI」页逐字相同） |
| `eaqs mcp --selftest` | 照 `eaqs mcp config` 的命令用官方 MCP 客户端起服务，7 个工具各调一次 |
| `eaqs access add\|remove\|list\|check` | 访问名单和访问设置（见下文「MCP 和访问权限」） |
| `eaqs backfill …` | 全量或分批下载（见 [采集程序说明](docs/engine.md)） |

自检类命令的最后一行只有三种：`EAQS OK …`（成功）、`EAQS NEXT: <一条命令>`（照做后重试）、`EAQS HUMAN: <故障码> <一句话>`（交给负责人）。

## 无人值守：定时作业、健康检查、故障码

每天按北京时间叫三次作业：20:00 晚档、23:00 补档、次日 08:30 晨档。程序自己算北京时间，不看这台机器的时区设置；休市日只补漏跑的交易日。定时作业只更新工作库，数据根是自带的一周库 `data/` 时不跑。

| 命令 | 用途 |
|---|---|
| `eaqs job evening\|late\|morning` | 定时作业：跑前检查 → 更新（漏跑的交易日逐日补齐；网络、服务端、限流失败的表 10 分钟后整轮再试 1 次）→ 校验 → 看板没刷新就重建 → 写当日结论（数据根里的 `_status/today.txt`，三行，给推送用） |
| `eaqs health` | 现在好不好：最近一次作业、定时作业按时没有、数据截至哪天、写锁、上次更新没完成、看板、磁盘、来源纯度、校验失败的表 |
| `eaqs diagnose` | 出问题时看是哪一种：按故障码列出证据（tushare 原话、哪些表、多少次）、怎么查、怎么解决、什么时候找人 |
| `eaqs timers install\|status\|remove\|print` | Linux（systemd 用户定时器），按包现在的位置生成，错过的开机后补跑；没登录也要触发时请管理员开 linger。Windows 上用任务计划程序在这三个时刻运行 `eaqs.cmd job …` |
| `eaqs verify` | 逐个数据文件算摘要，与清单核对，找出被删、被改、损坏的文件 |
| `eaqs ci-local` | 照 GitHub 自动验证的步骤在本机走一遍（复现变红） |
| `eaqs docs build\|check` | 由故障码表生成故障手册 `docs/RUNBOOK.md` 和技能里的故障码参考；`check` 只核对 |

作业的最后一行也只有这三种。提醒（限流、迟到、来源为空等）不改变 `EAQS OK`，跟在后面并写进当日结论，例如 `EAQS OK 晚档完成（提醒 1 条：E140）`。

故障码只有一份：[`ops/errors.toml`](ops/errors.toml)，每个码写明是什么、程序自动做的、怎么查、怎么解决、什么时候找人；「连续几次才找人」的规则在 `ops/faults.py`。每个码至少有一个故障注入测试（测试名以 `test_E<码>` 开头，由 `tests/ops/test_errors_table.py` 核对）。`tests/ops/test_replay.py` 用模拟时钟回放两周（周末、元旦、连漏三档后开机补跑、限流、网络失败、数据迟到、返回列不符、额度用完），逐档核对最后一行。

## 交接：给接手的 agent 和人

按 9B 级别的小模型设计：判断都在程序里，接手的 agent 只要会「执行一条命令，看最后一行」。

- 技能 [`skills/eaqs-db-ops/SKILL.md`](skills/eaqs-db-ops/SKILL.md)：一屏以内，禁止清单在最前面，5 条规则，三个场景（每天、接手新机器、出故障）。整个技能文件夹可以拷进 agent 读技能的地方。
- [交接说明](docs/HANDOVER.md)：交接提示词、新机器从零到跑通的步骤、分工。
- [故障手册](docs/RUNBOOK.md)：31 个故障码逐个写怎么查、怎么解决、什么时候找人。它和技能里的故障码参考都由 `eaqs docs build` 从 `ops/errors.toml` 生成，`eaqs docs check` 核对。
- `tools/zero_agent.py` 是只会那 5 条规则的「零智能代理」：GitHub 上的自动验证用它原样执行交接说明里的步骤，`tests/ops/test_zero_agent.py` 让它在全部故障码的注入下跑技能里的场景。

## 来源：tushare 为准，可替换，不可混用

| 角色 | 什么时候用 | 存在哪 | 编号写法 |
|---|---|---|---|
| 主源 tushare | 190 张表全部是 | `raw/tushare/<接口>/` | 接口名，如 `daily` |
| 替代源 | tushare 取不到（没有这个数据，或账号没权限）才用，是该数据集唯一的在用来源 | `raw/<来源>/<名称>/` | `来源.名称`，如 `eastmoney.cn_bond_10y` |
| 用户上传 | 用户给的文件，文件到哪天就到哪天 | `raw/user/<名称>/` | `user.名称`，如 `user.demo_index` |
| 备用源 | tushare 有这个数据，平时不用；只在 tushare 出故障、有人批准时临时顶上 | `standby/<来源>/<名称>/` | `来源.接口名`，如 `tencent.daily` |

- 非 tushare 的数据集都要登记。公开的登记在 `sources/registry.toml`（进仓库）；内部、受限的（如用户给的文件）登记在数据根里的本机登记表 `registry.local.toml`，写法相同，跟着数据走、不进仓库，那份里写成公开的会被拒。程序按数据根把两份合并后核对。tushare 能取的数据（2026-12-15 实测「能取」或「能调通，0 行」的 249 个接口，见 `sources/tushare/permissions.csv`）不许登记别的在用来源；替代源要写齐「tushare 为什么不行、实测证据、谁定的、下次复核日期」。登记不合规时，`doctor`、`update`、`backfill`、`ingest`、`failover` 一律停下（E206）。
- 校验里有「来源纯度」一条：tushare 目录下出现来源标记不是 tushare 的行就判失败（E205）。
- tushare 取不到时程序只会重试、晚些再取、第二天补，不会自己拿别的来源填。

| 命令 | 用途 |
|---|---|
| `eaqs sources` | 核对登记表（两份合并），列出非 tushare 数据集和各自登记在哪一份 |
| `eaqs ingest <数据集> --from <导入目录>` | 文件型来源入库：原文件留档到 `files/` 并记 SHA-256；`--all` 全部入库；不带 `--from` 就从留档重新入库 |
| `eaqs failover open <数据集> --to <备用源> --from <日期> --reason … --approved-by <姓名>` | 换源：接缝日之前读 tushare，接缝日起读备用源；每行带 `_src`，取数结果和表说明带提示 |
| `eaqs failover close <数据集>` | 恢复：先确认 tushare 已补回这段日子（没补回会给出补取命令），再出「备用源对 tushare」逐值对账表 |
| `eaqs failover status` | 列出正在换源的数据集 |

## 公开的一周库 data/ 和自动验证

`data/` 不是手工拷的，由 `eaqs publish` 从本机工作库导出：

- 只带可见范围为「公开」的数据集：tushare 的表，和 `sources/registry.toml` 里登记为 public 的数据集。本机登记表里的数据集（如用户给的文件）连名字都不进 `data/`；运行记录只带校验、数据目录和看板要用的部分，调用明细、额度库、改前备份、本机缓存都不带。
- 在暂存目录里重新生成清单、数据目录、校验结果、状态和看板，再与工作库逐表核对，对不上就不发布（E602）。
- 上限写死：总大小 1 GB、单个文件 50 MB；交易日历和 A 股日线的日期跨度不超过 `publish.max_span_days`（默认 31 天，最多 92 天）。超过就拒绝（E601），所以正式库进不了这个仓库。
- 隐私扫描：本机路径、用户目录名、令牌、邮箱、IP 地址和不公开数据集的名字，命中一处就不发布（E600）。
- 全部通过才替换 `data/`，旧的移到 `runtime/publish/` 下，不删。

| 命令 | 用途 |
|---|---|
| `eaqs publish [--dry-run]` | 从本机工作库导出公开的一周库到 `data/`；`--dry-run` 只做到扫描为止，`data/` 不动 |
| `eaqs recheck [--keep]` | 在复制品上从头重新生成清单、数据目录和校验结果，与库里存的逐字比 |
| `eaqs scan` | 提交、推送前扫一遍要进仓库的全部文件（规则同上） |

每次推送，GitHub 会在全新的 Ubuntu 和 Windows 机器上依次跑 `setup`、`doctor`、`test`、`recheck`（见 `.github/workflows/verify.yml`，不用任何密钥）。四步全绿说明：换一台机器、换一个系统，程序能从零装好、测试全过，`data/` 的校验结果与发布那台机器逐字相同。

## 看板

看板是纯静态网页（`site/`），浏览器直接读数据根里的站点数据（`_site/`）和 Parquet 文件，用到哪一段读哪一段（HTTP 分段读），不依赖后台程序。同一套网页加同一份数据，放 GitHub、本机、工作站都一样。

打开就是**找数据**：一个搜索框，下面是 150 个常用的数，按 16 类排好，名字后面直接是最新的数。默认深色，右上角可切浅色；窄屏的导航在底部。

- **找数据**
  - 搜索照平常说话的写法：「茅台市盈率」「gzmt pe」「宁德时代最近几天的成交额」「北上资金」。最像的那个直接把数放大给出来；认不出股票时照实说，不拿别的股票的数顶上。
  - 「只看名字」一屏看全 150 个名字。点了星的数放在最前面，可以一次复制走。
  - **全部股票**：任何一个按股票看的数，点进去就是这一天全市场每一只（市盈率 5,577 只有行情、3,856 只有数）：排序、按行业看、点一根柱子只看那一段、再加几列放在一起、换到别的日子；下载 CSV 一天一份或几天一起，复制的代码取回来和页面一样。「我的名单」贴一串名字或代码，只看这几只。指数、行业、期货、基金、外汇也有「全部」。
  - 搜一只股票的名字，或者在名单里点一行，才是那一只的：现在多少、比前一次和这一段开头怎样、每天的数、更早的历史；右边「拿去用」：选日期，复制 Python 代码或给 AI 的提示词，在页面上试运行，下载 CSV；下面写它怎么来的、能不能用、多久更新。
- **全部数据表**：191 张表按同样的 16 类排（也可以切成 tushare 的目录），可以按有没有数据、能不能用筛选。点开一张：一行是什么、最新一期（可以排序、找一家、下载，点一行把每一列说的是什么念出来）、取数台、走势、每一列的名字和单位、来源。
  - 取数台：打开就是最近一天全部代码的数，可以改起止日期、代码、字段；页面上分页看（最多 20,000 行），导出的 CSV 一行不少，也能下载 Parquet 原文件；
  - 三种调用写法（Python、SQL、提示词）跟着页面上的条件生成，一键复制。页面给的 Python、SQL 实跑的结果与页面逐值相同（`tests/site/test_snippets.py`）；
  - 图表：折线；有开高低收时可切 K 线；拖动图下面的滑条缩放。
- **数据质量**：一张表一行：能不能用、数据到哪天、该到哪天、最近一次什么时候去来源取的、最近一次检查的结果。能搜表名和数的名字、按分类筛、按列排、下载。点开一行看查了哪几项、有问题的后果和办法、最近几次去取。每一次更新的图和还没有数据的原因收在最下面。
- **数据来源**：不是 tushare 的表各是哪家、为什么；tushare 出故障时谁能顶上；换源记录。
- **接到 AI**（MCP 配置指南）：三步（把提示词交给 AI、或按客户端自己配置、验证）；出一道有标准答案的题，把 AI 的回答贴进来和库里的数对一对；常用提问；安全说明；连不上怎么办。
- 键盘：`/` 搜索，上下键在结果里走，回车打开，`Esc` 退回上一页。

页面上的名字和单位取自全库模子 v3（`config/site/names.csv`），还没有经负责人确认；登记表和数据库没有跟着改。

改看板之前先读[看板设计](docs/看板设计.md)：给谁用、每样东西是什么意思、不能破的规矩、改完怎么查、怎么发布和退回旧版。

做法要点：

- 站点数据由 `eaqs site build` 生成：总览、常用指标的最新值和走势（清单在 `config/site/indicators.csv`）、每只股票一小份、全部股票最近一天的数（一张表一份）、每张表最近几次去取和检查的结果、每张表的详情（来源、历史区间、频率、最近一次更新和检查、字段、文件）和最新 10 行样例。只写相对路径；同样的输入逐字节相同。
- 读数模块 `site/js/eaqs-data.js`：按文件起止日挑文件、按日期区间和代码取行；结果最多 20,000 行，预计要读的文件超过 200 MB 不在浏览器里读。服务器不支持分段读（回 200）或分段请求出错时，自动改为整文件读，结果不变。
- 同一个读数模块在 Node 下把 `data/` 的全部 Parquet 经看板服务读一遍，与 Python 逐列逐值对账（类型、空值、64 位整数、日期文字、小数的每一位），GitHub 上每次推送都跑（`tests/site/`）。
- 第三方代码（读 Parquet 的 hyparquet、zstd 解压 fzstd、图表 ECharts、两种字体）放在 `site/vendor/`，带许可证。网页不连任何外部地址：内容安全策略只许连本站，`tests/site/test_static.py` 逐个文件查。
- 每张表按数据形态（面板、单条序列、宽表曲线、报告期、月度季度、事件、快照）决定显示哪些控件，不看来源。规则见 `eaqs_db/site.py`。

## MCP 和访问权限

接入 AI 客户端：在包根执行 `eaqs mcp config`，照打印的写法在客户端里登记（命令是这台电脑上的 Python 加 `eaqs.py mcp`，不经启动器），再执行 `eaqs mcp --selftest`，最后一行应是 `EAQS OK`。看板的「接到 AI」页给同样的写法和一段一键复制的提示词，把提示词交给 AI，它会自己照着登记并验证。服务只读；单次最多返回 20,000 行，更多用 `export`。

访问权限分四层，默认最严（本机模式）：

| 层 | 做法 |
|---|---|
| 谁能连上 | `eaqs serve` 默认只监听 127.0.0.1。要给私域网用时，在 `config/local.toml` 的 `[access]` 写 `listen`（一张私域网网卡的地址）和 `hosts`（访问用的主机名）。不许监听所有网卡；没开鉴权时不许监听本机以外的地址；不安全的组合 `serve` 不启动，`doctor`、`eaqs access check` 也报 E401 |
| 是谁 | `mode`：`none` 只许本机、不认人；`token` 每人一个令牌，名单 `secrets/access.toml` 只存令牌的 SHA-256（程序带 `Authorization: Bearer <令牌>`，浏览器在登录框的密码处填令牌）；`proxy` 由前置的统一登录网关在请求头里写身份，只信 `proxy_from` 里的地址 |
| 能看什么 | 每个数据集有可见范围：`public`、`internal`、`restricted`（没登记的按 `internal`）。名单里写每人能看哪几种。网页读文件、MCP、取数函数都按它过滤，看不到的数据集连名字都不给；`eaqs publish` 只带 `public` |
| 留痕 | 取数和 MCP 记谁、何时、哪个工具、哪个入口、多少行；网页读文件记谁、读了哪个数据集、多少字节；认证失败只记次数。不记查询的具体值、令牌和请求头 |

```toml
[access]
mode = "token"
listen = "<私域网网卡的地址>"       # 这台机器在私域网里的地址
hosts = ["<访问用的主机名>:8765"]   # 别人访问时用的主机名（或上面的地址）和端口
```

`eaqs access add 张三 --scopes public,internal` 建人并只显示一次令牌；`eaqs access list` 列名单（不显示令牌）；`eaqs access remove 张三` 删人。

网页是直接读数据文件的，所以权限的粒度到「数据集」，到不了某几行；单次行数上限只对 MCP 和取数函数有效。

## 目录

```
eaqs  eaqs.cmd  eaqs.py   启动器和唯一入口
eaqs_db/                  采集、入库、校验、数据目录（路径都由 eaqs_db/paths.py 算）
eaqs_api/                 只读取数和 MCP
sources/                  来源登记表 registry.toml、tushare 权限表、文件型来源
ops/                      准备环境、自检、测试、发布、重新校验、隐私扫描；定时作业、健康检查、诊断、定时器、
                          文件核对；故障码表 errors.toml
site/                     看板网页、读数模块 js/eaqs-data.js、第三方代码 vendor/（带许可证）
tests/                    全部测试（engine 采集、api 取数、ops 运维、site 看板）
启动看板.cmd              Windows 上双击打开本机看板（eaqs serve --open）
skills/eaqs-db-ops/       交接技能（给接手日常运行的 agent）
tools/                    采集合同生成器；零智能代理 zero_agent.py
docs/                     说明：交接、故障手册、环境清单、数据库格式说明、采集、取数
config/eaqs.toml          配置：只有相对路径和开关
requirements.lock         依赖的确切版本
.github/workflows/        GitHub 上的自动验证
data/                     自带的一周库（公开，由 eaqs publish 生成）

以下只在本机，不进仓库：
db/                       本机工作库
config/local.toml         本机设置（用哪个库、令牌文件在哪）
secrets/                  tushare 令牌；访问名单 access.toml（只存令牌的哈希）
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

- [交接说明](docs/HANDOVER.md)：交接提示词、新机器从零到跑通、分工
- [故障手册](docs/RUNBOOK.md)：31 个故障码（由 `ops/errors.toml` 生成）
- [环境清单](docs/ENVIRONMENT.md)：机器、磁盘、网络、令牌、本机设置
- [数据库格式说明](docs/数据库格式说明.md)：目录结构、文件命名、分区、技术列、清单和数据目录的列
- [看板设计](docs/看板设计.md)：给谁用、颜色的意思、改版的规矩、文件分工
- [采集程序说明](docs/engine.md)：下载、更新、校验、数据目录、来源和换源
- [取数说明](docs/api.md)：七个取数函数、只读 SQL、MCP 服务、非 tushare 数据集怎么取
