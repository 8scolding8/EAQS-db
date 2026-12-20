"""MCP 配置写法：看板页面（site/js/guide.js）和命令行、/_eaqs/info.json（eaqs_api/_guide.py）逐字相同。

两边各自按同一组输入生成 Claude Code、Hermes、JSON 三种写法（本机 stdio 和网址版），比对每个字符；
命令行参数的加引号规则也逐个比（含中文、空格、各种 Unicode 字母数字、不安全的字符）。
另外核对写法本身：JSON 写法能解析、命令和参数原样；Hermes 写法的引号是 JSON 字符串（YAML 也认）。
没有 Node 时跳过；设 EAQS_REQUIRE_NODE=1 时判失败（GitHub 上的自动验证这样设）。
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
from eaqs_api import _guide as guide  # noqa: E402

NODE = os.environ.get("EAQS_NODE") or shutil.which("node")
REQUIRE = os.environ.get("EAQS_REQUIRE_NODE") == "1"
TAIL = ["-I", "-B", "-X", "utf8"]
COMMANDS = [
    ["C:\\Users\\某人\\anaconda3\\python.exe", *TAIL, "C:\\Users\\某人\\Desktop\\EAQS-db\\eaqs.py", "mcp"],
    ["C:\\Program Files\\Python313\\python.exe", *TAIL, "D:\\数据 库\\EAQS-db (2)\\eaqs.py", "mcp"],
    ["/home/u/EAQS-db/.venv/bin/python", *TAIL, "/home/u/EAQS-db/eaqs.py", "mcp"],
    ["<Python 路径>", *TAIL, "<EAQS-db 文件夹>/eaqs.py", "mcp"],
    ["/srv/e$x/python", *TAIL, "/srv/eaqs.py", "mcp"],
]
URLS = ["http://127.0.0.1:8765/mcp", "http://[::1]:8766/mcp", "http://eaqs.internal:8765/mcp"]
ARGS = ["", "abc", "a b", "中文路径", "C:\\x\\y.py", "/a/b-c_d.e:f=g@h+i,j", "½Ⅻß٣", "😀", "e\u0301", "a&b",
        "x$y", 'x"y', "x%y", "x!y", "x`y", "(1)", "a'b"]


def cases():
    out = [dict(command=c, url=None) for c in COMMANDS]
    for url in URLS:
        out += [dict(command=None, url=url), dict(command=None, url=url, token=None),
                dict(command=None, url=url, token="tok-123")]
    out.append(dict(command=COMMANDS[0], url=URLS[0], token=None))
    return out


def python_side(items):
    def attempt(fn):
        try:
            return {"ok": fn()}
        except ValueError:
            return {"error": True}
    return [attempt(lambda c=c: guide.snippets(c["command"], c["url"], **({"token": c["token"]} if "token" in c else {})))
            for c in items]


@unittest.skipUnless(NODE or REQUIRE, "没有 Node")
class Parity(unittest.TestCase):
    def test_same_text(self):
        self.assertTrue(NODE, "要求有 Node（EAQS_REQUIRE_NODE=1）但没找到")
        items = cases()
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "input.json"
            source.write_text(json.dumps(dict(snippets=items, args=ARGS), ensure_ascii=False), encoding="utf-8")
            r = subprocess.run([NODE, str(HERE / "guide.mjs"), str(source)], capture_output=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        page = json.loads(r.stdout.decode("utf-8"))
        self.assertEqual(page["constants"], dict(NAME=guide.NAME, TOKEN=guide.TOKEN, CHECKED=guide.CHECKED,
                                                 DOCS=guide.DOCS, CLIENTS=list(guide.CLIENTS)))
        mine = python_side(items)
        self.assertEqual(len(page["snippets"]), len(mine))
        for item, a, b in zip(items, page["snippets"], mine):
            self.assertEqual(a, b, item)
        self.assertEqual(sorted(page["snippets"][4]["ok"]), ["hermes", "json"])  # 路径里有 $：只不给命令行写法
        for text, a in zip(ARGS, page["args"]):
            try:
                b = {"ok": guide.arg(text)}
            except ValueError:
                b = {"error": True}
            self.assertEqual(a, b, repr(text))


class Shape(unittest.TestCase):
    def test_snippets_round_trip(self):
        command = COMMANDS[1]
        text = guide.snippets(command, URLS[0])
        self.assertEqual(json.loads(text["json"]), {"mcpServers": {guide.NAME: {"type": "stdio", "command": command[0],
                                                                               "args": command[1:]}}})
        self.assertEqual(json.loads(text["json-http"]), {"mcpServers": {guide.NAME: {
            "type": "http", "url": URLS[0], "headers": {"Authorization": f"Bearer {guide.TOKEN}"}}}})
        hermes = text["hermes"].splitlines()
        self.assertEqual(hermes[:2], ["mcp_servers:", f"  {guide.NAME}:"])
        self.assertEqual(json.loads(hermes[2].split(": ", 1)[1]), command[0])
        self.assertEqual(json.loads(hermes[3].split(": ", 1)[1]), command[1:])
        self.assertEqual(text["claude-code"], 'claude mcp add --transport stdio eaqs-db -- "C:\\Program Files\\Python313\\python.exe" '
                                              '-I -B -X utf8 "D:\\数据 库\\EAQS-db (2)\\eaqs.py" mcp')
        self.assertEqual(text["claude-code-http"], 'claude mcp add --transport http eaqs-db http://127.0.0.1:8765/mcp '
                                                   '--header "Authorization: Bearer <你的令牌>"')
        bare = guide.snippets(None, URLS[0], token=None)
        self.assertEqual(sorted(bare), ["claude-code-http", "hermes-http", "json-http"])
        self.assertNotIn("Authorization", "".join(bare.values()))

    def test_unsafe_path_keeps_json(self):
        """路径里有命令行写不安全的字符：不给 Claude Code 的命令行写法，JSON、Hermes 照给且原样。"""
        command = COMMANDS[4]
        text = guide.snippets(command, "http://127.0.0.1:8765/m$cp", token=None)
        self.assertEqual(sorted(text), ["hermes", "hermes-http", "json", "json-http"])
        self.assertEqual(json.loads(text["json"])["mcpServers"][guide.NAME]["command"], "/srv/e$x/python")
        self.assertIn("$", guide.unsafe(command))
        self.assertIsNone(guide.unsafe(COMMANDS[1]))

    def run_config(self, *argv, command=None):
        """在本进程里执行 eaqs mcp config（stdio 的命令可以换成别的路径），返回 (退出码, 打印的文字)。"""
        import contextlib
        import io
        from unittest import mock
        from eaqs_api import serve
        out = io.StringIO()
        with mock.patch.object(guide, "stdio_command", return_value=command or guide.stdio_command()), \
                contextlib.redirect_stdout(out):
            code = serve.config(list(argv))
        return code, out.getvalue()

    def test_config_prints_the_same_text(self):
        """eaqs mcp config 打印的写法与看板、info.json 用的 snippets 逐字相同；网址版按 --url、--no-token。"""
        code, out = self.run_config("--url", URLS[0], "--no-token")
        self.assertEqual(code, 0)
        for key, value in guide.snippets(guide.stdio_command(), URLS[0], token=None).items():
            self.assertIn("\n" + value + "\n", out, key)
        self.assertNotIn("Authorization", out)
        self.assertTrue(out.strip().splitlines()[-1].startswith("EAQS OK mcp config all"), out)
        code, out = self.run_config("hermes")
        self.assertEqual(code, 0)
        self.assertNotIn("claude mcp add", out)
        self.assertIn(guide.snippets(guide.stdio_command())["hermes"], out)

    def test_config_with_unsafe_path(self):
        """路径里有 $：说明原因、照给 JSON 和 Hermes 写法，不给命令行写法；仍是 EAQS OK（能用的写法已经给了）。"""
        code, out = self.run_config(command=COMMANDS[4])
        self.assertEqual(code, 0)
        self.assertNotIn("claude mcp add", out)
        self.assertIn("路径里有 $ 这类字符", out)
        self.assertIn(guide.snippets(COMMANDS[4])["json"], out)
        self.assertIn(guide.snippets(COMMANDS[4])["hermes"], out)

    def test_stdio_command_is_this_machine(self):
        import sys
        command = guide.stdio_command()
        self.assertEqual(command[0], sys.executable)
        self.assertEqual(command[1:5], TAIL)
        self.assertTrue(Path(command[5]).is_file() and Path(command[5]).name == "eaqs.py")
        self.assertEqual(command[6], "mcp")


if __name__ == "__main__":
    unittest.main(verbosity=2)
