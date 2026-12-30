"""数据库看板（规范层版）的入口。

  python board.py            在本机打开看板（不用装别的）
  python board.py refresh    数据更新以后重新生成看板：先算应用层，再逐表检查，再生成网页要读的数据（要装 duckdb、pyarrow、pandas、psutil）
                            少了表、少了指标要的列、有数的个数比上次少很多，都会停下来说清是哪几个，网页还是完整的上一版
  python board.py refresh --accept 表名      比上次少很多、看过确实该少的，放行这一张（可以写几次）
"""
import argparse
from pathlib import Path
import sys

HOME = Path(__file__).resolve().parent
sys.path.insert(0, str(HOME))
sys.dont_write_bytecode = True


def main():
    p = argparse.ArgumentParser(description="数据库看板（规范层版）")
    p.add_argument("do", nargs="?", default="open", choices=("open", "refresh"), help="open 打开看板（默认）；refresh 重新生成")
    p.add_argument("--data", default=str(HOME / "data"), help="数据文件夹，默认是旁边的 data")
    p.add_argument("--port", type=int, default=8770)
    p.add_argument("--accept", action="append", default=[], metavar="表名", help="refresh 用：这张表的数比上次少很多，看过确实该少，放行")
    p.add_argument("--no-browser", action="store_true", help="只开服务，不打开浏览器")
    a = p.parse_args()
    if a.do == "refresh":
        try:
            from eaqs_db import finder, norm   # finder 要先能导入：缺东西在这里就说
            return norm.main(Path(a.data).resolve(), a.accept)
        except ModuleNotFoundError as err:
            print(f"没有生成：缺 {err.name}。refresh 要装 duckdb、pyarrow、pandas、psutil；程序文件夹要拷全（sources/ 也要）", file=sys.stderr)
        except Exception as err:
            if type(err).__name__ not in ("Stop", "Missing", "Stuck"):   # 没料到的错：原话留着，给修的人看
                import traceback
                traceback.print_exc()
            print(f"没有生成，看板还是完整的上一版：{err}", file=sys.stderr)
        return 1
    if a.accept:
        p.error("--accept 只和 refresh 一起用")
    from eaqs_db.serve import serve
    return serve(a.data, a.port, not a.no_browser)


if __name__ == "__main__":
    sys.exit(main())
