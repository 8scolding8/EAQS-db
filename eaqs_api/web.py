"""eaqs serve：本机看板服务（第二版计划 4.5、第十二节）。

- 只监听本机回环地址（127.0.0.1；--host 只接受 127.0.0.1、::1）。第十二节：没开鉴权时不监听非本机地址。
- 提供包里 site/ 下的看板网页，以及数据根下看板要读的文件（/data/…，支持 HTTP 分段读 Range）。
- 只读：只接受 GET、HEAD。数据根里只放行白名单（DATA_ALLOW），别的一律 404；路径里不许有 ..、反斜杠、
  盘符、以点开头的名字；不跟随链接，不出数据根。
- 请求头 Host 必须是本机地址（防 DNS 重绑定）。网页带内容安全策略：只连本机这个地址，不连任何外部地址。
- 启动前看站点数据是不是最新（_site/index.json 记的状态时间与 _status/status.json 相同）；
  不是就重新生成（要拿得到写锁；拿不到就先用现有的，并提示）。
- --open 用默认浏览器打开。端口被占用报 E510。
MCP（/mcp）在 S6 接进来，与看板同一个地址。
"""
import argparse
import os
from pathlib import Path
import socket

LOOPBACK = ("127.0.0.1", "::1")
HOSTS = {"127.0.0.1", "localhost", "[::1]", "::1"}
# 数据根里网页能读的位置（相对路径）。前缀以 / 结尾的是目录。
DATA_ALLOW = ("_site/", "raw/", "files/", "catalog/tables.parquet", "catalog/fields.parquet",
              "_manifest/manifest.parquet", "_status/status.json", "_log/checks.json", "_log/revisions.parquet",
              "_dashboard/index.html")
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".mjs": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".json": "application/json", ".parquet": "application/vnd.apache.parquet", ".svg": "image/svg+xml",
         ".png": "image/png", ".ico": "image/x-icon", ".txt": "text/plain; charset=utf-8",
         ".md": "text/plain; charset=utf-8", ".csv": "text/csv; charset=utf-8"}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
       "font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; "
       "frame-ancestors 'none'")
HEADERS = {"X-Content-Type-Options": "nosniff", "Cache-Control": "no-cache", "Referrer-Policy": "no-referrer",
           "Cross-Origin-Resource-Policy": "same-origin", "Content-Security-Policy": CSP}


def safe_join(base, rel, allow=None):
    """base 下的相对路径 rel → 文件路径；不合规（越界、隐藏文件、不在白名单、不是普通文件）返回 None。"""
    if not rel or "\\" in rel or "\0" in rel or ":" in rel or rel.startswith("/"):
        return None
    parts = rel.split("/")
    if any(p in ("", ".", "..") or p.startswith(".") for p in parts):
        return None
    if allow is not None and not any(rel == a or (a.endswith("/") and rel.startswith(a)) for a in allow):
        return None
    try:
        top = os.path.realpath(base)
        expect = os.path.join(top, *parts)
        real = os.path.realpath(expect)
    except OSError:
        return None
    # 数据根里面不许有链接把路径引到别处（数据根本身的位置不管）
    if os.path.normcase(real) != os.path.normcase(expect) or not os.path.isfile(real):
        return None
    return Path(real)


def app(site, root):
    """看板服务（ASGI）。site 是网页目录，root 是数据根。"""
    from starlette.applications import Starlette
    from starlette.responses import FileResponse, PlainTextResponse
    from starlette.routing import Route

    async def handle(request):
        if request.method not in ("GET", "HEAD"):
            return PlainTextResponse("只读服务", status_code=405, headers={"Allow": "GET, HEAD", **HEADERS})
        host = request.headers.get("host", "")
        name = host.rsplit(":", 1)[0] if not host.endswith("]") else host
        if name.lower() not in HOSTS:
            return PlainTextResponse("只接受本机地址", status_code=400, headers=HEADERS)
        path = request.scope["path"]
        if path == "/" or path == "/index.html":
            target = safe_join(site, "index.html")
        elif path.startswith("/data/"):
            target = safe_join(root, path[len("/data/"):], DATA_ALLOW)
        else:
            target = safe_join(site, path[1:])
        if target is None:
            return PlainTextResponse("没有这个文件", status_code=404, headers=HEADERS)
        kind = TYPES.get(target.suffix.lower(), "application/octet-stream")
        return FileResponse(target, media_type=kind, headers=HEADERS)

    return Starlette(routes=[Route("/{path:path}", handle, methods=["GET", "HEAD", "POST", "PUT", "DELETE",
                                                                       "PATCH", "OPTIONS"])])


def ensure_site(root):
    """站点数据是最新的就不动；不是就重新生成。返回 (状态, 说明)。"""
    from eaqs_db.files import Lock, load
    from eaqs_db.site import VERSION, build
    index = load(root / "_site/index.json", None)
    status = load(root / "_status/status.json", None)
    if status is None:
        return "missing", "数据根里没有状态文件（_status/status.json），先跑一次 check"
    if index and index.get("version") == VERSION and \
            (index.get("generated_from") or {}).get("status_utc") == status.get("generated_utc"):
        return "current", "站点数据是最新的"
    try:
        with Lock(root):
            out = build(root)
    except RuntimeError:
        if index:
            return "stale", "站点数据不是最新的，但写锁被占（有更新在跑），先用现有的；更新结束后会自动重建"
        return "locked", "还没有站点数据，写锁又被占（有更新在跑）；等更新结束后再启动"
    return "rebuilt", f"站点数据已重新生成（{out['tables']} 张表）"


def main(argv=None):
    from eaqs_db import paths
    from ops.protocol import human, line, ok
    p = argparse.ArgumentParser(prog="eaqs serve", allow_abbrev=False,
                                description="本机看板服务：只监听本机地址，只读")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--host", default="127.0.0.1", help="只接受 127.0.0.1 或 ::1")
    p.add_argument("--data", help="数据根（相对包根或绝对路径）；不写就用配置的数据根（本机一般是 db/）")
    p.add_argument("--open", action="store_true", help="启动后用默认浏览器打开")
    a = p.parse_args(argv)
    if a.host not in LOOPBACK:
        p.error("只允许本机回环地址（127.0.0.1 或 ::1）：访问鉴权还没开，不监听别的地址")
    if not 1 <= a.port <= 65535:
        p.error("端口不合法")
    try:
        root = paths.resolve(a.data) if a.data else paths.data_root()
    except ValueError as exc:
        return human("E401", str(exc))
    if root.resolve() != root or root == root.parent:
        return human("E401", "数据根不能是卷根或重定向路径")
    site = paths.HOME / "site"
    if not (site / "index.html").is_file():
        return human("E401", "包里没有看板网页（site/index.html），重新拷贝或克隆")
    if not (root / "catalog/tables.parquet").is_file():
        return human("E401", f"数据根里没有数据目录：{paths.relative(root)}")
    family = socket.AF_INET6 if ":" in a.host else socket.AF_INET
    with socket.socket(family, socket.SOCK_STREAM) as probe:
        try:
            probe.bind((a.host, a.port))
        except OSError:
            return human("E510", f"端口 {a.port} 被占用（可能看板已经开着，或别的程序在用）：换一个端口，"
                                 f"例如 serve --port {a.port + 1}")
    state, why = ensure_site(root)
    line("站点数据", why)
    if state in ("missing", "locked"):
        return human("E500", why)
    import threading
    import uvicorn
    host = f"[{a.host}]" if ":" in a.host else a.host
    url = f"http://{host}:{a.port}/"
    server = uvicorn.Server(uvicorn.Config(app(site, root), host=a.host, port=a.port, log_level="warning",
                                           access_log=False, lifespan="off"))

    def announce():
        import time
        while not server.started and not server.should_exit:
            time.sleep(0.1)
        if server.started:
            line("数据根", paths.relative(root))
            ok(f"serve 看板已启动：{url}（只在这台电脑上能打开；按 Ctrl+C 停止）")
            if a.open:
                import webbrowser
                webbrowser.open(url)
    threading.Thread(target=announce, daemon=True).start()
    server.run()
    return 0
