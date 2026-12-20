"""MCP 配置写法：看板「MCP 配置指南」、eaqs mcp config、eaqs serve 的 /_eaqs/info.json 共用这一份。

写法只用各客户端官方文档里有的（2026-12-20 核对，出处见 DOCS；看板页面上的模板与这里逐字相同，有测试比对）：
- Claude Code：claude mcp add [options] <name> -- <command> [args...]；
  网址版 claude mcp add --transport http <name> <url> --header "Authorization: Bearer …"
- Hermes：~/.hermes/config.yaml 的 mcp_servers（按服务名做键），stdio 写 command、args，网址版写 url、headers
- JSON：Claude Code 项目级 .mcp.json 的 mcpServers 格式（stdio 写 "type": "stdio"、command、args；
  网址版写 "type": "http"、url、headers）
stdio 的命令直接写 Python 解释器加 eaqs.py（我定）：不经 .cmd、sh 启动器，Windows 上不用 cmd /c，
拷来拷去丢了可执行权限也不怕。Python 换了或文件夹搬了，重新执行 eaqs mcp config。
"""
import json
import sys

from eaqs_db import paths

NAME = "eaqs-db"
TOKEN = "<你的令牌>"
CHECKED = "2026-12-20"
DOCS = {"claude-code": "https://code.claude.com/docs/en/mcp",
        "hermes": "https://hermesagent.com/docs/user-guide/features/mcp",
        "json": "https://code.claude.com/docs/en/mcp"}
CLIENTS = ("claude-code", "hermes", "json")
_PLAIN = set("-_./\\:=@+,")
_RISKY = set('"$`%!')


def stdio_command(python=None, home=None):
    """这台机器上启动 MCP（stdio）的命令：解释器、与启动器相同的参数、eaqs.py、mcp。"""
    home = paths.HOME if home is None else home
    return [str(python or sys.executable), "-I", "-B", "-X", "utf8", str(home / "eaqs.py"), "mcp"]


def arg(text):
    """命令行里的一个参数：只有字母、数字（含中文）和 -_./\\:=@+, 就原样写，否则加双引号
    （PowerShell、cmd、bash 都认）。带 " $ ` % ! 的写不安全，报错改用 JSON 写法。"""
    if text and all(c.isalnum() or c in _PLAIN for c in text):
        return text
    if any(c in _RISKY for c in text):
        raise ValueError(f"路径里有 {' '.join(sorted(_RISKY & set(text)))} 这类字符，命令行不好写，改用 JSON 写法")
    return f'"{text}"'


def _dump(value):
    return json.dumps(value, ensure_ascii=False)


def unsafe(parts):
    """这几个参数里有命令行写不安全的（见 arg）就返回原因，都能写就返回 None。"""
    for text in parts:
        try:
            arg(text)
        except ValueError as exc:
            return str(exc)
    return None


def snippets(command=None, url=None, token=TOKEN):
    """command：stdio 的命令（列表）；url：网址版的地址；token：网址版请求头里的令牌（None 表示不用令牌）。
    返回 {客户端: 文字}，键是 claude-code、hermes、json，网址版加后缀 -http。
    命令行写不安全时（路径或地址里有 " $ ` % !）只是不给 Claude Code 的命令行写法；JSON、Hermes 的写法
    用 JSON 字符串转义，总能写，照给。"""
    out = {}
    if command:
        if not unsafe(command):
            out["claude-code"] = f"claude mcp add --transport stdio {NAME} -- " + " ".join(arg(x) for x in command)
        out["hermes"] = "\n".join(["mcp_servers:", f"  {NAME}:", f"    command: {_dump(command[0])}",
                                   f"    args: {_dump(command[1:])}"])
        out["json"] = json.dumps({"mcpServers": {NAME: {"type": "stdio", "command": command[0], "args": command[1:]}}},
                                 ensure_ascii=False, indent=2)
    if url:
        header = f"Bearer {token}" if token else None
        if not unsafe([url]):
            out["claude-code-http"] = (f"claude mcp add --transport http {NAME} {arg(url)}"
                                       + (f' --header "Authorization: {header}"' if header else ""))
        lines = ["mcp_servers:", f"  {NAME}:", f"    url: {_dump(url)}"]
        if header:
            lines += ["    headers:", f"      Authorization: {_dump(header)}"]
        out["hermes-http"] = "\n".join(lines)
        entry = {"type": "http", "url": url}
        if header:
            entry["headers"] = {"Authorization": header}
        out["json-http"] = json.dumps({"mcpServers": {NAME: entry}}, ensure_ascii=False, indent=2)
    return out
