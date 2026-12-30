"""在本机打开看板：只用 Python 自带的功能，不用装别的。

- 只听本机地址（127.0.0.1），别的电脑连不上；只读，只接受 GET、HEAD。
- 网页在 site/，数据在 data/。正式的规范表、下完历史的贴源表不在 data/ 里，按 config/norm/places.json 到原处读。
- 数据里只放行网页要用的几处（ALLOW），别的一律 404；路径里不许有 ..、反斜杠、盘符、以点开头的名字。
- 支持分段读（Range）：网页读大表时只读要用的那几段。
- 网页只连本站（内容安全策略），不连任何外部地址。
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import contextlib
import os
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit

from . import norm

HOME = Path(__file__).resolve().parents[1]
ALLOW = ("_site/", "norm/", "app/", "raw/", "by_code/")
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8", ".json": "application/json", ".parquet": "application/vnd.apache.parquet",
         ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon", ".woff2": "font/woff2", ".txt": "text/plain; charset=utf-8"}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self'; "
       "connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
HOSTS = ("127.0.0.1", "localhost")
STEP = 1 << 18


def plain(rel):
    """相对路径合不合规。"""
    parts = rel.split("/")
    return bool(rel) and not any(c in rel for c in "\\\0:") and all(p and not p.startswith(".") for p in parts)


def locate(site, root, path):
    """网址里的路径 → 文件；不给看的返回 None。"""
    rel = unquote(path).lstrip("/") or "index.html"
    if not plain(rel):
        return None
    if not rel.startswith("data/"):
        at, top = site / rel, site
    else:
        rel = rel[5:]
        if not rel.startswith(ALLOW):
            return None
        at = norm.place(root, rel)
        top = root if at.is_relative_to(root) else None      # 不在 data/ 里的，位置由 places.json 定，不由网址定
    if not at.is_file():
        return None
    if top is not None and not at.resolve().is_relative_to(top.resolve()):
        return None                                   # 不跟着链接跑出去
    return at


def span(header, size):
    """Range 头 → (从, 到)，两头都包括；没有就 None；写得不对或超出文件返回 False。"""
    if not header:
        return None
    m = re.fullmatch(r"bytes=(\d*)-(\d*)", header.strip())
    if not m or not (m[1] or m[2]):
        return None if not m else False
    a, b = (int(m[1]), int(m[2]) if m[2] else size - 1) if m[1] else (max(size - int(m[2]), 0), size - 1)
    return (a, min(b, size - 1)) if a <= b and a < size else False


def handler(site, root):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version, sys_version = "EAQS", ""

        def _send(self, status, kind, size, more=()):
            self.send_response(status)
            for k, v in (("Content-Type", kind), ("Content-Length", str(size)), ("X-Content-Type-Options", "nosniff"), ("Cache-Control", "no-cache"),
                         ("Referrer-Policy", "no-referrer"), ("Content-Security-Policy", CSP), *more):
                self.send_header(k, v)
            self.end_headers()

        def _say(self, status, text, more=()):
            body = text.encode("utf-8")
            self._send(status, "text/plain; charset=utf-8", len(body), more)
            if self.command != "HEAD":
                self.wfile.write(body)

        def do_GET(self):
            if (self.headers.get("Host") or "").rsplit(":", 1)[0].lower() not in HOSTS:
                return self._say(400, "只接受本机地址")
            for _ in range(5):        # 正在换新的一版：刚找到位置，文件就搬走了，再找一次
                at = locate(site, root, urlsplit(self.path).path)
                if at is None:
                    return self._say(404, "没有这个文件")
                with contextlib.suppress(FileNotFoundError):
                    h = open(at, "rb")
                    break
            else:
                return self._say(503, "正在换新的一版，过一会儿再读")
            with h:                   # 大小、时间、内容都从同一个打开的文件来：中途换了新的，也不会一半旧一半新
                return self._give(at, h)

        def _give(self, at, h):
            info = os.fstat(h.fileno())
            tag = f'"{info.st_mtime_ns:x}-{info.st_size:x}"'
            more = [("ETag", tag), ("Accept-Ranges", "bytes")]
            if self.headers.get("If-None-Match") == tag and not self.headers.get("Range"):
                self.send_response(304)
                self.send_header("ETag", tag)
                self.end_headers()
                return None
            part = span(self.headers.get("Range"), info.st_size)
            if part is False:
                return self._say(416, "这一段不在文件里", [("Content-Range", f"bytes */{info.st_size}")])
            a, b = part or (0, info.st_size - 1)
            if part:
                more.append(("Content-Range", f"bytes {a}-{b}/{info.st_size}"))
            self._send(206 if part else 200, TYPES.get(at.suffix.lower(), "application/octet-stream"), b - a + 1, more)
            if self.command == "HEAD":
                return None
            h.seek(a)
            left = b - a + 1
            while left > 0 and (block := h.read(min(STEP, left))):
                self.wfile.write(block)
                left -= len(block)
            return None

        do_HEAD = do_GET

        def _no(self):
            self.close_connection = True
            self._say(405, "只能看，不能改", [("Allow", "GET, HEAD")])

        do_POST = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = _no

        def handle_one_request(self):
            try:
                super().handle_one_request()
            except (ConnectionError, TimeoutError):   # 网页切走了，浏览器自己断开
                self.close_connection = True

        def log_message(self, *_):
            pass

    return Handler


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"   # Windows 上这个开关会让两个程序同时占一个端口


def serve(root=None, port=8770, open_it=False, say=print):
    root = Path(root or HOME / "data").resolve()
    if not norm.place(root, "_site/index.json").is_file():
        raise SystemExit("还没有看板数据：先运行 board.py refresh")
    for p in range(port, port + 20):          # 端口被别的程序占了就往后找一个
        try:
            server = Server(("127.0.0.1", p), handler(HOME / "site", root))
            break
        except OSError:
            continue
    else:
        raise SystemExit(f"{port} 到 {port + 19} 这些端口都被占了，用 --port 换一个")
    url = f"http://127.0.0.1:{server.server_port}/"
    say(f"看板已经打开：{url}\n关掉这个窗口就停。")
    if open_it:
        import webbrowser
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
