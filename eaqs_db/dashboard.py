"""Thin adapter. Dashboard failure must not replace the collector's exit code."""
import contextlib
import io
import json
import sys
from .client import utc


def render(root):
    try:
        from .db_dashboard import generate_dashboard
        src=root/"_status/status.json"
        target=root/"_dashboard/index.html"
        if any(p.resolve()!=p.absolute() for p in (src,target)):
            raise ValueError("重定向路径")
        with contextlib.redirect_stderr(io.StringIO()):
            if not generate_dashboard(src,target):
                return 0
        why="状态文件不可用"
    except Exception as err:
        why=type(err).__name__
    warning={"utc":utc(),"level":"WARN","detail":"看板生成失败 "+why}
    try:
        path=root/"_log/dashboard-warnings.jsonl"
        if path.resolve()!=path.absolute():
            raise OSError
        path.parent.mkdir(parents=True,exist_ok=True)
        with path.open("a",encoding="utf8") as h:
            h.write(json.dumps(warning,ensure_ascii=False)+"\n")
    except OSError:
        print(warning["detail"],file=sys.stderr)
    return 1
