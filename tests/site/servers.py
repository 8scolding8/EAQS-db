"""测试用的本机 HTTP 服务（只监听 127.0.0.1 的随机端口，测完就关）。

- eaqs(site, root)：真正的看板服务（eaqs_api/web.py），支持分段读。数据根地址是 …/data/。
- plain(root, mode)：标准库的静态文件服务，用来模拟分段读出问题的服务器：
    ignore  不认 Range，一律回 200 和整个文件（例如一些代理、CDN）
    error   带 Range 的请求一律回 500；不带 Range 的正常回整个文件
"""
from contextlib import contextmanager
import functools
import http.server
import socket
import threading
import time


class _Handler(http.server.SimpleHTTPRequestHandler):
    mode = "ignore"

    def log_message(self, *args):
        pass

    def do_GET(self):
        if "Range" in self.headers:
            if self.mode == "error":
                self.send_error(500, "range requests are broken here")
                return
            del self.headers["Range"]
        super().do_GET()


@contextmanager
def plain(root, mode):
    handler = functools.partial(type("Handler", (_Handler,), {"mode": mode}), directory=str(root))
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}/"
    finally:
        httpd.shutdown()
        httpd.server_close()


@contextmanager
def eaqs(site, root):
    import uvicorn
    from eaqs_api.web import app
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    # 对账脚本读完一个大文件要连算好几秒，超过默认的 5 秒空闲就断线，下一次分段请求会撞上断开的连接
    server = uvicorn.Server(uvicorn.Config(app(site, root), log_level="warning", access_log=False, lifespan="off",
                                           timeout_keep_alive=60))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    deadline = time.monotonic() + 30
    while not server.started and thread.is_alive() and time.monotonic() < deadline:
        time.sleep(0.05)
    if not server.started:
        raise RuntimeError("看板服务没有起来")
    try:
        yield f"http://127.0.0.1:{port}/data/"
    finally:
        server.should_exit = True
        thread.join(15)
        sock.close()
