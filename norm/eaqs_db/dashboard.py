"""Thin adapter. Dashboard failure must not replace the collector's exit code."""
import contextlib
import io
import json
import sys
from .client import utc


def render(root):
    """生成状态页（_dashboard/index.html），接着生成看板网页要读的站点数据（_site/，eaqs_db/site.py）。
    成功返回 0；任何一步失败都记一条警告（_log/dashboard-warnings.jsonl）并返回 1，不影响数据本身。"""
    part="状态页"
    try:
        from .db_dashboard import generate_dashboard
        src=root/"_status/status.json"
        target=root/"_dashboard/index.html"
        if any(p.resolve()!=p.absolute() for p in (src,target,root/"_site")):
            raise ValueError("重定向路径")
        with contextlib.redirect_stderr(io.StringIO()):
            failed=generate_dashboard(src,target)
        if not failed:
            from .site import build,ready
            if not ready(root):
                return 0  # 还没有数据目录或清单（例如刚建的空库）：没有站点数据可生成
            part="站点数据"
            build(root)
            return 0
        why="状态文件不可用"
    except Exception as err:
        why=f"{part}：{type(err).__name__}"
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
