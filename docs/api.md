# eaqs_api · 行情取数入口和 MCP 服务

包含 eaqs_api 包（MCP 入口是 `eaqs mcp`）和 `tests/api/` 下的测试。依赖的确切版本见 `requirements.lock`（Python 3.13、pandas、PyArrow、DuckDB 2.0.1、官方 MCP 2.3.0 等），用 `eaqs setup` 准备。大表验证另用 NumPy 和 psutil。数据根只读，服务不取外部行情。无需数据库账号、数据来源令牌或网络服务。

## 快速运行

在包根执行。三个目录都有默认值，不用设环境变量：数据根按 `config/eaqs.toml` 的 `paths.db`，审计日志写 `runtime/logs`，导出写 `runtime/exports`。要临时改，就设绝对路径的环境变量 `EAQS_DB_DIR`、`EAQS_DB_API_LOG_DIR`、`EAQS_DB_EXPORT_DIR`。日志和导出由本服务独占，禁止指向数据根及其子目录，也不要使用重定向、共享盘或可被其他进程替换的目录。

用 `eaqs setup` 认定的 Python（Windows 上记在 `runtime/python.txt`）在包根进入交互环境，运行下列示例。隔离模式（`-I`）忽略 PYTHONPATH，因此显式添加包根。导出示例会在导出目录新建文件。

~~~python
import sys
sys.path.insert(0, ".")  # 包根
import eaqs_api as db

db.list_tables(keyword="日线", with_data=True)
db.describe_table("daily")
db.get_data("daily", codes="000001.SZ", start="20261211", end="20261211",
            fields=["ts_code", "trade_date", "close"])
db.get_prices(["000001.SZ"], start="20261207", end="20261211",
              adjust="qfq", asset="stock", asof="20261211")
db.data_status()
db.export("daily", codes="000001.SZ", start="20261211", end="20261211", fmt="parquet")
result = db.query("""WITH d AS (SELECT ts_code, trade_date, close FROM tushare.daily
                                WHERE trade_date='20261211')
                     SELECT d.ts_code, d.trade_date, d.close, f.adj_factor
                     FROM d LEFT JOIN tushare.adj_factor f USING(ts_code, trade_date)
                     WHERE d.ts_code='000001.SZ' ORDER BY d.ts_code""", limit=10)
print(result["total_rows"], result["truncated"])
~~~

## 接口契约

默认 Python 与 MCP 使用相同的七个名称，下列可选参数默认空值，另有说明的按列示默认值。MCP 使用 JSON 对象，参数名与 Python 相同。SDK 客户端从返回值的 structured_content 取字典，失败时检查 is_error。直调抛出 QueryError，避免把 DuckDB 原始错误、用户输入或本地绝对路径交给调用者。

| 工具 | 输入与返回 |
|---|---|
| list_tables | group 精确分类，keyword 在接口名和中文名中做字面子串匹配，with_data 为布尔值或空。按 api 排序，返回所有匹配登记表的频率、覆盖、可用性、行数、来源角色 role（主源、替代源、用户上传）、来源 source 和校验级别。没有行情行数上限。 |
| describe_table | table 填数据集编号：tushare 的表写接口名（daily），其他来源写「来源.名称」（eastmoney.cn_bond_10y）。返回一张表的字段定义、单位、主键、日期列、来源（角色、出处、为什么不用 tushare、原文件列名）和校验问题，换源期间带 notice。不筛掉无文件的登记表。 |
| get_data | table 必填，codes 和 fields 可为单字符串或列表。代码列 code_field 默认 ts_code，可按登记列改为 exchange 等。start、end 为 YYYYMMDD 闭区间，快照不支持观测日期。按完整主键排序返回业务列，技术列须显式指定。 |
| get_prices | codes 必传，可为空值表示全部。start、end、fields、limit 同上。asset 默认 stock，也支持 fund。adjust 默认 none，hfq 为当日原价乘当日因子，qfq 再除锚点因子。按代码取最新有效正因子日作前复权锚定日，传 asof 时取不晚于它的最近有效日。计算在请求时完成，缺因子相关复权价为空，附因子、锚点和缺失计数。只调整 open、high、low、close、pre_close。 |
| data_status | 无参数，返回更新时间、状态生成时间、按表统计的校验汇总及全部问题，以及来源纯度 purity（`tushare_foreign_rows` 为 tushare 数据集混入其他来源的行数）和换源提示 failover。last_check_utc 取最近一次校验的运行记录 `_log/check-run.json`（记录里的摘要须与当前 checks.json 一致，否则为空），last_check_source 明示来源。文件复制或恢复不改变它。 |
| export | 接受与 get_data 相同的原表筛选和列选项，不接收 limit。fmt 默认 parquet，也可 csv。筛选结果不超过导出上限时按主键排序并写独立随机文件，附 .receipt。只返回 filename、rows、bytes，不返回目录。它导出原表，不执行任意 SQL。大结果会占用内存，可分年份导出。 |
| query | sql 必传，limit 可选。只查有清单文件的登记表，每个来源一个 schema：tushare 的写 tushare.接口名，其他来源写 来源.名称（eastmoney.cn_bond_10y、user.demo_index）。返回 tables、分表 updated_utc、columns、rows、total_rows、truncated、limit，换源期间附 notice。SQL 顺序由调用者的 ORDER BY 确定，需稳定顺序时补齐主键。 |

get_data、get_prices、query 的 limit 均为整数 1 至 20000，默认 2000。恰好等于上限返回全部。超过时 rows 为空，truncated 为真，total_rows 是实际结果总数，附缩小范围或导出原表的提示。空集的总数为 0，truncated 为假。SQL 中自带的 LIMIT 先决定结果集，再应用这个保护。SQL 中同名输出列需要 AS 指定不同名字。普通整数和浮点数保持数值，非有限值和空值为 null，日期按 ISO 文本、DECIMAL 按精确字符串返回。无需分页游标，没有跨调用缓存。库和配置应在一次查询期间保持不变，不提供跨进程事务快照。

保留 DB-7a 中可选的 Python as_dataframe 参数，以及仅能由 Python 显式调用的 cleanup_exports。两者均未作为 MCP 能力开放。审计日志目录默认 `runtime/logs`；直接调用 Python 时可把 `EAQS_DB_API_LOG_DIR` 设成空字符串关闭日志。MCP 启动必须有可写的日志目录，默认七工具模式还须有导出目录（默认 `runtime/exports`）。每次调用写一行 eaqs_api.jsonl，记录工具、耗时、计数、拒绝标志、参数名称与经目录验证的表名。元数据查询或验证前拒绝的请求可能没有表名。SQL 文本只记长度与 SHA-256。没有保存筛选值、查询原文、结果数据或访问令牌。

## 非 tushare 数据集和换源期间的读数

- 数据集编号决定位置：`daily` 读 `raw/tushare/daily/`，`eastmoney.cn_bond_10y` 读 `raw/eastmoney/cn_bond_10y/`。数据目录的 `primary` 列必须与编号一致，不一致就拒绝整表；S2 以前的目录没有这一列，按编号算。
- 平时只读在用来源：tushare 表只读 tushare 目录，备用源 `standby/` 不对外。数据目录里没有的数据集（包括备用源）一律拒绝。
- 换源期间（数据目录的 `failover_to`、`seam` 有值，由 `eaqs failover open` 经人批准后写入）：同时读 tushare 和备用源的分区，只取「接缝日之前、来源标记是 `tushare/<接口>` 的行」和「接缝日起、来源标记是备用源的行」。默认字段末尾加 `_src`。get_data、get_prices、export、query、describe_table 的结果都带 `notice`：「tushare 自 X 起不可用，X 起为备用源 Y（临时）」。恢复后回到纯 tushare，不再带 `_src` 和 `notice`。

## SQL 隔离与资源

每个请求新建独立 DuckDB 内存库，先收紧配置再解析输入。依据 [DuckDB 2.0 安全配置](https://duckdb.org/docs/2.0/operations_manual/securing_duckdb/overview) 和 [配置项](https://duckdb.org/docs/2.0/configuration/overview)，先将 allowed_paths 与 allowed_directories 均设为空列表，禁用 LocalFileSystem，再关闭 enable_external_access，最后打开 lock_configuration。启动查询前复读关键开关，allowed_configs 也必须为空。关闭持久化密钥、Python 替换扫描、扩展自动安装和自动加载，不允许社区或未签名扩展。temp_directory 为空，max_temp_directory_size 为 0，不落盘溢写。

1. 用 DuckDB extract_statements 取得一条 SELECT 类型的语句，结合分词结果检查起始形式。用参数绑定传给 [json_serialize_sql](https://duckdb.org/docs/2.0/data/json/sql_to_and_from_json) 检查语法树，遍历 CTE、子查询、表达式、集合运算及关联两侧。只接受「schema.表名」两段式的登记表（schema 是来源编号，tushare 的表在 tushare 下）和当前作用域中的 CTE。拒绝路径、表函数、元数据表、任意动态 SQL 和未列入许可集合的函数或类型。术语写在字面值或注释中不会触发拒绝。具体表达式范围见 eaqs_api/_sql.py 中的 _FUNCTIONS、_CLASSES 和 _TYPES。
2. 文件名单只由 Python 依据 catalog/tables.parquet、catalog/fields.parquet 和 _manifest/manifest.parquet 生成。元数据、状态、清单和四条数据读取路径都通过 _core.source，要求根内普通文件、单链接、沿途没有重解析点。逐一读取所查表的所有分区 Parquet 页脚，比较实存行数与清单。一个分区异常会拒绝整表，即使它不在本次日期范围内。常规取数仍只扫描目标年份的数据页。页脚校验不能识别行数不变的内容篡改。无文件表可通过 list_tables 查看，query 拒绝。
3. 用清单精确文件列表建立可重复扫描的 Arrow Dataset。Scanner 只投影业务列，排除 _src、_fetched_utc、_p_ 前缀列（换源期间带出 _src，并按接缝日和来源标记过滤，见下文）。每批最多 32,768 行，批和文件的预读均为 1，关闭 Scanner 的多线程读取。用本次连接内的随机私有名称注册 Scanner，在 tushare 模式下提供显式列名的视图。外部 SQL 无权引用私有名称，不能指定另一份文件。DuckDB 的原生文件入口始终关闭，Python 侧仍负有验证路径的责任。参见 [DuckDB SQL on Arrow](https://duckdb.org/docs/2.0/guides/python/sql_on_arrow) 和 [Arrow 21 Dataset.scanner](https://arrow.apache.org/docs/21.0/python/generated/pyarrow.dataset.Dataset.html#pyarrow.dataset.Dataset.scanner)。采用 Scanner 的代价是不能依赖 SQL 谓词下推，窄查询也可能扫描整表。
4. 用连接执行已解析的语句对象。最多取 limit + 1 行，每批不超过 128 行。超行数或提前触发 MCP 行内容字节预算时，abort 取消未取完的结果，用同一连接和相同的已解析语句对象注册关系，执行固定的 count(*) 取得准确总数。保留原查询内的 DISTINCT、LIMIT、OFFSET 及分组语义，不拼接调用者文本，也不在 Python 拉取尾部行。计数可能需要再扫描一次，仍受原截止时间约束。参见 [DuckDB 2.0 Python API](https://duckdb.org/docs/2.0/clients/python/reference/)。
5. 这是受限的分析查询入口，未开放全部 DuckDB 语法。常见聚合、算术、投影、过滤、JOIN、普通 CTE、窗口、排序和 UNION 可用。拒绝递归 CTE、表函数和未许可的自定义函数。目录必须由受信任的采集端维护。没有对恶意本机进程在读取时并发置换文件的操作系统级隔离。升级 DuckDB 须重跑解析、安全与对账测试。

| 参数 | 默认值 | 允许范围 |
|---|---|---|
| query 的 limit | 2000 行 | 1–20000 行 |
| EAQS_DB_SQL_TIMEOUT_SECONDS | 60 秒 | 0.001–3600 秒 |
| EAQS_DB_SQL_MEMORY_MB | 512 MB | 16–4096 的整数，十进制 MB |
| EAQS_DB_SQL_THREADS | 2 | 1–16 的整数 |

按 [DuckDB Python API](https://duckdb.org/docs/2.0/clients/python/reference/) 用独立计时线程调用连接的 interrupt，并在读表和取回结果之间检查截止时间。每次结束停止并回收计时线程。超时、引擎内存异常与配置错误不返回部分结果。内存和线程参数限制单个 DuckDB 实例，Python、Arrow、服务进程总占用及并发请求另计。超时是引擎中断及阶段检查，阻塞的底层文件读取或进程启动不提供硬实时保证。大排序、高基数去重和大关联仍可能触发内存保护。DuckDB 的 [memory_limit](https://duckdb.org/docs/2.0/operations_manual/limits) 约束缓冲区管理器，不能据此推断整个进程的工作集上限。

## 启动检查和服务预算

MCP 启动时在受控的外部日志目录内建临时子目录和纯测试文件，使用相同锁定配置直接调用 read_text。只有收到 DuckDB 的 PermissionException 才通过，读到内容或其他异常均停止启动。临时样本退出后自动清理。版本不匹配时向标准错误发 DUCKDB_VERSION_UNVERIFIED 告警。基线为 [DuckDB 2.0.1](https://github.com/duckdb/duckdb/releases/tag/v2.0.1)，使用其 2.0 系列文档。升级后要重跑下文的 72 项测试及独立大表验证，包括 80 条拒绝用例、111 条主对话回归、真实哨兵、配置锁、跨年及技术列检查、超时和内存、大小表对账、服务预算、stdio 与回环 HTTP。

环境变量在启动进程前指定，每个服务实例共用一个并发额度。所有工具经过同一个 AnyIO CapacityLimiter，再执行校验、业务和响应准备。等待中取消或持有额度的调用结束时释放对应资源。排队超时在执行前拒绝，不消耗 SQL 运行时间。

| 环境变量 | 默认值 | 规则 |
|---|---|---|
| EAQS_DB_QUERY_ONLY | 0 | 设为 1 时服务只登记六个工具，无需导出目录，直接请求 export 也会拒绝。只查模式仍写受控审计和自检临时文件。Python 直调权限由启动者另行管理。 |
| EAQS_DB_MAX_CONCURRENCY | 2 | 1–32 个同时执行的工具调用。 |
| EAQS_DB_MAX_QUEUE | 8 | 0–1024 个等待调用。0 表示忙时立即拒绝。 |
| EAQS_DB_QUEUE_TIMEOUT_SECONDS | 5 | 0.001–600 秒，超时或队满返回不同的可重试工具错误。 |
| EAQS_DB_MAX_RESPONSE_BYTES | 16777216 | 512–134217728 字节。以 CallToolResult 的紧凑 UTF-8 JSON 为准，含文本与结构化结果，不计 JSON-RPC 外层和 HTTP 头。 |
| EAQS_DB_EXPORT_MAX_ROWS | 5000000 | 1–100000000 行。普通 Python 和 MCP 导出都先计数，超限拒绝，文件和回执均不创建。 |

16 MiB 以每行约 400 字节、最多 20,000 行、SDK 中两份表示估算，宽字段按实际字节限制。超限返回 truncated=true、rows=[]、total_rows 与提示。字段说明和状态属于单个对象，超字节上限时按 1 个对象计。服务的查询在解码时也检查行内容大小。普通 Python 直调不受 MCP 传输上限约束。500 万行默认导出预算约为每年 250 日、每日 10,000 个代码的两倍。按实际表宽和机器内存调低。限额内导出仍需在内存中排序，超大导出宜按月份分段。

HTTP 接入拒绝写入独立的 eaqs_rejections.jsonl，每行仅有 UTC 时间、固定原因和增量 1。按 reason 汇总 count 可得到 auth_failed 和 request_too_large 各自的次数。工具日志和接入日志写失败都会向标准错误输出 AUDIT_WRITE_FAILED。业务被拒绝时保留原错误，已执行但日志失败时先核对结果再决定是否重试。接入日志不记录请求体、令牌、请求头或客户端地址。

只查模式示例（Windows PowerShell，在包根）：

~~~powershell
$env:EAQS_DB_QUERY_ONLY = '1'
.\eaqs.cmd mcp
~~~

## MCP 本机直连

默认只使用 stdio。AI 助手按需启动并管理子进程，不需要预先启动端口。服务一侧依据 [官方 Python SDK 2.3.0 发布说明页](https://pypi.org/project/mcp/2.3.0/)、[服务运行方式](https://py.sdk.modelcontextprotocol.io/run/) 和 [客户端传输](https://py.sdk.modelcontextprotocol.io/client/transports/)，并已核对本机安装包的 API。使用 MCPServer.tool、Client、StdioServerParameters 和 Streamable HTTP。数据根、日志和导出目录按配置，不用另设环境变量。

登记用的命令是这台电脑上的 Python 解释器加 `-I -B -X utf8 <包根>/eaqs.py mcp`，不用启动器：Windows 的 `eaqs.cmd` 是批处理，各客户端的官方文档都没写怎样直接启动批处理。写法不用手抄，执行 `eaqs mcp config`，它按这台电脑打印 Claude Code、Hermes 和 JSON 三种写法（与看板「MCP 配置指南」逐字相同，`tests/site/test_guide.py` 核对）；`eaqs mcp --selftest` 照同一个命令用官方客户端起服务，7 个工具各调一次，最后一行应是 EAQS OK。

| 客户端 | 写法（`<Python>`、`<包根>` 由 `eaqs mcp config` 填成实际位置） | 出处（2026-12-20 核对） |
|---|---|---|
| Claude Code | `claude mcp add --transport stdio eaqs-db -- <Python> -I -B -X utf8 <包根>/eaqs.py mcp` | [Claude Code MCP 文档](https://code.claude.com/docs/en/mcp)：`claude mcp add [options] <name> -- <command> [args...]` |
| Hermes | `~/.hermes/config.yaml` 的 `mcp_servers:` 下写 `eaqs-db:`，`command: "<Python>"`、`args: ["-I", "-B", "-X", "utf8", "<包根>/eaqs.py", "mcp"]`；改完在 Hermes 里 `/reload mcp` | [Hermes MCP 文档](https://hermesagent.com/docs/user-guide/features/mcp) |
| 用 mcpServers 结构的其他客户端 | `{"mcpServers": {"eaqs-db": {"type": "stdio", "command": "<Python>", "args": [...]}}}` | Claude Code 项目级 `.mcp.json` 的格式；别的客户端以各自文档为准 |

只登记一次，不要 stdio 和网址版同时登记。路径里有 `" $ \` % !` 这类字符时命令行不好写，`eaqs mcp config` 只给 JSON 写法。Hermes 起 stdio 服务时只传配置里写的环境变量和一组基本变量（见它的文档），本服务不需要额外的环境变量。

## 显式回环 HTTP

启动者通过进程环境注入随机高熵的 EAQS_MCP_TOKEN，禁止把实际值写入命令行、配置示例或日志。令牌未配置、少于 32 个字符、含空格或含非可打印 ASCII 字符都会拒绝启动。只有显式提供回环地址才可监听。测试仅使用 127.0.0.1，代码也接受 ::1，未实测 IPv6。

~~~
eaqs mcp --transport http --host 127.0.0.1 --port 8765
~~~

端点为 http://127.0.0.1:8765/mcp。使用 Streamable HTTP，无状态 JSON 响应。每个 HTTP 请求必须带唯一的 Authorization 头，格式为 Bearer 加一个空格和环境中注入的值。缺失、错误或重复均返回 401。服务通过固定时间比较认证值，关闭访问日志和代理头解析。仅用于本机，不提供公网部署、TLS、用户分级或令牌分发。测试由父进程负责回收子进程并复查端口。

## 独立复验

取数测试只读一周试跑库：默认用自带的 `data/`，没有就用配置的数据根，也可用 `--data` 另指。样例依赖 20261207 至 20261211 等历史数据和 50205 行 daily，不能用任意行情库代替。在包根运行下列命令。

~~~
eaqs test api
~~~

`tests/api/run.py` 在临时目录中隔离导出和日志，运行 9 个模块中的 72 项测试（原有 7 个模块 53 项；S6 加 test_access.py 的访问权限 16 项、test_serve_mcp.py 照指南实连 MCP 3 项），结束后清理。测试会在 `tests/api` 目录中创建临时样本，不写数据根。保留同目录的 reference_s3.json。测试语句及期望写在 test_sql.py、test_security.py、test_reconcile.py 和 test_mcp.py，test_harden.py 验证共享文件边界、自检和超限计数，test_service.py 验证服务预算。test_access.py 验证不安全的启动组合被拒、令牌和前置登录的身份、名单只存哈希、按可见范围过滤和留痕；test_serve_mcp.py 照看板和 eaqs mcp config 给的写法，用官方客户端实连本机服务和令牌模式（7 个工具的结果与直接调取数函数逐项相同），再跑一遍 stdio 自检。test_api.py 现要求对非目标年份也核对页脚，并确认不扫描无关年份的数据页。test_security.py 的低内存用例先验证流式计数成功，再对原表执行双列去重，验证实际触发内存保护及后续恢复。

SQL 直读用 PyArrow 直接读取物理文件，用 Python 按键关联、分组和计算，未复用查询函数、清单过滤程序或 DuckDB。聚合中的平均值两端均取六位小数。MCP 对账第一组通过官方客户端真正启动 stdio 子进程，独立再调一次 Python。export 的随机文件名会不同，核对返回字段、回执、行数、字节数和完整文件。第二组通过进程内官方客户端观察同一次函数返回值的 SHA-256，再与 SDK 结构化结果校验，包含文件名，不替换函数或随机源。

试跑库刷新后，`stk_limit` 的校验级别会变化。表说明测试先与当前库的 `_log/checks.json` 逐项核对，再在临时目录复制两份目录文件，用含 OK、WARN、FAIL 的合成记录单独验证失败及过滤逻辑。这个样本只用于该用例，不改试跑库。

### 大表与独立样本

此项独立于 72 项测试。请在空间充足的临时归档副本中运行。synthetic-30m 是人工合成的 12 个年份、每年 250 个工作日、每天 10000 个虚拟代码的事实表，另有 10000 行合成分类维表。代码、日期和价格均为测试构造。large_check.py generate 只用于首次生成，已有目录时拒绝覆盖。运行 large_check.py（不加参数） 会复用这些分区，每 10 万行一批用 pandas 独立筛选、聚合及关联。每组 SQL 各开一个独立进程，耗时覆盖完整 query 调用，峰值取 psutil 的 Windows peak_wset，包含解释器、导入、Arrow 和 DuckDB。pandas 复算在父进程完成，未计入子进程峰值。结果详见本次新建的 large-随机标识/大表对账.csv。

reference_s3.json 从指定 verify_db7b.py 的 s3 函数 X 列表静态提取，原脚本没有执行。保留全部 111 个输入和类型，只将外部文件位置换成临时自建哨兵，避免访问凭证文件。两条无害正例与基准结果完整比对，另外 109 条应被拒绝。
