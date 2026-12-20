"""EAQS-db 唯一入口：eaqs <命令> [参数]。

Linux、macOS 用 ./eaqs，Windows 用 eaqs.cmd；也可以直接用 Python 运行本文件
（第一次在 PATH 里没有合适 Python 的机器上，就用 Python 的完整路径运行 eaqs.py setup）。
包根就是本文件所在的文件夹，整个文件夹可以改名、搬到任何位置。
"""
from pathlib import Path
import sys

if sys.version_info < (3, 11):
    print(f"EAQS HUMAN: E400 需要 Python 3.13，当前是 {sys.version.split()[0]}")
    sys.exit(4)

HOME = Path(__file__).resolve().parent
if str(HOME) not in sys.path:
    sys.path.insert(0, str(HOME))

USAGE = """用法：eaqs <命令> [参数]      （Linux 用 ./eaqs，Windows 用 eaqs.cmd）

准备和自检
  setup [--check]        按 requirements.lock 准备 Python 环境
  doctor [--online]      自检包结构、依赖、配置、数据、写锁、磁盘、令牌
  test [engine|api|ops|site]
                         运行全部测试（采集、取数、运维、看板四组）

数据
  update [--morning]     每日更新（晚档；--morning 为晨档）
  backfill ...           全量或分批下载
  refetch <表> --start <日期> --end <日期>
                         重取一张 tushare 表的一段日子（校验失败时用）
  check                  校验并刷新状态（含来源纯度）
  status [--table <表>]  刷新状态；加 --table 只看一张表的数据区间和校验结果
  verify                 逐个数据文件算摘要，与清单核对（找出被删、被改、损坏的文件）
  manifest | catalog | dashboard | migrate-snapshots

无人值守（每天北京时间 08:30 晨档、20:00 晚档、23:00 补档）
  job evening|late|morning
                         定时作业：跑前检查 → 更新（漏跑的交易日逐日补齐，网络失败 10 分钟后再试）→ 校验
                         → 重建看板 → 写当日结论（数据根里的 _status/today.txt，给推送用）
  health                 一眼看现在好不好：最近一次作业、定时器按时没有、写锁、看板、磁盘
  diagnose               出问题时看是哪一种：按故障码列出证据、怎么查、怎么办、什么时候找人（ops/errors.toml）
  timers install|status|remove|print
                         Linux（systemd）定时器：按包现在的位置生成，错过的开机后补跑
  ci-local               照 GitHub 自动验证的步骤在本机走一遍（复现变红）

交接（给接手的 agent：skills/eaqs-db-ops/SKILL.md；交接提示词和新机器步骤：docs/HANDOVER.md）
  docs build|check       由故障码表生成故障手册 docs/RUNBOOK.md 和技能里的故障码参考；check 只核对

来源（tushare 为准，可替换，不可混用）
  sources                核对来源登记表（sources/registry.toml 加数据根里的 registry.local.toml），
                         列出非 tushare 数据集
  ingest <数据集>|--all  文件型来源入库（替代源、用户上传、备用源）
  failover open|close|status
                         换源：tushare 出故障时经人批准临时改用备用源，恢复后出逐值对账表

看板和取数
  site build             生成看板网页要读的站点数据（数据根里的 _site/；每次更新后自动重建）
  serve [--open]         启动本机看板服务：只监听本机地址，提供 site/ 下的网页、数据文件的分段读，
                         同一地址上的只读 MCP（/mcp）（Windows 上可以双击包里的「启动看板.cmd」）
  mcp                    启动只读 MCP 服务（默认 stdio）
  mcp config [客户端]    打印这台电脑上把 eaqs-db 接到 AI 客户端的写法（claude-code、hermes、json）
  mcp --selftest         照上面的写法用官方 MCP 客户端起服务，7 个工具各调一次
  access add|remove|list|check
                         访问名单：令牌只存哈希，按可见范围（公开、内部、受限）决定谁能看什么

公开仓库（自带的一周库 data/）
  publish [--dry-run]    从本机工作库导出公开数据集到 data/：重新生成目录和校验、核对、上限（1 GB）、隐私扫描
  recheck [--keep]       在复制品上从头重新校验，与库里存的结果逐字比（全新机器上用它证明结果相同）
  scan                   隐私扫描：要进仓库的文件里不许有本机路径、用户目录名、令牌、邮箱

各命令的参数：eaqs <命令> --help
"""
OPS = {"setup": "setup", "doctor": "doctor", "test": "testrun", "publish": "publish", "recheck": "recheck",
       "scan": "privacy", "access": "access", "job": "job", "health": "health", "diagnose": "diagnose",
       "timers": "timers", "verify": "verify", "ci-local": "cilocal", "docs": "handbook"}

ENGINE = {"backfill", "update", "refetch", "catalog", "check", "manifest", "status", "dashboard", "migrate-snapshots",
          "ingest", "failover", "sources", "site"}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(USAGE)
        return 0
    command, rest = argv[0], argv[1:]
    if command in OPS:
        from importlib import import_module
        return import_module("ops." + OPS[command]).main(rest)
    if command == "mcp":
        from eaqs_api.serve import main as run
        return run(rest)
    if command == "serve":
        from eaqs_api.web import main as run
        return run(rest)
    if command in ENGINE:
        from eaqs_db.__main__ import main as run
        return run(argv)
    print(USAGE, file=sys.stderr)
    print(f"不认识的命令：{command}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
