"""eaqs serve：本机看板服务（第二版计划 4.5、第十二节），同一个地址上还有只读 MCP（/mcp）。

- 谁能连上、是谁、能看什么由 config 的 [access] 定（见 eaqs_api/_access.py）：
  mode = none 只许本机，不认人（默认）；token 每人一个令牌，名单只存哈希；proxy 由前置的统一登录传入身份。
  没开鉴权时不监听非本机地址；不安全的组合（_access.problems）一律拒绝启动。
- 提供包里 site/ 下的看板网页，以及数据根下看板要读的文件（/data/…，支持 HTTP 分段读 Range）。
- 只读：网页和数据只接受 GET、HEAD；/mcp 按 MCP 的约定收 POST，7 个工具都只读。数据根里只放行白名单
  （DATA_ALLOW），别的一律 404；路径里不许有 ..、反斜杠、盘符、以点开头的名字；不跟随链接，不出数据根。
- 能看什么：看不全三种可见范围的人，站点数据（_site/index.json）只给他能看的数据集，别的数据集的详情、样例、
  原始文件一律 404，整库的目录、清单、状态、校验文件也不给。MCP 和取数函数按同一个名单过滤。
- 留痕：/data/ 下每读一次文件记一行（谁、何时、哪个数据集、多少字节）到日志目录的 eaqs_web.jsonl；
  MCP 的调用记在 eaqs_api.jsonl（谁、哪个入口、哪些表、多少行）；认证失败记在 eaqs_rejections.jsonl（只记次数）。
- 请求头 Host 必须是本机地址或 [access] hosts 里写的名字（防 DNS 重绑定）；/mcp 另外校验 Origin。
  网页带内容安全策略：只连本站，不连任何外部地址。
- 启动前看站点数据是不是最新（_site/index.json 记的状态时间与 _status/status.json 相同）；
  不是就重新生成（要拿得到写锁；拿不到就先用现有的，并提示）。
- --open 用默认浏览器打开。端口被占用报 E510。
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket
import sys
import threading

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
REFUSALS = {401: "需要令牌：浏览器里用户名随便填、密码填令牌；程序带请求头 Authorization: Bearer <令牌>",
            403: "这个身份不在名单里，或请求不是从允许的统一登录网关转来的"}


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


def dataset_of(rel):
    """数据根里的相对路径 → (类别, 数据集编号或 None)。编号的写法同数据目录：tushare 写接口名，其他写 来源.名称。"""
    parts = rel.split("/")
    if parts[0] == "_site":
        if rel == "_site/index.json":
            return "site-index", None
        if len(parts) == 3 and parts[1] in ("tables", "samples") and parts[2].endswith(".json"):
            return "site-" + parts[1][:-1], parts[2][:-5]
        if rel == "_site/finder.json" or (len(parts) == 3 and parts[1] == "stocks"):
            return "site-finder", None  # 常用指标、每只股票的小份：一个文件里有好几张表的数，看不全的人要裁过才给
        if rel == "_site/words.json":
            return "site-words", "stock_basic"  # 在市股票名单，取自这张表
        return "whole", None  # 以后新加的站点文件，没写清是哪张表的，看不全的人一律不给
    if parts[0] in ("raw", "files") and len(parts) >= 4:
        return parts[0], parts[2] if parts[1] == "tushare" else f"{parts[1]}.{parts[2]}"
    return "whole", None  # 整库的目录、清单、状态、校验文件


def _api_of(item):
    return item if isinstance(item, str) else item.get("api") if isinstance(item, dict) else None


def cut_index(doc, viewer):
    """给看不全的人的站点总览：只留他能看的数据集；分类树、搜索字段、汇总数字都按留下的重算。

    - 汇总的 bytes：整库版是数据根的总大小（含目录、清单、日志）；这里改成他能看的数据集的数据文件合计，
      不然会透露看不到的数据有多大。rows、with_data、levels、roles 也只算能看的。
    - 看不到的数据集连名字都不出现：最近一次更新的失败名单只留能看的；换源提示里有看不到的就整段不给；
      登记的备用源只留能看的；未登记来源的名单清空。"""
    keep = [t for t in doc.get("tables", []) if viewer.sees(t.get("visibility"))]
    ids = {t["id"] for t in keep}

    def prune(nodes):
        out = []
        for node in nodes:
            kids = prune(node.get("children", []))
            mine = [x for x in node.get("tables", []) if x in ids]
            count = len(mine) + sum(k["count"] for k in kids)
            if count:
                out.append(dict(node, children=kids, tables=mine, count=count))
        return out

    summary = dict(doc.get("summary") or {})
    summary.update(
        tables=len(keep), with_data=sum(1 for t in keep if t.get("rows")),
        rows=sum(t.get("rows") or 0 for t in keep), bytes=sum(t.get("bytes") or 0 for t in keep),
        levels=dict(sorted(Counter(t.get("check") or "—" for t in keep).items())),
        roles=dict(sorted(Counter(t.get("role") or "" for t in keep).items())))
    if any(t.get("failover") for t in doc.get("tables", []) if t["id"] not in ids):
        summary["failover"] = []  # 换源提示里不写数据集名，有看不到的表在换源就整段不给
    # 登记的备用源（内部、受限）：只留他能看的；它顶的 tushare 表他看不到的也不留
    summary["standby"] = [x for x in summary.get("standby") or []
                          if isinstance(x, dict) and viewer.sees(x.get("visibility")) and x.get("backs") in ids]
    if isinstance(summary.get("purity"), dict):
        summary["purity"] = dict(summary["purity"], unregistered=[])
    last = summary.get("last_update")
    if isinstance(last, dict) and isinstance(last.get("fails"), list):
        summary["last_update"] = dict(last, fails=[x for x in last["fails"] if _api_of(x) in ids])
    return dict(doc, summary=summary, tree=prune(doc.get("tree", [])), tables=keep,
                fields={k: v for k, v in (doc.get("fields") or {}).items() if k in ids})


class Visibility:
    """站点数据里每个数据集的可见范围（按 index.json 的修改时间缓存），和按可见范围裁过的 index.json。"""

    def __init__(self, root):
        self.path = Path(root) / "_site/index.json"
        self.lock = threading.Lock()
        self.stamp, self.doc, self.vis, self.cut = None, None, {}, {}

    def _load(self):
        info = self.path.stat()
        stamp = (info.st_mtime_ns, info.st_size)
        with self.lock:
            if stamp != self.stamp:
                doc = json.loads(self.path.read_bytes())
                self.doc, self.stamp, self.cut = doc, stamp, {}
                self.vis = {t["id"]: t.get("visibility") for t in doc.get("tables", [])}
            return self.doc, self.vis

    def sees(self, viewer, ident):
        try:
            _, vis = self._load()
        except (OSError, ValueError):
            return False
        return ident in vis and viewer.sees(vis[ident])

    def finder_for(self, viewer, path):
        """常用指标、每只股票的小份：只留他能看的表的那几项；一项都不留的时候也照样是合规的空清单。"""
        doc = json.loads(Path(path).read_bytes())
        if "items" in doc:
            doc["items"] = [i for i in doc["items"] if self.sees(viewer, i["table"])]
        else:
            keep = [n for n, k in enumerate(doc["keys"]) if self.sees(viewer, k.rsplit(".", 1)[0])]
            doc["keys"] = [doc["keys"][n] for n in keep]
            doc["dates"] = {t: v for t, v in doc["dates"].items() if self.sees(viewer, t)}
            doc["stocks"] = {c: [v[n] for n in keep] for c, v in doc["stocks"].items()} if keep else {}
        return json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

    def index_for(self, viewer):
        doc, _ = self._load()
        with self.lock:
            body = self.cut.get(viewer.scopes)
        if body is None:
            body = json.dumps(cut_index(doc, viewer), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            with self.lock:
                self.cut[viewer.scopes] = body
        return body


class Journal:
    """留痕：日志目录里追加一行 JSON。写不进去只在 stderr 报固定的代号，不影响服务。"""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.lock = threading.Lock()

    def write(self, name, entry):
        from ._core import redirected
        path = self.folder / name
        line = json.dumps(entry, ensure_ascii=False, allow_nan=False) + "\n"
        try:
            if redirected(path) or (path.exists() and (not path.is_file() or path.stat().st_nlink != 1)):
                raise OSError("unsafe log file")
            with self.lock, path.open("a", encoding="utf-8") as h:
                h.write(line)
        except (OSError, ValueError):
            print("AUDIT_WRITE_FAILED", file=sys.stderr, flush=True)


def _utc():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _header(scope, name):
    values = [v for k, v in scope.get("headers", []) if k.lower() == name]
    return values[0].decode("latin-1") if len(values) == 1 else ""


async def _plain(send, status, text, extra=()):
    body = text.encode("utf-8")
    headers = [(b"content-type", b"text/plain; charset=utf-8"), (b"content-length", str(len(body)).encode()),
               (b"cache-control", b"no-store"), (b"x-content-type-options", b"nosniff"), *extra]
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


def app(site, root, gate=None, mcp=None, logs=None, hosts=(), info=None):
    """看板服务（ASGI）。site 是网页目录，root 是数据根；gate 是认人的规则（默认 mode = none）；
    mcp 是挂在 /mcp 的 MCP 应用（不给就不开）；logs 是留痕目录（不给就不记）；hosts 是另外允许的主机名；
    info(viewer, host) 生成 /_eaqs/info.json（看板「MCP 配置指南」用；不给就 404）。"""
    from starlette.applications import Starlette
    from starlette.responses import FileResponse, PlainTextResponse, Response
    from starlette.routing import Route
    from ._access import Gate, LOCAL

    gate = gate or Gate()
    names = HOSTS | {h.rsplit(":", 1)[0].lower() if not h.endswith("]") else h.lower() for h in hosts}
    visible = Visibility(root)
    journal = Journal(logs) if logs else None

    async def handle(request):
        if request.method not in ("GET", "HEAD"):
            return PlainTextResponse("只读服务", status_code=405, headers={"Allow": "GET, HEAD", **HEADERS})
        who = request.scope.get("eaqs.viewer") or LOCAL
        path = request.scope["path"]
        if path == "/" or path == "/index.html":
            target = safe_join(site, "index.html")
        elif path == "/_eaqs/info.json":
            if info is None:
                return PlainTextResponse("没有这个文件", status_code=404, headers=HEADERS)
            body = json.dumps(info(who, request.headers.get("host", "")), ensure_ascii=False).encode("utf-8")
            return Response(body, media_type="application/json", headers=HEADERS)
        elif path.startswith("/data/"):
            rel = path[len("/data/"):]
            if not who.full:
                kind, ident = dataset_of(rel)
                if kind == "site-index":
                    try:
                        body = visible.index_for(who)
                    except (OSError, ValueError):
                        return PlainTextResponse("没有这个文件", status_code=404, headers=HEADERS)
                    return Response(body, media_type="application/json", headers=HEADERS)
                if kind == "site-finder":
                    target = safe_join(root, rel, DATA_ALLOW)
                    if target is None:
                        return PlainTextResponse("没有这个文件", status_code=404, headers=HEADERS)
                    return Response(visible.finder_for(who, target), media_type="application/json", headers=HEADERS)
                if kind == "whole" or (ident is not None and not visible.sees(who, ident)):
                    return PlainTextResponse("没有这个文件", status_code=404, headers=HEADERS)
            target = safe_join(root, rel, DATA_ALLOW)
        else:
            target = safe_join(site, path[1:])
        if target is None:
            return PlainTextResponse("没有这个文件", status_code=404, headers=HEADERS)
        kind = TYPES.get(target.suffix.lower(), "application/octet-stream")
        return FileResponse(target, media_type=kind, headers=HEADERS)

    web = Starlette(routes=[Route("/{path:path}", handle, methods=["GET", "HEAD", "POST", "PUT", "DELETE",
                                                                    "PATCH", "OPTIONS"])])

    async def lifespan(receive, send):
        while True:
            message = await receive()
            if message["type"] == "lifespan.startup":
                await send({"type": "lifespan.startup.complete"})
            elif message["type"] == "lifespan.shutdown":
                await send({"type": "lifespan.shutdown.complete"})
                return

    async def serve(scope, receive, send):
        if scope["type"] == "lifespan":
            return await (mcp(scope, receive, send) if mcp is not None else lifespan(receive, send))
        if scope["type"] != "http":
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            return
        host = _header(scope, b"host")
        name = host.rsplit(":", 1)[0] if not host.endswith("]") else host
        if name.lower() not in names:
            return await _plain(send, 400, "只接受本机地址")
        path = scope.get("path", "")
        to_mcp = path == "/mcp" or path.startswith("/mcp/")
        who, refused = gate.identify(scope.get("headers", []), scope.get("client"), "mcp-http" if to_mcp else "web")
        if refused:
            status, reason = refused
            if journal:
                journal.write("eaqs_rejections.jsonl", dict(utc=_utc(), reason=reason, count=1))
            challenge = ([(b"www-authenticate", b"Bearer" if to_mcp else b'Basic realm="EAQS-db", charset="UTF-8"')]
                         if status == 401 else [])
            return await _plain(send, status, REFUSALS[status], challenge)
        scope = dict(scope, **{"eaqs.viewer": who})
        if to_mcp:
            if mcp is None:
                return await _plain(send, 404, "这个服务没有开 MCP")
            return await mcp(scope, receive, send)
        if journal is None or not path.startswith("/data/"):
            return await web(scope, receive, send)
        kind, ident = dataset_of(path[len("/data/"):])
        seen = {}

        async def observed(message):
            if message["type"] == "http.response.start":
                seen["status"] = message["status"]
                length = [v for k, v in message.get("headers", []) if k.lower() == b"content-length"]
                seen["bytes"] = 0 if scope.get("method") == "HEAD" or not length else int(length[0])
            await send(message)

        try:
            await web(scope, receive, observed)
        finally:
            journal.write("eaqs_web.jsonl", dict(utc=_utc(), who=who.who, entry="web", kind=kind, dataset=ident,
                                                 status=seen.get("status"), bytes=seen.get("bytes", 0)))

    return serve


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


def info_maker(gate, mcp=True):
    """/_eaqs/info.json：看板「MCP 配置指南」按它显示这台电脑上的写法。本机模式才给本机路径。
    mcp 是这个服务开没开 /mcp（没开时页面不放「测试连接」）。"""
    from ._guide import snippets, stdio_command

    def make(who, host):
        url = f"http://{host}/mcp" if host else None
        out = dict(serve=True, mode=gate.mode, who=who.who, scopes=sorted(who.scopes), full=who.full,
                   mcp="mcp" if mcp else None)
        if gate.mode == "none":  # 本机模式：网址版不用令牌
            command = stdio_command()
            out["local"] = dict(command=command, snippets=snippets(command, url, token=None))
        else:  # 令牌、统一登录：只给网址版，令牌处放占位符，不显示真令牌
            out["remote"] = dict(snippets=snippets(None, url))
        return out
    return make


def main(argv=None):
    from eaqs_db import paths
    from ops.protocol import human, line, ok
    from . import _access as access
    p = argparse.ArgumentParser(prog="eaqs serve", allow_abbrev=False,
                                description="本机看板服务（同一地址上有只读 MCP：/mcp）")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--host", help="监听地址；不写就用 config 的 [access] listen（默认 127.0.0.1）")
    p.add_argument("--data", help="数据根（相对包根或绝对路径）；不写就用配置的数据根（本机一般是 db/）")
    p.add_argument("--open", action="store_true", help="启动后用默认浏览器打开")
    p.add_argument("--no-mcp", action="store_true", help="不开 /mcp，只开看板")
    a = p.parse_args(argv)
    conf = access.settings()
    host = a.host or conf.get("listen") or "127.0.0.1"
    if host in ("0.0.0.0", "::"):
        p.error("不许监听所有网卡（0.0.0.0、::）")
    if not access.is_loopback(host) and conf.get("mode") == "none":
        p.error("只允许本机回环地址（127.0.0.1 或 ::1）：访问鉴权没开（[access] mode = none），不监听别的地址")
    if not 1 <= a.port <= 65535:
        p.error("端口不合法")
    try:
        root = paths.resolve(a.data) if a.data else paths.data_root()
    except ValueError as exc:
        return human("E401", str(exc))
    if root.resolve() != root or root == root.parent:
        return human("E401", "数据根不能是卷根或重定向路径")
    unsafe = access.problems(conf, root, listen=host)
    if unsafe:
        return human("E401", "访问设置不安全，不启动：" + "；".join(unsafe))
    site = paths.HOME / "site"
    if not (site / "index.html").is_file():
        return human("E401", "包里没有看板网页（site/index.html），重新拷贝或克隆")
    if not (root / "catalog/tables.parquet").is_file():
        return human("E401", f"数据根里没有数据目录：{paths.relative(root)}")
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    with socket.socket(family, socket.SOCK_STREAM) as probe:
        try:
            probe.bind((host, a.port))
        except OSError:
            return human("E510", f"端口 {a.port} 被占用（可能看板已经开着，或别的程序在用）：换一个端口，"
                                 f"例如 serve --port {a.port + 1}")
    state, why = ensure_site(root)
    line("站点数据", why)
    if state in ("missing", "locked"):
        return human("E500", why)
    # 取数函数和 MCP 读同一个数据根（--data 给了别的数据根时也一样）
    os.environ["EAQS_DB_DIR"] = str(root)
    from ._core import QueryError, external
    try:
        logs = external("EAQS_DB_API_LOG_DIR")
    except QueryError as exc:
        return human("E401", f"留痕目录不能用：{exc}")
    gate = access.Gate(conf)
    shown = f"[{host}]" if ":" in host else host
    hosts = [f"{h}:{a.port}" for h in ("127.0.0.1", "localhost", "[::1]")] + list(conf.get("hosts") or [])
    if not access.is_loopback(host):
        hosts.append(f"{shown}:{a.port}")
    mcp, mcp_note = None, "没开（--no-mcp）"
    if not a.no_mcp:
        try:
            from . import _mcp
            _mcp.prepare()
            mcp = _mcp.http_app(hosts, [f"http://{h}" for h in hosts])
            mcp_note = f"http://{shown}:{a.port}/mcp"
        except Exception as exc:  # MCP 起不来不挡看板，最后一行写明原因
            mcp_note = f"没开（{type(exc).__name__}：{exc}）"
    import uvicorn
    url = f"http://{shown}:{a.port}/"
    server = uvicorn.Server(uvicorn.Config(
        app(site, root, gate=gate, mcp=mcp, logs=logs, hosts=conf.get("hosts") or [], info=info_maker(gate, mcp is not None)),
        host=host, port=a.port, log_level="warning", access_log=False, lifespan="on" if mcp else "off",
        proxy_headers=False, ws="none"))

    def announce():
        import time
        while not server.started and not server.should_exit:
            time.sleep(0.1)
        if server.started:
            line("数据根", paths.relative(root))
            line("访问", {"none": "只许本机（mode = none）", "token": "凭令牌（mode = token）",
                        "proxy": "由统一登录网关传入身份（mode = proxy）"}[gate.mode])
            line("MCP", mcp_note)
            where = "只在这台电脑上能打开" if access.is_loopback(host) else "私域网内凭身份打开"
            ok(f"serve 看板已启动：{url}（{where}；按 Ctrl+C 停止）")
            if a.open:
                import webbrowser
                webbrowser.open(url)
    threading.Thread(target=announce, daemon=True).start()
    server.run()
    return 0
