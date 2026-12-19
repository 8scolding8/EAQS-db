"""eaqs mcp：启动只读 MCP 服务。默认 stdio；只有显式要求才开本机回环 HTTP。

数据根、日志和导出目录不设环境变量时按 config（数据根 paths.db，日志 runtime/logs，导出 runtime/exports）。
"""
import argparse
import logging
import os
import sys


def main(argv=None):
    parser = argparse.ArgumentParser(prog="eaqs mcp", allow_abbrev=False)
    parser.add_argument("--transport", choices=("stdio", "http", "streamable-http"), default="stdio")
    parser.add_argument("--host")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)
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
