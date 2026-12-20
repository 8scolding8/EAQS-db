"""eaqs mcp：启动只读 MCP 服务。默认 stdio；只有显式要求才开本机回环 HTTP。

  eaqs mcp                      stdio 服务（AI 客户端按 eaqs mcp config 打印的写法启动它）
  eaqs mcp config [客户端]      打印这台电脑上的接法：claude-code、hermes、json，或 all（默认）
  eaqs mcp --selftest           照 eaqs mcp config 的写法用官方 MCP 客户端启动服务，7 个工具各调一次；
                                最后一行 EAQS OK，或 EAQS HUMAN: E510 …（连不上，照排查表查）
  eaqs mcp --transport http --host 127.0.0.1 [--port 8765]
                                单独的 HTTP 服务（要环境变量 EAQS_MCP_TOKEN）；平时用 eaqs serve 的 /mcp 就行

数据根、日志和导出目录不设环境变量时按 config（数据根 paths.db，日志 runtime/logs，导出 runtime/exports）。
"""
import argparse
import logging
import os
import sys

TOOLS = ("list_tables", "describe_table", "get_data", "get_prices", "data_status", "export", "query")
# 自检时每个工具调一次用的参数（一周库和全量库里都有数，每次只取几行；导出的文件自检完就删）
DAYS = dict(start="20261216", end="20261217")
PROBES = {
    "list_tables": dict(keyword="日线", with_data=True),
    "describe_table": dict(table="daily"),
    "get_data": dict(table="daily", codes=["000001.SZ"], fields=["ts_code", "trade_date", "close"], **DAYS),
    "get_prices": dict(codes=["000001.SZ"], **DAYS),
    "data_status": {},
    "export": dict(table="trade_cal", fmt="csv", fields=["cal_date", "is_open"], **DAYS),
    "query": dict(sql="SELECT count(*) AS n FROM tushare.trade_cal", limit=1),
}
# 自检起的服务沿用这两个环境变量（设了的话）；数据根不沿用，要照配置找到，和客户端里登记的写法一样
PASS = ("EAQS_DB_API_LOG_DIR", "EAQS_DB_EXPORT_DIR")


def config(argv):
    from ops.protocol import ok
    from ._guide import CHECKED, CLIENTS, DOCS, TOKEN, snippets, stdio_command, unsafe
    p = argparse.ArgumentParser(prog="eaqs mcp config", allow_abbrev=False,
                                description="打印这台电脑上把 eaqs-db 接到 AI 客户端的写法（照各客户端官方文档）")
    p.add_argument("client", nargs="?", choices=(*CLIENTS, "all"), default="all")
    p.add_argument("--url", help="另外打印网址版：eaqs serve 的地址加 /mcp，例如 http://127.0.0.1:8765/mcp")
    p.add_argument("--no-token", action="store_true", help="网址版不带令牌（本机模式 [access] mode = none）")
    a = p.parse_args(argv)
    command = stdio_command()
    text = snippets(command, a.url, token=None if a.no_token else TOKEN)
    names = {"claude-code": "Claude Code", "hermes": "Hermes（~/.hermes/config.yaml）",
             "json": "JSON（Claude Code 项目级 .mcp.json 的格式）"}
    for client in (CLIENTS if a.client == "all" else (a.client,)):
        for key, how, parts in ((client, "本机 stdio", command), (client + "-http", "网址", [a.url] if a.url else [])):
            if key in text:
                print(f"# {names[client]} · {how}（写法出自 {DOCS[client]}，{CHECKED} 核对）")
                print(text[key])
                print()
            elif parts and unsafe(parts):  # 只有 Claude Code 的命令行写法会因此不给
                print(f"# {names[client]} · {how}：{unsafe(parts)}（eaqs mcp config json 打印的那段，放进项目级 .mcp.json）")
                print()
    return ok(f"mcp config {a.client}：Python 换了或文件夹搬了，重新执行这条命令")


def _remove_export(reply):
    """删掉自检导出的那个文件和它的回执（只认导出函数起的随机文件名）。"""
    import re
    from ._core import QueryError, configured
    name = (reply or {}).get("filename")
    if not isinstance(name, str) or not re.fullmatch(r"eaqs_export_[0-9a-f]{32}\.csv", name):
        return
    try:
        folder = configured("EAQS_DB_EXPORT_DIR")
    except QueryError:
        return
    for path in (folder / name, folder / (name + ".receipt")):
        path.unlink(missing_ok=True)


def selftest():
    """照 eaqs mcp config 的写法（同一个命令和参数）用官方 MCP Python 客户端起服务：
    在别的目录启动，数据根不经环境变量（照配置找），7 个工具都要在、都能调。导出的文件自检完就删。"""
    from ops.protocol import human, line, ok
    from eaqs_db import paths
    import anyio
    from mcp import Client, StdioServerParameters
    from ._guide import stdio_command
    command = stdio_command()
    env = {k: os.environ[k] for k in PASS if os.environ.get(k)} or None

    async def run():
        params = StdioServerParameters(command=command[0], args=command[1:], env=env, cwd=str(paths.HOME.parent))
        async with Client(params, read_timeout_seconds=120) as client:
            names = sorted(t.name for t in (await client.list_tools()).tools)
            results = {}
            for name in TOOLS:
                if name in names:
                    reply = await client.call_tool(name, PROBES[name])
                    results[name] = (reply.is_error, reply.structured_content)
            return names, results

    try:
        names, results = anyio.run(run)
    except Exception as exc:
        return human("E510", f"MCP 自检没通过：服务没起来或连不上（{type(exc).__name__}）。"
                             "看 Python 和文件夹的位置对不对，照看板「MCP 配置指南」的排查表查")
    exported = results.get("export")
    if exported and not exported[0]:
        _remove_export(exported[1])
    missing = [t for t in TOOLS if t not in names]
    failed = [t for t, (error, _) in results.items() if error]
    line("工具", f"{len(names)} 个：{'、'.join(names)}")
    status = (results.get("data_status") or (True, None))[1] or {}
    summary = status.get("summary") or {}
    if summary:
        line("数据", f"登记 {summary.get('tables')} 张表；最近一次更新 {status.get('last_update_utc')}（UTC）")
    if missing or failed:
        what = ("缺 " + "、".join(missing) if missing else "") + ("；调用出错 " + "、".join(failed) if failed else "")
        return human("E510", f"MCP 自检没通过：{what.strip('；')}")
    return ok("mcp 自检通过：照 eaqs mcp config 的写法启动，7 个工具都能调")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["config"]:
        return config(argv[1:])
    parser = argparse.ArgumentParser(prog="eaqs mcp", allow_abbrev=False)
    parser.add_argument("--transport", choices=("stdio", "http", "streamable-http"), default="stdio")
    parser.add_argument("--host")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--selftest", action="store_true",
                        help="照 eaqs mcp config 的写法起服务，用官方 MCP 客户端把 7 个工具各调一次")
    args = parser.parse_args(argv)
    if args.selftest:
        return selftest()
    key = None
    if args.transport == "stdio":
        if args.host is not None:
            parser.error("stdio 无需 --host")
    else:
        if not args.host:
            parser.error("HTTP 必须显式指定 --host")
        if args.host not in ("127.0.0.1", "::1"):
            parser.error("只允许回环地址")
        if not 1 <= args.port <= 65535:
            parser.error("端口不合法")
        key = os.environ.pop("EAQS_MCP_TOKEN", "")
        if len(key) < 32 or not key.isascii() or not key.isprintable() or " " in key:
            parser.error("请设置 EAQS_MCP_TOKEN，至少 32 个无空格的可打印 ASCII 字符")
    # The dedicated server writes only the structured audit log. No request
    # bodies, exception tracebacks, access URLs or headers go to SDK logs.
    logging.disable(logging.CRITICAL)
    try:
        from eaqs_api._mcp import run
        run(args.host, args.port, key)
    except Exception:
        sys.exit("服务未能运行，请检查 SQL 隔离自检、服务限额、数据根及外部目录。")
    return 0
