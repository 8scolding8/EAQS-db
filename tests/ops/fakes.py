"""运维测试用的假 tushare 和模拟时钟（不联网，不碰真令牌）。

- SimClock：北京时间的模拟时钟。替换采集程序取「现在」的几处（调用日志、检查点、运行记录里的 UTC 时间，
  限流和额度的计时，客户端的等待），两周的定时作业几十秒跑完，结果不随真实日期变。
- FakeTushare：替换 requests.Session，只认 tushare 的接口地址；按请求的字段返回四张表的合成数据：
  交易日历（trade_cal）、A股日线（daily）、Shibor 利率（shibor）、融资融券交易明细（margin_detail）。
  每张表按「几点出数」决定那一刻有没有：日线当天 15:30，Shibor 当天 11:30，融资融券次日 08:00，交易日历一直有。
  可以注入故障：network 网络不通、http500、server 服务端报错、denied 没有权限、quota 每天额度用完、
  minute 每分钟限流、extra_column 多一列、more_empty 声明有下一页却给空页；
  revised 让来源改掉某天的历史数据；release 让某天的数晚出。
- World：一次测试的环境（数据根、时钟、假来源、补丁），从 template() 建好的起点库复制一份开始。
  起点库用真的采集程序建：backfill 2026-12-14 至 12-18，再做一次 12-18 的晚档更新，最后生成站点数据。
令牌是每次运行现生成的随机串，只放在环境变量 TUSHARE_TOKEN 里；令牌文件的位置换成「没有」。
"""
import contextlib
import datetime as dt
from functools import lru_cache
import importlib
import io
import json
import os
from pathlib import Path
import secrets
import shutil
import tempfile
import threading
import time as real_time
from types import SimpleNamespace
from unittest import mock

import requests

BJ = dt.timezone(dt.timedelta(hours=8))
UTC = dt.timezone.utc
TABLES = ("trade_cal", "daily", "shibor", "margin_detail")
CODES = ("600000.SH", "000001.SZ", "830799.BJ")
HOLIDAYS = {"20270101"}
FIRST = dt.date(2026, 10, 1)   # 假来源交易日历的头一天（够 latest_session 往回看 40 天）
LAST = dt.date(2027, 12, 31)
URL = "https://api.tushare.pro"
SEED_START, SEED_END = "20261214", "20261218"
SEEDED_AT = (2026, 12, 19, 9, 0)  # 起点库建好的时刻（北京时间，周六上午：18 日的融资融券也已出）
CLOCKED = ("eaqs_db.client", "eaqs_db.checks", "eaqs_db.ingest", "eaqs_db.overview", "eaqs_db.stage",
           "eaqs_db.runner", "eaqs_db.store", "eaqs_db.failover", "eaqs_db.dashboard")
MESSAGES = {  # tushare 的原话样式（按 eaqs_db.client.classify 归类）
    "server": (50101, "服务器内部错误，请稍后重试"),
    "denied": (40203, "抱歉，您没有访问该接口的权限"),
    "quota": (40203, "抱歉，您每天最多访问该接口2000次"),
    "minute": (40203, "抱歉，您每分钟最多访问该接口500次"),
}


def bj(y, m, d, hh=0, mm=0, ss=0):
    return dt.datetime(y, m, d, hh, mm, ss, tzinfo=BJ)


def fmt(day):
    return day.strftime("%Y%m%d")


def parse_day(text):
    return dt.date(int(text[:4]), int(text[4:6]), int(text[6:8]))


def is_open(day):
    return day.weekday() < 5 and fmt(day) not in HOLIDAYS


def prev_open(day):
    d = day - dt.timedelta(days=1)
    while not is_open(d):
        d -= dt.timedelta(days=1)
    return d


def open_days(lo, hi):
    out, d = [], max(lo, FIRST)
    while d <= min(hi, LAST):
        if is_open(d):
            out.append(d)
        d += dt.timedelta(days=1)
    return out


# ---------------------------------------------------------------- 合成数据（只取决于代码和日期）

def price(i, day):
    k = day.toordinal()
    return round((10.0 + 5 * i) * (1 + ((k * 7 + i * 3) % 11 - 5) / 500), 2)


def daily_row(i, day, factor):
    close, pre = round(price(i, day) * factor, 2), price(i, prev_open(day))
    op = round((close + pre) / 2, 2)
    vol = float(10000 + 100 * i + day.toordinal() % 50)
    return dict(ts_code=CODES[i], trade_date=fmt(day), open=op, high=round(max(op, close, pre) + 0.05, 2),
                low=round(min(op, close, pre) - 0.05, 2), close=close, pre_close=pre, change=round(close - pre, 2),
                pct_chg=round((close - pre) / pre * 100, 4), vol=vol, amount=round(vol * close / 10, 3),
                ah_vol=0.0, ah_amount=0.0)


def margin_row(i, day, factor):
    k = day.toordinal()
    rzye = round((1e8 + 1e6 * i + 1000 * (k % 97)) * factor, 2)
    rqye = round(2e6 + 1000 * (k % 31), 2)
    return dict(trade_date=fmt(day), ts_code=CODES[i], name=f"股票{i + 1}", rzye=rzye, rqye=rqye,
                rzmre=round(5e6 + 100 * (k % 53), 2), rqyl=float(10000 + k % 17), rzche=round(4e6 + 100 * (k % 41), 2),
                rqchl=float(500 + k % 13), rqmcl=float(600 + k % 19), rzrqye=round(rzye + rqye, 2))


def shibor_row(day, factor):
    base = 1.30 + (day.toordinal() % 9) * 0.01
    row = {"date": fmt(day)}
    for j, tenor in enumerate(("on", "1w", "2w", "1m", "3m", "6m", "9m", "1y")):
        row[tenor] = round((base + 0.05 * j) * factor, 4)
    return row


# ---------------------------------------------------------------- 模拟时钟

class SimClock:
    def __init__(self, start):
        self.t = start.timestamp()
        self.mu = threading.Lock()

    def now_bj(self):
        with self.mu:
            return dt.datetime.fromtimestamp(self.t, BJ)

    def utc(self):
        with self.mu:
            return dt.datetime.fromtimestamp(self.t, UTC).isoformat(timespec="milliseconds")

    def time(self):
        with self.mu:
            return self.t

    monotonic = time

    def sleep(self, seconds):
        with self.mu:
            self.t += max(0.0, float(seconds))
        real_time.sleep(0.0005)  # 让出时间片：采集程序的线程等别的线程时会反复小睡

    def advance(self, seconds):
        with self.mu:
            self.t += seconds

    def set(self, moment):
        """拨到 moment（只往前拨）。"""
        with self.mu:
            self.t = max(self.t, moment.timestamp())

    def patches(self, stack):
        import eaqs_db.client as client
        stack.enter_context(mock.patch.object(client, "time", SimpleNamespace(
            time=self.time, monotonic=self.monotonic, sleep=self.sleep)))
        for name in CLOCKED:
            module = importlib.import_module(name)
            if hasattr(module, "utc"):
                stack.enter_context(mock.patch.object(module, "utc", self.utc))


# ---------------------------------------------------------------- 假 tushare

class FakeResponse:
    def __init__(self, status, content):
        self.status_code, self.content = status, content

    def json(self):
        return json.loads(self.content)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeSession:
    def __init__(self, fake):
        self.fake, self.trust_env = fake, True

    def post(self, url, json=None, **kw):
        return self.fake.post(url, json)

    def close(self):
        pass


class FakeTushare:
    def __init__(self, clock):
        self.clock = clock
        self.release = {}   # (表, 日期) → 出数时刻（北京时间），覆盖默认规律
        self.revised = {}   # (表, 日期) → 倍数：来源改了这天的历史数据
        self.faults = []
        self.calls = []     # [(北京时间, 表, 参数)]
        self.mu = threading.Lock()

    # 故障注入 ---------------------------------------------------
    def inject(self, api, kind, *, times=None, since=None, until=None, day=None):
        """times：命中几次后失效（None 为不限）；since、until：北京时间的起止；day：只对涉及这一天的请求生效。"""
        rule = dict(api=api, kind=kind, times=times, since=since, until=until, day=day, hits=0)
        self.faults.append(rule)
        return rule

    def match(self, api, params):
        now = self.clock.now_bj()
        days = {fmt(d) for d in self.days(params)} if api != "trade_cal" else set()
        for rule in self.faults:
            if rule["api"] != api or rule["times"] == 0:
                continue
            if rule["since"] and now < rule["since"] or rule["until"] and now >= rule["until"]:
                continue
            if rule["day"] and rule["day"] not in days:
                continue
            if rule["kind"] == "more_empty" and params.get("offset"):
                return rule  # 翻页的那一次不算次数
            rule["hits"] += 1
            if rule["times"] is not None:
                rule["times"] -= 1
            return rule
        return None

    # 数据 -------------------------------------------------------
    def default_release(self, api, day):
        d = parse_day(day)
        if api == "daily":
            return bj(d.year, d.month, d.day, 15, 30)
        if api == "shibor":
            return bj(d.year, d.month, d.day, 11, 30)
        if api == "margin_detail":
            n = d + dt.timedelta(days=1)
            return bj(n.year, n.month, n.day, 8, 0)
        return None

    def out(self, api, day):
        when = self.release.get((api, day)) or self.default_release(api, day)
        return when is None or self.clock.now_bj() >= when

    @staticmethod
    def days(params):
        if params.get("trade_date"):
            d = parse_day(params["trade_date"])
            return [d] if is_open(d) else []
        if params.get("start_date") and params.get("end_date"):
            return open_days(parse_day(params["start_date"]), parse_day(params["end_date"]))
        return []

    def rows(self, api, params):
        if api == "trade_cal":
            exchange = params.get("exchange") or "SSE"
            lo, hi = parse_day(params["start_date"]), parse_day(params["end_date"])
            out, d = [], max(lo, FIRST)
            while d <= min(hi, LAST):
                out.append(dict(exchange=exchange, cal_date=fmt(d), is_open=int(is_open(d)), pretrade_date=fmt(prev_open(d))))
                d += dt.timedelta(days=1)
            return out[::-1]  # tushare 按日期倒序给
        out = []
        for d in self.days(params):
            day = fmt(d)
            if not self.out(api, day):
                continue
            factor = self.revised.get((api, day), 1.0)
            if api == "daily":
                out += [daily_row(i, d, factor) for i in range(len(CODES))]
            elif api == "margin_detail":
                out += [margin_row(i, d, factor) for i in range(len(CODES))]
            elif api == "shibor":
                out.append(shibor_row(d, factor))
            else:
                raise AssertionError(f"假来源没有这张表：{api}")
        return out

    # 接口 -------------------------------------------------------
    def post(self, url, body):
        if url != URL:
            raise AssertionError(f"测试里只许连假的 tushare：{url}")
        api, params = body["api_name"], dict(body.get("params") or {})
        fields = body["fields"].split(",")
        self.clock.advance(0.05)
        with self.mu:
            self.calls.append((self.clock.now_bj(), api, params))
            rule = self.match(api, params)
        kind = rule["kind"] if rule else None
        if kind == "network":
            raise requests.ConnectionError("假来源：网络不通")
        if kind == "http500":
            return FakeResponse(500, b"")
        if kind in MESSAGES:
            code, msg = MESSAGES[kind]
            return FakeResponse(200, json.dumps(dict(code=code, msg=msg, data=None), ensure_ascii=False).encode())
        rows = self.rows(api, params)
        offset = int(params.get("offset") or 0)
        limit = int(params.get("limit") or 10 ** 9)
        page = rows[offset:offset + limit]
        names, items, more = list(fields), [[r.get(f) for f in fields] for r in page], False
        if kind == "extra_column":
            names, items = names + ["surprise"], [x + [1] for x in items]
        if kind == "more_empty":
            more, items = True, ([] if offset else items)
        data = dict(fields=names, items=items, has_more=more)
        return FakeResponse(200, json.dumps(dict(code=0, msg="", data=data), ensure_ascii=False).encode())


# ---------------------------------------------------------------- 一次测试的环境

def quiet(fn, *args, **kw):
    """调用并收起输出：→ (返回值, 输出文字)。"""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        value = fn(*args, **kw)
    return value, buf.getvalue()


class World:
    """with World(root) as w: …  数据根 root（已有起点库或空目录）、模拟时钟、假 tushare、补丁。"""

    def __init__(self, root, start=None, stop_gb="0.001"):
        self.root = Path(root)
        self.clock = SimClock(start or bj(*SEEDED_AT))
        self.fake = FakeTushare(self.clock)
        self.stop_gb = stop_gb
        self.stack = None

    def __enter__(self):
        from eaqs_db import paths
        self.stack = contextlib.ExitStack()
        env = {"EAQS_DB_DIR": str(self.root), "TUSHARE_TOKEN": secrets.token_hex(20), "EAQS_STOP_GB": self.stop_gb}
        self.stack.enter_context(mock.patch.dict(os.environ, env))
        self.stack.enter_context(mock.patch.object(paths, "token_file", lambda: None))
        self.stack.enter_context(mock.patch("requests.Session", lambda: FakeSession(self.fake)))
        self.stack.enter_context(mock.patch("requests.api.request", side_effect=AssertionError("测试里不许真联网")))
        # 只为提速：临时目录里的测试库不用逐个文件强制落盘（Windows 上每次作业要写几百个小文件）
        self.stack.enter_context(mock.patch("os.fsync", lambda fd: None))
        self.clock.patches(self.stack)
        return self

    def __exit__(self, *exc):
        self.stack.close()
        return False

    def at(self, *when):
        self.clock.set(bj(*when))
        return self

    # 命令 -------------------------------------------------------
    def job(self, slot, *when, lock_wait=60, retry_wait=600):
        """在北京时间 when 跑一次定时作业 → SimpleNamespace(code, text, last, today)。"""
        from ops import job
        if when:
            self.at(*when)
        buf = io.StringIO()
        code = job.run(slot, now=self.clock.now_bj(), clock=self.clock.now_bj, sleep=self.clock.sleep,
                       lock_wait=lock_wait, retry_wait=retry_wait, out=buf)
        text = buf.getvalue()
        today = self.root / "_status/today.txt"
        return SimpleNamespace(code=code, text=text, last=text.strip().splitlines()[-1],
                               today=today.read_text("utf-8") if today.is_file() else "")

    def command(self, module, *args):
        """ops 下的命令（health、diagnose、doctor、verify …）→ SimpleNamespace(code, text, last)。"""
        mod = importlib.import_module("ops." + module)
        kw = {"now": self.clock.now_bj()} if module in ("health", "diagnose") else {}
        code, text = quiet(mod.main, list(args), **kw)
        return SimpleNamespace(code=code, text=text, last=text.strip().splitlines()[-1] if text.strip() else "")

    def engine(self, *args):
        """采集程序的 update、backfill（同一进程，用模拟时钟）→ 运行记录。"""
        from eaqs_db.__main__ import collect, parse
        a = parse(list(args))
        run, _ = quiet(collect, self.root, a, now=self.clock.now_bj())
        return run

    def jobs(self):
        f = self.root / "_log/jobs.jsonl"
        return [json.loads(x) for x in f.read_text("utf-8").splitlines()] if f.is_file() else []


def build_template(root):
    """起点库：四张表，2026-12-14 至 12-18 的数据，12-18 的晚档更新，站点数据。"""
    root.mkdir(parents=True, exist_ok=True)
    with World(root) as w:
        w.at(*SEEDED_AT)
        run = w.engine("backfill", "--apis", ",".join(TABLES), "--start", SEED_START, "--end", SEED_END)
        if run["state"] != "done":
            raise AssertionError(f"起点库 backfill 没成功：{run}")
        run = w.engine("update")
        if run["state"] != "done" or run["end"] != SEED_END:
            raise AssertionError(f"起点库 update 没成功：{run}")
        from eaqs_db.site import build
        quiet(build, root)
    return root


_KEEP = []


@lru_cache(maxsize=1)
def template():
    folder = tempfile.TemporaryDirectory()
    _KEEP.append(folder)  # 进程结束时删
    return build_template(Path(folder.name) / "seed")


def fresh_root(cleanup):
    """复制一份起点库，cleanup 登记删除（addCleanup 或 addClassCleanup）。→ 数据根路径。"""
    folder = tempfile.TemporaryDirectory()
    cleanup(folder.cleanup)
    root = Path(folder.name) / "db"
    shutil.copytree(template(), root)
    return root


def fresh(test):
    """给一个测试复制一份起点库，测试结束删掉。→ 数据根路径。"""
    return fresh_root(test.addCleanup)
