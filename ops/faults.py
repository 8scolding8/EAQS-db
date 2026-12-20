"""故障码和「要不要找人」的判断（第二版计划第十节）。

故障码表只有一份：ops/errors.toml。作业（ops/job.py）、诊断（ops/diagnose.py）、健康检查（ops/health.py）
都用这里的函数判断，所以三处对同一件事说的是同一个码、同一个结论。

一条判断（Finding）有四个级别：human（找人，EAQS HUMAN）、next（照做一条命令，EAQS NEXT）、
warn（提醒，作业照常结束，写进当日结论）、info（只记下）。第一次出现时的级别见 errors.toml 的 first；
下面这些情况会升级成 human（与 errors.toml 的 escalate 一致，改一处要改另一处和测试）：

- E111 额度用完：同一张表在前一个交易日的晚档里也额度用完（只在晚档判：额度停用一般持续 24 小时，
  当晚补档、次日晨档必然还停着，不算第二次）。
- E110、E120、E121 限流、网络、服务端（表因此没取成）：同一张表连续 3 次作业都失败
  （只数真去更新了的作业；晚档、补档、次日晨档都失败，就是「过了次日晨档仍失败」）。
- E131 完整性保护：同一张表连续 2 次作业都触发。
- E140 迟到：只在晚档判。前一个交易日晚档记下的「应截至」日期，今天晚档还没到。
- E150 修订：一次更新里同一张表改的格数或撤的行数到了 REVISION_LIMITS。
- E300 写锁：作业等了 60 分钟还被占（作业里判）；健康检查看到占锁的进程已跑过 60 分钟。
- E520 定时器：连续漏了 2 次以上作业；漏 1 次只提醒。

整张表迟到或没取成时，校验会因为末尾缺的交易日一并判「失败」。这部分算在迟到（E140）或取数失败的码里，
按它们的规则找人，不另报 E200（check_problems；我定，依据计划第十节 E140「23:00 补档、次日晨档再取」）。
校验结果本身不改，看板照样显示；中间缺天、主键重复、取值越界等照常是 E200。
"""
from collections import Counter
from dataclasses import dataclass, field
import datetime as dt
from functools import lru_cache
import json
from pathlib import Path
import re
import tomllib

TABLE = Path(__file__).with_name("errors.toml")
RANK = {"info": 0, "warn": 1, "next": 2, "human": 3}
LEVEL_WORD = {"human": "找人", "next": "照做", "warn": "提醒", "info": "记下"}
# E150 的阈值（我定）：一次更新里同一张表改了这么多格，或撤了这么多行，就找人看。
# 依据：12-17 真实晚档（157 张表）改格最多的是外汇日线 614 格、指数日线 230 格，撤行合计 39 行；阈值取约 8 倍。
REVISION_LIMITS = dict(changed=5000, withdrawn=1000)
TRANSIENT = {"E110", "E120", "E121"}  # 下一次作业多半就好的失败（作业里 10 分钟后整轮再试一次）
SLOT_TIMES = ((8, 30), (20, 0), (23, 0))  # 定时器叫作业的时刻（北京时间）：晨档、晚档、补档
BJ = dt.timezone(dt.timedelta(hours=8))

# 取数失败时 tushare 客户端和采集程序给的原话 → 故障码（按原话里的关键字认）
KIND = {"denied": "E102", "quota": "E111", "minute": "E110", "network": "E120", "error": "E121",
        "disk": "E310", "local": "E900"}
COLUMNS = ("返回列不符", "返回字段重复或行宽不一致")
INTEGRITY = ("偏移返回重复页", "尾行复核", "声明有下一页", "最小窗口仍触顶", "偏移超过", "百万行边界",
             "分段条件未生效", "返回日期越界", "报告期不符")
CALENDAR = ("无法确认最新交易日", "交易日历不完整")
CHECKPOINT = ("检查点与本次取数范围不符", "分片记录签名不符", "分片签名不符", "完成检查点缺少原始分区",
              "检查点分区丢失", "已完成的基线范围不同")
# 校验规则里，整张表还没到最新时会一起判出来的几条（见 behind_only）
BEHIND = ("最新日期不落后", "活跃代码末日")
TRAILING = ("交易日齐全", "有交易日没有数据", "期数连续")


@lru_cache(maxsize=1)
def table():
    """{码: {title, auto, check, fix, escalate, first}}，按码排序。"""
    with TABLE.open("rb") as h:
        data = tomllib.load(h)
    return dict(sorted(data.items()))


def title(code):
    return table()[code]["title"]


@dataclass
class Finding:
    code: str
    level: str                  # human / next / warn / info
    text: str                   # 一句话（最后一行或提醒用）
    evidence: list = field(default_factory=list)  # 证据，给人看的若干行
    tables: list = field(default_factory=list)
    command: str = ""           # level 为 next 时照做的命令（不带启动器），如 "site build"

    def line(self):
        return f"[{self.code} {LEVEL_WORD[self.level]}] {self.text}"


def unit_code(kind, detail):
    """一个取数单位（或一张表）失败的原话 → 故障码；None 表示不是故障（调用总闸）。"""
    detail = detail or ""
    if kind == "budget":
        return None
    if kind in KIND:
        return KIND[kind]
    for words, code in ((COLUMNS, "E130"), (INTEGRITY, "E131"), (CALENDAR, "E121"), (CHECKPOINT, "E301")):
        if any(w in detail for w in words):
            return code
    if "磁盘" in detail:
        return "E310"
    return "E900"


def _load(path, default):
    try:
        return json.loads(path.read_text("utf-8")) if path.is_file() else default
    except (OSError, ValueError):
        return default


def run_failures(root, run):
    """一次运行记录里失败的表 → {表: (码, 原话)}。码为 None 的是没运行（它依赖的表失败了）。
    表的检查点在数据根的 _log/<tag>/<表>.json；整轮停下（磁盘）记在 '*' 下。"""
    out = {}
    tag = run.get("tag") or ""
    if not re.fullmatch(r"updates/[0-9]+|backfill", tag):
        return out
    for api in run.get("fails") or []:
        cp = _load(root / "_log" / tag / f"{api}.json", {})
        units = [u for u in (cp.get("units") or {}).values() if u.get("state") == "failed"]
        found = [(unit_code(u.get("kind"), u.get("detail")), u.get("detail") or "") for u in units]
        if not found and cp.get("state") == "failed":
            # 取数之前就失败了（例如缺目录），或者程序出了没预料的异常（原话只有异常类型名）
            found = [(unit_code(None, cp.get("detail")), cp.get("detail") or "")]
        found = [(c, d) for c, d in found if c]
        if not found:
            out[api] = (None, "依赖的表失败，本轮没运行" if not cp else (cp.get("detail") or ""))
            continue
        found.sort(key=lambda x: (-RANK[table()[x[0]]["first"]], x[0]))
        out[api] = found[0]
    detail = run.get("detail") or ""
    if run.get("state") == "paused" and "磁盘" in detail:
        out["*"] = ("E310", detail)
    return out


def behind_only(issue, last, details):
    """这条校验问题是不是只因为整张表还没到最新：最新日期落后、活跃代码末日落后，或缺的交易日（期）
    全在库里截至日 last 之后。合并过的摘要（period 写成「甲 至 乙」）逐条看明细（check-details.json）。
    「取数记录有行，盘上缺失」不算：那是盘上的数丢了。"""
    rule = issue.get("rule")
    if rule in BEHIND:
        return True
    if rule not in TRAILING or not last or "盘上缺失" in (issue.get("reason") or ""):
        return False
    period = str(issue.get("period") or "")
    if " 至 " in period:
        entries = [i for i in details.get(rule) or [] if i.get("level") != "OK"]
        return bool(entries) and all(" 至 " not in str(i.get("period")) and behind_only(i, last, {}) for i in entries)
    periods = [p for p in period.split(",") if p]
    if not periods:
        return False
    if rule == "期数连续":
        from eaqs_db.periods import period_key
        try:
            mark = period_key(last, issue.get("field") or "")
        except (ValueError, IndexError):
            return False
        return all(p > mark for p in periods)
    return all(len(p) == 8 and p.isdigit() and p > last for p in periods)


def check_problems(root):
    """最近一次校验（_log/checks.json）里的问题：迟到（E140）、失败（E200）、提醒（E200）、来源为空（E141）。
    迟到的表带「应截至」（校验算的期望日期）和「库里截至」。
    迟到的表，校验里只因为「整张表还没到最新」判的失败或提醒（末尾缺的交易日等，见 behind_only）
    算在迟到里（取数失败的表算在取数失败的码里），不另报 E200：按计划第十节，迟到等补档、次日晨档再取，
    超过发布滞后再加 1 个交易日才找人。校验结果本身不改，看板照样显示失败；其余问题照常报 E200。"""
    checks = _load(root / "_log/checks.json", {})
    details = None
    entries = {t.get("api"): t for t in (_load(root / "_status/status.json", {}).get("tables") or [])}
    late, fails, warns, empty = {}, {}, {}, {}
    for api, ck in checks.items():
        bad = [i for i in ck.get("issues") or [] if i.get("level") != "OK"]
        kept = bad
        if "最新日期不落后" in {i.get("rule") for i in bad}:
            issue = next(i for i in bad if i.get("rule") == "最新日期不落后")
            late[api] = dict(due=ck.get("expected_last") or issue.get("period"),
                             last=(entries.get(api) or {}).get("last_date"), reason=issue.get("reason", ""))
            if details is None:
                details = _load(root / "_log/check-details.json", {})
            kept = [i for i in bad if not behind_only(i, late[api]["last"], details.get(api) or {})]
        reason = ck.get("reason", "") if len(kept) == len(bad) else "，".join(dict.fromkeys(i.get("reason", "") for i in kept))
        if ck.get("level") == "FAIL" and len(kept) == len(bad) or any(i.get("level") == "FAIL" for i in kept):
            fails[api] = reason
        elif {i.get("rule") for i in kept} - {"最新日期不落后", "请求过但为空"}:
            warns[api] = reason
        if ck.get("empty_units"):
            empty[api] = ck["empty_units"]
    return late, fails, warns, empty


def revision_problems(root, runs):
    """这几次更新里改动超过阈值的表（E150）→ {表: {changed, withdrawn}}。读每次运行的更新报告。"""
    from eaqs_db.overview import update_report
    out = {}
    for run in runs:
        try:
            report = update_report(root, run)
        except ValueError:
            continue
        for api, t in (report.get("tables") or {}).items():
            got = out.setdefault(api, dict(changed=0, withdrawn=0))
            got["changed"] += int(t.get("changed") or 0)
            got["withdrawn"] += int(t.get("withdrawn") or 0)
    return {k: v for k, v in out.items()
            if v["changed"] >= REVISION_LIMITS["changed"] or v["withdrawn"] >= REVISION_LIMITS["withdrawn"]}


def call_summary(root, since_utc):
    """调用日志（_log/calls/*.jsonl）里 since_utc 之后的调用：{状态: 次数}、{状态: Counter(原话)}、{状态: {接口}}。"""
    counts, messages, apis = Counter(), {}, {}
    folder = root / "_log/calls"
    day = since_utc[:10].replace("-", "")
    for f in sorted(folder.glob("*.jsonl")) if folder.is_dir() else []:
        if f.stem < day:
            continue
        for text in f.read_text("utf-8").splitlines():
            try:
                rec = json.loads(text)
            except ValueError:
                continue
            if rec.get("utc", "") < since_utc:
                continue
            state = rec.get("status")
            counts[state] += 1
            if state != "ok":
                messages.setdefault(state, Counter())[rec.get("msg") or ""] += 1
                apis.setdefault(state, set()).add(rec.get("api"))
    return counts, messages, apis


# ---------------------------------------------------------------- 作业记录和升级

def history(root):
    """作业记录（_log/jobs.jsonl），按时间先后。"""
    f = root / "_log/jobs.jsonl"
    out = []
    if f.is_file():
        for text in f.read_text("utf-8").splitlines():
            try:
                out.append(json.loads(text))
            except ValueError:
                continue
    return out


def escalated(code, api, current, past):
    """current 这次作业里 api 的 code 要不要升级成找人。past 是更早的作业记录（按时间先后）。"""
    tried = [r for r in past if r.get("attempted")]
    had = lambda r, codes: bool(set((r.get("problems") or {}).get(api) or []) & set(codes))
    if code == "E111":
        # 额度停用一般持续 24 小时，晚档撞上后当晚补档、次日晨档必然还停着，所以只比较交易日的晚档
        if current.get("slot") != "evening":
            return False
        evenings = [r for r in tried if r.get("slot") == "evening" and r.get("trading")
                    and r.get("date", "") < current["date"]]
        return bool(evenings) and had(evenings[-1], {"E111"})
    if code in TRANSIENT:
        last = tried[-2:]
        return len(last) == 2 and all(had(r, TRANSIENT) for r in last)
    if code == "E131":
        return bool(tried) and had(tried[-1], {"E131"})
    if code == "E140":
        if current.get("slot") != "evening":
            return False
        evenings = [r for r in tried if r.get("slot") == "evening" and r.get("date", "") < current["date"]]
        if not evenings:
            return False
        due = ((evenings[-1].get("late") or {}).get(api) or {}).get("due")
        last = ((current.get("late") or {}).get(api) or {}).get("last")
        return bool(due) and (not last or last < due)
    return False


def judge(problems, late, fails, warns, revisions, current, past):
    """一次作业（或诊断时最近一次更新）的问题 → Finding 列表（同码同级的表合在一条里）。
    problems: {表: (码, 原话)}（取数失败）；late/fails/warns：校验里的迟到、失败、提醒；revisions：E150。"""
    groups = {}

    def add(code, level, api, detail):
        key = (code, level)
        g = groups.setdefault(key, dict(tables=[], details=[]))
        if api not in g["tables"]:
            g["tables"].append(api)
            g["details"].append(detail)

    for api, (code, detail) in sorted(problems.items()):
        if code is None:
            continue
        level = table()[code]["first"]
        if code in TRANSIENT:
            level = "warn"  # 表没取成：先提醒，下一档再取
        if level != "human" and escalated(code, api, current, past):
            level = "human"
        add(code, level, api, detail)
    for api, info in sorted(late.items()):
        if api in problems:
            continue  # 已经按取数失败报了
        level = "human" if escalated("E140", api, current, past) else "warn"
        add("E140", level, api, f"库里截至 {info.get('last') or '—'}，按发布规律应截至 {info.get('due') or '—'}")
    for api, reason in sorted(fails.items()):
        add("E200", "human", api, reason)
    for api, reason in sorted(warns.items()):
        add("E200", "warn", api, reason)
    for api, n in sorted(revisions.items()):
        add("E150", "human", api, f"改了 {n['changed']} 格、撤了 {n['withdrawn']} 行")
    out = []
    for (code, level), g in groups.items():
        names = g["tables"]
        shown = ["整轮（确认交易日或开始更新时）" if t == "*" else t for t in names]
        head = "、".join(shown[:5]) + (f" 等 {len(names)} 张表" if len(names) > 5 else "")
        what = {"E140": "迟到", "E200": "校验失败" if level == "human" else "校验提醒", "E150": "改动超过阈值"}.get(
            code, title(code))
        first = g["details"][0]
        text = f"{head}：{what}" + (f"（{first[:120]}）" if first and code not in ("E140",) else "")
        if code == "E140" and level == "human":
            text = f"{head}：迟到超过发布滞后再加 1 个交易日（{first}）"
        evidence = [f"{t}：{d[:300]}" for t, d in zip(shown, g["details"])]
        out.append(Finding(code, level, text, evidence, [t for t in names if t != "*"]))
    return sorted(out, key=lambda f: (-RANK[f.level], f.code))


# ---------------------------------------------------------------- 环境（写锁、上次没完成、磁盘、来源纯度、看板）

def lock_holder(root):
    """写锁的占用者：(是否被占, {pid, 已运行秒数} 或 None)。不改锁。
    Windows 上锁住的是文件的第 1 个字节，所以从第 2 个字节读占用者写下的身份（JSON 的头一个字符必是「{」）。"""
    from eaqs_db.files import Lock
    try:
        with Lock(root, timeout=0):
            return False, None
    except RuntimeError:
        pass
    who = None
    try:
        with (root / "_log/writer.lock").open("rb") as h:
            h.seek(1)
            who = json.loads("{" + h.read().decode("utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        who = None
    if who and isinstance(who.get("pid"), int):
        import psutil
        try:
            started = psutil.Process(who["pid"]).create_time()
            who = dict(pid=who["pid"], secs=max(0, round(dt.datetime.now().timestamp() - started)))
        except (psutil.Error, OSError):
            who = dict(pid=who["pid"], secs=None)
    return True, who


def site_fresh(root):
    """看板的站点数据是不是按最近一次更新和校验生成的：(是否新, 说明)。"""
    index = _load(root / "_site/index.json", None)
    status = _load(root / "_status/status.json", {})
    if index is None:
        return False, "还没有生成站点数据（_site/index.json）"
    summary = index.get("summary") or {}
    want_update = (status.get("last_update") or {}).get("utc")
    want_check = (status.get("last_check") or {}).get("utc")
    got_update = (summary.get("last_update") or {}).get("utc")
    got_check = (summary.get("last_check") or {}).get("utc")
    if (want_update, want_check) != (got_update, got_check):
        return False, f"站点数据是按 {got_update or '—'} 的更新生成的，库里最近一次更新是 {want_update or '—'}"
    return True, f"站点数据与最近一次更新（{want_update or '—'}）一致"


def environment(root, now=None):
    """不看具体某次更新、只看现状的几项：依赖、写锁、上次没完成、磁盘、来源纯度、看板。返回 Finding 列表。"""
    from eaqs_db import paths
    from eaqs_db.files import disk
    from eaqs_db.overview import last_check
    from .setup import problems
    out = []
    bad = problems()  # 作业停在 E400 以后照做了 setup，这里看现状，不沿用作业当时的结论
    if bad:
        out.append(Finding("E400", "next", f"Python 或依赖与 requirements.lock 不符：{'；'.join(bad[:3])}",
                           command="setup"))
    busy, who = lock_holder(root)
    if busy:
        secs = (who or {}).get("secs")
        pid = (who or {}).get("pid")
        text = f"写锁被占：进程 {pid or '—'}" + (f"，已运行 {secs // 60} 分钟" if secs is not None else "")
        level = "human" if secs is not None and secs >= 3600 else "info"
        out.append(Finding("E300", level, text + ("（超过 1 小时）" if level == "human" else "（更新正在跑，等它结束）")))
    else:
        pending = _load(root / "_log/pending-update.json", {})
        progress = _load(root / "_log/progress.json", {})
        if pending.get("request") and not pending.get("ended"):  # 跑完了、只是有表没取成的不算（那些表的码由作业报）
            req = pending["request"]
            out.append(Finding("E301", "next", f"上次更新没有完成（截至 {req.get('end')}），再跑一次会从检查点接着做",
                               command="update --morning" if req.get("morning") else "update"))
        if progress.get("state") == "running":
            out.append(Finding("E301", "human", "上次全量或分批下载中途停了，是否续跑请负责人决定"))
    free = disk(root)
    if free < paths.stop_bytes():
        out.append(Finding("E310", "human", f"数据根所在磁盘只剩 {free / 1e9:.1f} GB，低于 {paths.stop_gb():g} GB 停线"))
    purity = last_check(root).get("purity")
    if purity and (purity.get("tushare_foreign_rows") or purity.get("foreign_rows") or purity.get("unregistered")
                   or purity.get("stray")):
        out.append(Finding("E205", "human", f"来源不纯：tushare 数据集混入其他来源的行 {purity.get('tushare_foreign_rows')} 行，"
                                            f"没登记的目录 {len(purity.get('unregistered') or [])} 个"))
    fresh, why = site_fresh(root)
    if not fresh:
        out.append(Finding("E500", "next", f"看板没刷新：{why}", command="site build"))
    return out


def cadence(records, now):
    """定时器有没有按时叫作业（E520）：数上次作业之后、到现在（留 30 分钟余量）之间该叫而没叫的次数。
    只在有作业记录时判（从没跑过定时作业的机器不判）。返回 Finding 或 None。"""
    if not records:
        return None
    last = max(dt.datetime.fromisoformat(r["started"]) for r in records if r.get("started"))
    now = now.astimezone(BJ)
    missed = []
    day = last.date()
    while day <= now.date():
        for h, m in SLOT_TIMES:
            t = dt.datetime(day.year, day.month, day.day, h, m, tzinfo=BJ)
            if last + dt.timedelta(minutes=5) < t <= now - dt.timedelta(minutes=30):
                missed.append(t)
        day += dt.timedelta(days=1)
    if not missed:
        return None
    hours = (now - last).total_seconds() / 3600
    level = "human" if len(missed) >= 2 else "warn"
    return Finding("E520", level, f"定时作业漏了 {len(missed)} 次：上次作业是 {hours:.0f} 小时前"
                                  f"（{last:%m-%d %H:%M} 北京时间）", [f"该叫没叫：{t:%m-%d %H:%M}" for t in missed[:10]])


def ending(findings, ok_text):
    """→ (退出码, 最后一行)。找人优先，其次照做；都没有就是 OK（带提醒条数）。"""
    from .protocol import HUMAN, NEXT, OK, launcher
    humans = [f for f in findings if f.level == "human"]
    if humans:
        f = humans[0]
        more = f"；另有 {len(humans) - 1} 条要人处理（eaqs diagnose 看全部）" if len(humans) > 1 else ""
        return HUMAN, f"EAQS HUMAN: {f.code} {f.text}{more}"
    nexts = [f for f in findings if f.level == "next"]
    if nexts:
        return NEXT, f"EAQS NEXT: {launcher()} {nexts[0].command}"
    warns = [f for f in findings if f.level == "warn"]
    return OK, f"EAQS OK {ok_text}" + (f"（提醒 {len(warns)} 条：{'、'.join(sorted({f.code for f in warns}))}）" if warns else "")
