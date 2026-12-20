"""看板网页的静态检查（第二版计划 4.5「网页不连任何外部地址」，6.3「相对路径没问题」）：
1. 网页、样式、脚本里没有外部地址。只认两类，都不请求：MCP 指南按 GitHub Pages 的网址推出仓库地址，写进提示词；
   各客户端写法的出处（官方文档的链接，点了才在新标签页打开）。
2. 网页的内容安全策略只许连本站（脚本、样式、字体、取数都是 'self'）。
3. index.html 引用的脚本、样式、字体都是包里的相对路径，文件存在。
4. 样式里的 url(...) 都是相对路径，文件存在。
5. 脚本的 import（静态和动态，vendor 里的也查）和按脚本位置算的地址都是相对路径，文件存在。
6. 页面底纹的图块与颜色变量一致（grid_tile.py）。
浏览器实测另有「对外请求 0 次」（S5 的 qa.mjs）。"""
from html.parser import HTMLParser
from pathlib import Path
import re
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import grid_tile  # noqa: E402  同目录的辅助模块：页面底纹图块的生成和解开
SITE = HERE.parents[1] / "site"
URL = re.compile(r"https?://[^\s'\"`)<>]+")
ALLOWED = {("js/guide.js", "https://github.com/${host.split("),  # 推出仓库地址，写进提示词
           ("js/guide.js", "https://code.claude.com/docs/en/mcp"),  # 写法的出处（DOCS），只显示链接
           ("js/guide.js", "https://hermesagent.com/docs/user-guide/features/mcp")}
IMPORT = re.compile(r"""(?:\bimport\s*(?:[\w*{}\s,$]+\sfrom\s*)?|\bexport\s*(?:\*|\{[^}]*\})\s*from\s*|\bimport\s*\(\s*"""
                    r"""|\bnew\s+URL\(\s*(?=['"][^'"]+['"]\s*,\s*import\.meta\.url))(['"])([^'"]+)\1""")
# 最后一种是按脚本位置算的地址（图表库用 new URL('../vendor/echarts/echarts.min.js', import.meta.url) 加载）


def text_files(*suffixes, vendor=False):
    for p in sorted(SITE.rglob("*")):
        rel = p.relative_to(SITE).as_posix()
        if p.is_file() and p.suffix in suffixes and (vendor or not rel.startswith("vendor/")):
            yield rel, p.read_text("utf-8")


def relative(ref):
    return not re.match(r"^(?:[a-z][a-z0-9+.-]*:|//|/)", ref, re.I)


class Refs(HTMLParser):
    def __init__(self):
        super().__init__()
        self.refs, self.csp = [], None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "script" and a.get("src"):
            self.refs.append(a["src"])
        if tag == "link" and a.get("href") and a.get("rel") != "icon":
            self.refs.append(a["href"])
        if tag == "img" and a.get("src"):
            self.refs.append(a["src"])
        if tag == "meta" and (a.get("http-equiv") or "").lower() == "content-security-policy":
            self.csp = a.get("content")


class Static(unittest.TestCase):
    def test_no_outside_addresses(self):
        found = []
        for rel, text in text_files(".html", ".css", ".js", ".mjs"):
            for m in URL.finditer(text):
                if (rel, m.group(0)) not in ALLOWED:
                    found.append(f"{rel}: {m.group(0)}")
        self.assertEqual(found, [])

    def test_static_info_says_not_served(self):
        """公开网站上 _eaqs/info.json 是静态文件：serve 为 false（MCP 指南给模板），取得到所以控制台不报 404。"""
        import json
        info = json.loads((SITE / "_eaqs" / "info.json").read_text("utf-8"))
        self.assertIs(info["serve"], False)
        self.assertEqual(sorted(info), ["note", "serve"])

    def test_csp_self_only(self):
        page = Refs()
        page.feed((SITE / "index.html").read_text("utf-8"))
        rules = dict((r.split()[0], r.split()[1:]) for r in page.csp.split(";") if r.strip())
        for name in ("default-src", "script-src", "font-src", "connect-src"):
            self.assertEqual(rules[name], ["'self'"], name)
        self.assertEqual(rules["object-src"], ["'none'"])

    def test_html_refs(self):
        page = Refs()
        page.feed((SITE / "index.html").read_text("utf-8"))
        self.assertTrue(page.refs)
        for ref in page.refs:
            self.assertTrue(relative(ref), ref)
            self.assertTrue((SITE / ref).is_file(), ref)

    def test_css_urls(self):
        for rel, text in text_files(".css"):
            for ref in re.findall(r"url\(\s*['\"]?([^'\")]+)", text):
                with self.subTest(file=rel, ref=ref):
                    if ref.startswith("data:"):
                        continue
                    self.assertTrue(relative(ref), ref)
                    self.assertTrue(((SITE / rel).parent / ref).resolve().is_file(), ref)

    def test_grid_tile(self):
        """页面底纹的两张图块（1x、2x）与颜色变量一致：解开样式里的 PNG，逐点对照按 --bg、--main、--grid 算出的样子。"""
        css = (SITE / "css" / "app.css").read_text("utf-8")
        body = re.search(r"\nbody \{(.*?)\}", css, re.S).group(1)
        uris = re.findall(r'url\("(data:image/png;base64,[^"]+)"\)', body)
        self.assertEqual(len(set(uris)), 2, "body 里应有 1x、2x 两张图块")
        self.assertIn("background-size: 32px 32px", body)
        c = grid_tile.colors(css)
        for uri in set(uris):
            got = grid_tile.decode(uri)
            scale = len(got) // 32
            with self.subTest(scale=scale):
                self.assertIn(scale, (1, 2))
                self.assertEqual(got, grid_tile.expected(scale, *c), "图块颜色与变量对不上：运行 python tests/site/grid_tile.py 重新生成")

    def test_imports(self):
        seen = 0
        for rel, text in text_files(".js", ".mjs", vendor=True):
            if rel.endswith(".min.js"):
                continue  # 打包好的图表库，没有 import
            body = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
            for m in IMPORT.finditer(body):
                spec = m.group(2)
                with self.subTest(file=rel, spec=spec):
                    self.assertTrue(spec.startswith(("./", "../")), "只用相对路径导入")
                    self.assertTrue(((SITE / rel).parent / spec).resolve().is_file())
                    seen += 1
        self.assertGreater(seen, 20)


if __name__ == "__main__":
    unittest.main()
