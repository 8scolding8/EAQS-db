"""eaqs doctor [--online]：自检。每项一行，最后一行按约定（见 ops/protocol.py）。

依次检查：包结构 → Python 和依赖 → 配置和数据根 → 写锁 → 上次运行 → 数据与清单 → 磁盘 → 令牌；
加 --online 再向 tushare 做一次最便宜的调用（上交所交易日历，今天一天），确认令牌和网络。
不改数据；令牌只读进内存，不显示。
"""
import argparse
import datetime as dt
import json
import os
import re
import sys

from eaqs_db import paths
from .protocol import human, line, next_step, ok

REQUIRED = ["eaqs.py", "eaqs", "eaqs.cmd", "requirements.lock", "config/eaqs.toml",
            "eaqs_db/__main__.py", "eaqs_db/paths.py", "eaqs_db/contracts.json", "eaqs_db/quality.json",
            "eaqs_db/dictionary.json", "eaqs_db/fields.csv", "eaqs_db/field_overrides.csv",
            "eaqs_db/market_sessions.csv", "eaqs_db/db_dashboard.html",
            "eaqs_api/__init__.py", "eaqs_api/_mcp.py", "eaqs_api/serve.py",
            "ops/protocol.py", "ops/doctor.py", "ops/setup.py", "ops/testrun.py",
            "tests/engine/run.py", "tests/api/run.py", "tests/ops/run.py"]
DATA = ["raw/tushare", "catalog/tables.parquet", "catalog/fields.parquet",
        "_manifest/manifest.parquet", "_log/checks.json", "_status/status.json"]
TOKEN = re.compile(r"(?<![0-9A-Za-z])[0-9A-Za-z]{32,}(?![0-9A-Za-z])")


def _token():
    """(令牌, 来源)；只在内存里。没有令牌返回 (None, None)；文件格式不对抛 ValueError。"""
    value = os.environ.get("TUSHARE_TOKEN", "").strip()
    if value:
        return value, "环境变量 TUSHARE_TOKEN"
    f = paths.token_file()
    if f is None:
        return None, None
    found = sorted(set(TOKEN.findall(f.read_text("utf-8-sig", errors="ignore"))))
    if len(found) != 1:
        raise ValueError(f"令牌文件 {paths.relative(f)} 里应恰好有 1 个令牌样的字符串，找到 {len(found)} 个")
    return found[0], "令牌文件 " + paths.relative(f)


def _online(token):
    """最便宜的一次调用。返回 (类别, tushare 原话)；类别同 eaqs_db.client.classify。
    这次调用记在 runtime/logs/doctor-calls.jsonl（不含令牌），不写数据根。"""
    import time
    import requests
    from eaqs_db.client import URL, classify
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).strftime("%Y%m%d")
    params = {"exchange": "SSE", "start_date": today, "end_date": today}
    http = requests.Session()
    http.trust_env = False
    started = time.monotonic()
    try:
        with http.post(URL, json={"api_name": "trade_cal", "token": token, "params": params,
                                  "fields": "exchange,cal_date,is_open"},
                       timeout=(10, 30), allow_redirects=False) as r:
            if r.status_code != 200:
                code, msg = (429 if r.status_code == 429 else -1), f"HTTP {r.status_code}"
            else:
                obj = r.json()
                code, msg = int(obj["code"]), str(obj.get("msg") or "")
    except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
        code, msg = -1, type(exc).__name__
    msg = re.sub(r"https?://\S+|[0-9A-Za-z]{32,}", "[redacted]", msg.replace(token, "[redacted]"))
    kind = classify(code, msg)
    log = paths.runtime("logs", "doctor-calls.jsonl")
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", encoding="utf-8") as h:
        h.write(json.dumps(dict(utc=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                                api="trade_cal", params=params, code=code, msg=msg, status=kind,
                                sec=round(time.monotonic() - started, 3)), ensure_ascii=False) + "\n")
    return kind, msg


def main(argv):
    p = argparse.ArgumentParser(prog="eaqs doctor")
    p.add_argument("--online", action="store_true", help="再向 tushare 做一次最便宜的调用，确认令牌和网络")
    a = p.parse_args(argv)
    notes = []
    print(f"EAQS-db 自检（包根文件夹：{paths.HOME.name}）", flush=True)

    # 1 包结构
    missing = [x for x in REQUIRED if not (paths.HOME / x).exists()]
    if missing:
        line("失败", "包结构不完整，缺：" + "、".join(missing))
        return human("E401", "包结构不完整，请重新拷贝或克隆整个文件夹")
    line("通过", "包结构完整")

    # 2 Python 和依赖
    from .setup import problems
    try:
        bad = problems()
    except (OSError, ValueError) as exc:
        line("失败", str(exc))
        return human("E401", "requirements.lock 读不了，请重新拷贝或克隆整个文件夹")
    if bad:
        line("失败", "；".join(bad[:6]) + ("……" if len(bad) > 6 else ""))
        return next_step("setup")
    line("通过", f"Python {sys.version.split()[0]}，依赖版本与 requirements.lock 一致")

    # 3 配置和数据根
    try:
        paths.config()
        env = os.environ.get("EAQS_DB_DIR")
        if env is not None and not os.path.isabs(env):
            raise ValueError("环境变量 EAQS_DB_DIR 须为绝对路径")
        root = paths.data_root()
        stop = paths.stop_bytes()
    except (OSError, ValueError) as exc:
        line("失败", f"配置有误：{exc}")
        return human("E401", "配置写错了，见上一行（config/eaqs.toml、config/local.toml）")
    where = "环境变量 EAQS_DB_DIR" if env is not None else "配置 paths.db"
    kind = "自带的一周库" if root == paths.HOME / "data" else "工作库"
    lack = DATA if not root.is_dir() else [x for x in DATA if not (root / x).exists()]
    if lack:
        line("失败", f"数据根 {paths.relative(root)} 不完整，缺：" + "、".join(lack))
        return human("E401", f"数据根 {paths.relative(root)} 不完整，请重新拷贝，或检查 {where}")
    line("通过", f"配置可读；数据根 {paths.relative(root)}（{kind}，来自{where}）")

    import pyarrow.parquet as pq
    from eaqs_db.files import Lock, disk, load

    # 4 写锁
    busy = False
    try:
        with Lock(root, timeout=0):
            pass
    except RuntimeError:
        busy = True
    if busy:
        line("提醒", "写锁被占用：另一个更新或下载正在运行，跳过上次运行和清单的核对")
        notes.append("更新进行中")
    else:
        line("通过", "写锁空闲")

    # 5 上次运行（只在没有运行中的任务时判断）
    if not busy:
        pending = load(root / "_log/pending-update.json", {})
        progress = load(root / "_log/progress.json", {})
        if pending.get("request"):
            request = pending["request"]
            line("失败", f"上次更新没有完成（截至 {request.get('end')}），重跑会从检查点接着做")
            return next_step("update --morning" if request.get("morning") else "update")
        if progress.get("state") == "running":
            line("失败", f"上次下载没有完成（{len(progress.get('apis') or [])} 张表，截至 {progress.get('end')}）")
            return human("E301", "上次全量或分批下载中途停了，是否续跑请负责人决定")
        line("通过", "上次运行已正常结束")

    # 6 数据与清单
    listed = {r["path"]: r for r in pq.read_table(root / "_manifest/manifest.parquet").to_pylist()}
    if not busy:
        on_disk = {f.relative_to(root).as_posix(): f.stat().st_size for f in (root / "raw/tushare").glob("*/*.parquet")}
        gone = sorted(set(listed) - set(on_disk))
        resized = sorted(x for x in set(listed) & set(on_disk) if listed[x]["bytes"] != on_disk[x])
        extra = sorted(set(on_disk) - set(listed))
        if gone or resized:
            line("失败", f"清单里的数据文件缺 {len(gone)} 个、大小不符 {len(resized)} 个，例如 {(gone + resized)[:2]}")
            return human("E320", "数据文件与清单对不上（被删或被改），请从备份恢复或重新取数")
        if extra:
            line("失败", f"有 {len(extra)} 个数据文件不在清单里，例如 {extra[:2]}")
            return next_step("manifest")
    status = load(root / "_status/status.json", {})
    checks = load(root / "_log/checks.json", {})
    levels = {k: sum(v.get("level") == k for v in checks.values()) for k in ("OK", "WARN", "FAIL", "未下载")}
    with_data = len({r["api"] for r in listed.values()})
    end = (status.get("last_update") or {}).get("end")
    line("通过", f"数据：{len(checks)} 张表登记，{with_data} 张有数据，{len(listed)} 个文件，"
                 f"{sum(r['rows'] for r in listed.values()):,} 行；最近一次更新截至 {end}")
    line("通过" if not levels["FAIL"] else "提醒",
         f"校验：通过 {levels['OK']}，提醒 {levels['WARN']}，失败 {levels['FAIL']}，没有数据 {levels['未下载']}"
         + ("（失败的表用 status 查看，交给负责人判断）" if levels["FAIL"] else ""))
    if levels["FAIL"]:
        notes.append(f"{levels['FAIL']} 张表校验失败")

    # 7 磁盘
    free = disk(root)
    if free < stop:
        line("失败", f"磁盘可用 {free / 1e9:.1f} GB，低于停线 {paths.stop_gb():g} GB")
        return human("E310", f"数据根所在磁盘只剩 {free / 1e9:.1f} GB，低于 {paths.stop_gb():g} GB 停线，请腾出空间")
    line("通过", f"磁盘可用 {free / 1e9:.1f} GB（停线 {paths.stop_gb():g} GB）")

    # 8 令牌
    try:
        token, origin = _token()
    except (OSError, ValueError) as exc:
        line("失败", str(exc))
        return human("E101", "tushare 令牌文件格式不对，请检查（不要把令牌发到聊天里）")
    if token is None:
        line("提醒", "没找到 tushare 令牌：只读功能可用，更新需要令牌（放进 secrets/tushare_token.txt 或设环境变量 TUSHARE_TOKEN）")
        if a.online:
            return human("E101", "没有 tushare 令牌，请放进 secrets/tushare_token.txt")
        notes.append("没有令牌，只能只读")
    else:
        line("通过", f"找到 tushare 令牌（{origin}，内容不显示）")

    # 9 联网（可选）
    if a.online and token is not None:
        kind, msg = _online(token)
        if kind == "ok":
            line("通过", "tushare 可连通，令牌有效")
        elif kind == "denied":
            line("失败", f"tushare 拒绝：{msg}")
            return human("E102", f"tushare 拒绝了令牌或权限：{msg}")
        elif kind in ("minute", "quota"):
            line("提醒", f"tushare 限流：{msg}（令牌有效，稍后自然恢复）")
            notes.append("tushare 限流中")
        elif kind == "network":
            line("失败", f"连不上 tushare：{msg}")
            return human("E120", f"连不上 tushare（{msg}），请检查这台机器的网络")
        else:
            line("失败", f"tushare 服务端报错：{msg}")
            return human("E121", f"tushare 服务端报错：{msg}")

    return ok("doctor 自检通过" + (f"（{'；'.join(notes)}）" if notes else ""))
