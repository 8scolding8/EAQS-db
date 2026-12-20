"""eaqs job evening|late|morning：定时作业外壳（第二版计划第八节）。

定时器每天按北京时间叫三次：晨档 08:30、晚档 20:00、补档 23:00（eaqs timers install 生成）。
程序自己算北京时间，不看这台机器的时区设置。

一次作业：
  作业锁（开机补跑时三个定时器同时触发，作业一个接一个跑）→ 等数据写锁（最多 60 分钟，E300）
  → 跑前检查（doctor，照它给的 NEXT 最多做 3 轮）→ 今天开不开市
  → 更新：先续上次没完成的更新（E301），再做本档的事：
        晚档  该有的那天（今天）还没有完整的晚档更新就做 update（漏跑的交易日逐日补齐）
        补档  同上；再把晚档时迟到的表取一次（update --apis …）
        晨档  同上（看上一个交易日）；update --morning（隔日发布的表），再把还迟到的表取一次
        休市日（周末、节假日）最近一个交易日还没有完整的晚档更新就补上，别的不做
     网络、服务端、限流失败的表（E120、E121、E110）10 分钟后整轮再试 1 次（检查点会跳过已完成的表）
  → 校验闸门（更新收尾时已重新校验；失败的表数据保留、标红，不回滚、不换源）
  → 看板没按最近一次更新刷新就重建（更新收尾时一般已重建）
  → 写当日结论：数据根里的 _status/today.txt（三行，给 Hermes 推送）、_status/today.json；
     作业记录追加到 _log/jobs.jsonl，详细输出在 _log/jobs/ 下
  → 最后一行和退出码按约定（ops/protocol.py）：EAQS OK（0）、EAQS NEXT（3）、EAQS HUMAN（4）。
什么时候算要找人，见 ops/faults.py 和 ops/errors.toml。

定时作业只更新工作库：数据根是包里自带的一周库 data/ 时不跑（那是公开的展示库）。
"""
import argparse
import contextlib
import datetime as dt
import io
import json
import re
import time
import traceback

from eaqs_db import paths
from . import faults
from .faults import BJ, Finding

SLOTS = {"evening": "晚档", "late": "补档", "morning": "晨档"}
LOCK_WAIT = 3600   # 等作业锁、写锁各最多 60 分钟
RETRY_WAIT = 600   # 网络、服务端、限流失败：10 分钟后整轮再试 1 次
ROUNDS = 3         # 跑前检查给的 NEXT 最多照做 3 轮（第二版计划 9.1 第 3 条）


def now_bj():
    return dt.datetime.now(BJ)


def utc_text(moment):
    return moment.astimezone(dt.timezone.utc).isoformat(timespec="milliseconds")


def job_lock(root, timeout):
    """作业锁（_log/job.lock），与数据写锁（_log/writer.lock）分开：作业里每一步更新还要各自拿数据写锁。"""
    from eaqs_db.files import Lock
    lock = Lock(root, timeout=timeout)
    lock.path = root / "_log" / "job.lock"
    return lock


class Job:
    def __init__(self, slot, root, now, clock, sleep, lock_wait, retry_wait, out):
        self.slot, self.name, self.root, self.now, self.clock = slot, SLOTS[slot], root, now, clock
        self.sleep, self.lock_wait, self.retry_wait, self.out = sleep, lock_wait, retry_wait, out
        self.rec = dict(slot=slot, started=now.isoformat(timespec="seconds"), started_utc=utc_text(now),
                        date=now.strftime("%Y%m%d"), trading=None, attempted=False, steps=[], runs=[],
                        problems={}, late={})
        self.runs = []      # 本次作业新增的运行记录（_log/runs.jsonl 里的 update 行）
        self.failed = {}    # 取数之前就失败的（确认交易日等）：{'*': (码, 原话)}
        self.extra = []     # 其余 Finding（定时器漏叫、看板重建失败等）
        self.sessions = []  # 交易日历（确认今天开不开市时得到的，截至今天）
        folder = root / "_log" / "jobs"
        folder.mkdir(parents=True, exist_ok=True)
        name = f"{self.rec['date']}-{now:%H%M}-{slot}.log"
        self.log = (folder / name).open("a", encoding="utf-8")
        self.log_name = "_log/jobs/" + name  # 相对数据根

    # ------------------------------------------------------------ 输出
    def say(self, level, text):
        line = f"  [{level}] {text}"
        print(line, file=self.out, flush=True)
        self.log.write(line + "\n")
        self.log.flush()

    @contextlib.contextmanager
    def capture(self):
        """步骤里的详细输出（采集程序逐表的行、等写锁的提示）只进作业日志，不上屏。"""
        with contextlib.redirect_stdout(self.log), contextlib.redirect_stderr(self.log):
            try:
                yield
            finally:
                self.log.flush()

    # ------------------------------------------------------------ 步骤
    def wait_lock(self):
        from eaqs_db.files import Lock
        try:
            with self.capture(), Lock(self.root, timeout=self.lock_wait):
                pass
        except RuntimeError:
            _, who = faults.lock_holder(self.root)
            pid = (who or {}).get("pid")
            return Finding("E300", "human", f"写锁被占，等了 {self.lock_wait / 60:g} 分钟还没放（占锁进程 {pid or '—'}）")
        self.say("通过", "写锁空闲")
        return None

    def preflight(self):
        """跑前检查：照 doctor 的最后一行办。通过返回 None，否则返回让作业停下的 Finding。"""
        from . import doctor
        last = ""
        for _ in range(ROUNDS):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                doctor.main([])
            text = buf.getvalue()
            self.log.write(text)
            last = (text.strip().splitlines() or [""])[-1]
            if last.startswith("EAQS OK"):
                self.say("通过", "跑前检查（doctor）")
                return None
            if last.startswith("EAQS NEXT:"):
                command = last[len("EAQS NEXT:"):].strip().split(" ", 1)[-1]
                if command in ("update", "update --morning"):
                    self.say("提醒", "上次更新没有完成，这次从检查点接着做（E301）")
                    return None
                if command in ("manifest", "check"):
                    self.say("照做", f"跑前检查要先做 {command}，作业自己做")
                    self.fix(command)
                    continue
                return Finding("E400" if command.startswith("setup") else "E900", "next",
                               f"跑前检查要先做：{command}", command=command)
            m = re.match(r"EAQS HUMAN: (E\d{3}) (.*)", last)
            if m:
                return Finding(m.group(1), "human", m.group(2))
            return Finding("E900", "human", f"跑前检查没有给出约定的最后一行：{last[:200]}")
        return Finding("E900", "human", f"跑前检查照做 {ROUNDS} 轮仍不通过：{last[:200]}")

    def fix(self, command):
        from eaqs_db.files import Lock
        with self.capture(), Lock(self.root, timeout=self.lock_wait):
            if command == "manifest":
                from eaqs_db.overview import manifest
                manifest(self.root)
            else:
                from eaqs_db.checks import check
                from eaqs_db.overview import status
                check(self.root)
                status(self.root)

    def token(self):
        from eaqs_db.client import read_token
        try:
            with self.capture():
                return read_token(paths.token_file()), None
        except SystemExit as exc:
            return None, Finding("E101", "human", str(exc.code))

    def trading_day(self, token):
        """今天（北京时间）开不开市：库里的交易日历没有今天，就向 tushare 取一次（记在调用日志里）。
        返回 (是否开市, None) 或 (None, (码, 原话))。"""
        from eaqs_db.client import Budget, Failure, TS
        from eaqs_db.schedule import latest_session
        budget = None
        try:
            with self.capture():
                budget = Budget(self.root / "_log/quota.sqlite")
                client = TS(token, self.root / "_log/calls", budget, "job")
                probe = self.now.replace(hour=16, minute=0, second=0, microsecond=0)
                latest = latest_session(self.root, client, False, probe)
                self.sessions = sorted(getattr(client, "update_calendar", None) or [])
        except Failure as exc:
            return None, (faults.unit_code(exc.kind, str(exc)), str(exc))
        finally:
            if budget is not None:
                budget.close()
        return latest == self.rec["date"], None

    def runs_file(self):
        f = self.root / "_log/runs.jsonl"
        return f.read_text("utf-8").splitlines() if f.is_file() else []

    def update(self, args, label):
        """跑一次 update（同一进程里，便于传模拟时钟）。返回取数之前就失败的 (码, 原话) 或 None。"""
        from eaqs_db.__main__ import collect, parse
        from eaqs_db.client import Failure
        self.rec["attempted"] = True
        before = len(self.runs_file())
        began = time.monotonic()
        problem = None
        try:
            with self.capture():
                a = parse(["update", "--lock-timeout", str(self.lock_wait), *args])
                collect(self.root, a, now=self.clock())
        except RuntimeError as exc:
            problem = ("E300", f"写锁被占，等了 {self.lock_wait / 60:g} 分钟") if "写锁" in str(exc) else \
                ("E900", f"{type(exc).__name__}: {exc}")
        except Failure as exc:
            problem = (faults.unit_code(exc.kind, str(exc)), str(exc))
        except SystemExit as exc:
            text = str(exc.code) if exc.code not in (None, 0, 1, 2) else "update 提前退出（参数不对，见作业日志）"
            problem = ("E101" if "token" in text else "E900", text)
        except Exception as exc:  # 程序没预料的异常：记下，作业照样写结论
            self.log.write(traceback.format_exc())
            problem = ("E900", f"{type(exc).__name__}: {exc}"[:300])
        new = [json.loads(x) for x in self.runs_file()[before:] if x.strip()]
        new = [r for r in new if r.get("command") == "update"]
        self.runs.extend(new)
        self.rec["runs"].extend(r.get("tag") for r in new)
        step = dict(step=label, args=" ".join(args), secs=round(time.monotonic() - began, 1),
                    calls=sum(r.get("calls") or 0 for r in new), days=[r.get("end") for r in new],
                    state=(new[-1].get("state") if new else "没有运行"), fails=(new[-1].get("fails") if new else []))
        if problem:
            step["problem"] = list(problem)
        self.rec["steps"].append(step)
        shown = (f"{label}：{step['state']}" + (f"，截至 {step['days'][-1]}" if step["days"] else "")
                 + f"，调用 {step['calls']} 次，用时 {step['secs']:.0f} 秒")
        if step["fails"]:
            shown += f"；失败 {len(step['fails'])} 张：{'、'.join(step['fails'][:5])}"
        if problem:
            shown += f"；{problem[0]} {problem[1][:120]}"
        self.say("更新", shown)
        return problem

    def pending(self):
        """上次更新没完成（_log/pending-update.json 还在）：照原请求拼出参数，再跑时同一请求会沿用原来的检查点，
        做完的表跳过。没有就返回 None。"""
        from eaqs_db.files import load
        req = (load(self.root / "_log/pending-update.json", {}) or {}).get("request")
        if not req:
            return None
        args = ["--apis", ",".join(req["apis"]), "--end", req["end"]]
        if req.get("start"):
            args += ["--start", req["start"]]
        if req.get("morning"):
            args.append("--morning")
        if req.get("force"):
            args += ["--force-snapshots", ",".join(req["force"])]
        if req.get("weekly_days") not in (None, 60):
            args += ["--weekly-days", str(req["weekly_days"])]
        return args, f"续上没完成的更新（截至 {req['end']}）", req

    def current(self):
        """本次作业结束时仍然失败的表：同一个请求（tag）只看最后一次的结果。→ {表: (码, 原话)}"""
        last = {}
        for r in self.runs:
            last[r.get("tag")] = r
        out = {}
        for r in last.values():
            if r.get("state") != "done":
                for api, found in faults.run_failures(self.root, r).items():
                    out[api] = found
        out.update(self.failed)
        return out

    def with_data(self, names):
        return [k for k in names if any((self.root / "raw/tushare" / k).glob("*.parquet"))]

    def late_tables(self, morning=None):
        from eaqs_db.catalog import SPECS
        late, *_ = faults.check_problems(self.root)
        return [k for k in sorted(late) if k in SPECS and (morning is None or SPECS[k]["morning"] == morning)]

    def done(self, day):
        """库里已经有 day 这一天完整、成功的晚档更新（有数据的 tushare 表都在那次的更新报告里）。"""
        from eaqs_db.catalog import SPECS
        from eaqs_db.overview import history, update_report
        names = set(self.with_data(list(SPECS)))
        for r in reversed(history(self.root)):
            if (r.get("command") == "update" and r.get("ok") and r.get("mode") == "晚档" and r.get("end") == day
                    and names <= set((update_report(self.root, r) or {}).get("tables") or {})):
                return True
        return False

    def step(self, args, label):
        """跑一步；返回 (取数之前就失败的 (码, 原话) 或 None, 是否因网络、服务端、限流失败)。"""
        before = len(self.runs)
        problem = self.update(args, label)
        transient = bool(problem and problem[0] in faults.TRANSIENT) or any(
            code in faults.TRANSIENT for r in self.runs[before:] if r.get("state") != "done"
            for code, _ in faults.run_failures(self.root, r).values() if code)
        return problem, transient

    def work(self, day, extras=True):
        """本档的更新。day 是该有完整晚档更新的那个交易日（晚档、补档是今天，晨档是上一个交易日，休市日是最近的交易日）。
        1 上次没完成的更新先续上（同一请求沿用检查点，做完的表跳过）。
        2 day 还没有完整的晚档更新就先做（漏跑的交易日逐日补齐）；已经做完的不重做。
        3 本档自己的事（extras，休市日不做）：晨档 update --morning；补档、晨档把校验里迟到的表再取一次
          （这次作业刚做过常规更新就不重取）。
        网络、服务端、限流失败的步骤 10 分钟后再跑 1 次。"""
        from eaqs_db.catalog import SPECS
        again = []

        def go(args, label):
            problem, transient = self.step(args, label)
            if problem:
                self.failed["*"] = problem
            if transient:
                again.append((args, label))

        resume = self.pending()
        if resume:
            go(*resume[:2])
        regular = bool(day) and not self.done(day)
        req = resume[2] if resume else {}
        if (regular and req.get("end") == day and not req.get("morning") and not req.get("start")
                and set(req.get("apis") or []) >= set(self.with_data(list(SPECS)))):
            regular = False  # 刚续的就是这一天的常规更新，不再跑一遍（还失败的会在下面整轮再试）
        if regular:
            go([], "更新（漏跑的交易日逐日补齐）")
        elif self.slot == "evening" and extras:
            self.say("通过", "今天的晚档更新已经做完")
        if extras:
            if self.slot == "morning" and self.with_data([k for k, s in SPECS.items() if s["morning"]]):
                go(["--morning"], "晨档更新（隔日发布的表）")
            if self.slot != "evening" and not regular:
                late = self.late_tables(morning=False if self.slot == "morning" else None)
                if late:
                    go(["--apis", ",".join(late)], "迟到的表再取")
                elif self.slot == "late":
                    self.say("通过", "晚档时没有迟到的表")
        if again:
            self.say("提醒", f"有表因为网络、服务端或限流没取成，{self.retry_wait / 60:g} 分钟后再试 1 次")
            self.sleep(self.retry_wait)
            self.failed.pop("*", None)
            # 倒着来：最后一个请求就是 pending-update.json 里记的，沿用检查点只重取没完成的表
            for args, label in reversed(again):
                problem, _ = self.step(args, label + "（10 分钟后再试）")
                if problem:
                    self.failed["*"] = problem

    def rebuild_site(self):
        """看板没按最近一次更新刷新就重建（每次更新收尾时采集程序已经重建过；那一步失败只记警告，这里补上）。"""
        from eaqs_db.files import Lock
        from eaqs_db.site import build, ready
        fresh, why = faults.site_fresh(self.root)
        if fresh:
            self.say("看板", why)
            return None
        if not ready(self.root):
            return Finding("E500", "human", "生成站点数据要的数据目录、清单或状态文件缺了")
        try:
            with self.capture(), Lock(self.root, timeout=self.lock_wait):
                out = build(self.root)
        except Exception as exc:
            self.log.write(traceback.format_exc())
            return Finding("E500", "human", f"看板没刷新：重建站点数据出错（{type(exc).__name__}）")
        self.say("看板", f"站点数据已重建：{out['tables']} 张表")
        return None

    # ------------------------------------------------------------ 收尾
    def judge(self):
        from eaqs_db.overview import last_check
        problems = self.current()
        late, fails, warns, _ = faults.check_problems(self.root)
        self.rec["late"] = {k: dict(due=v["due"], last=v["last"]) for k, v in late.items()}
        codes = {}
        for api, (code, _) in problems.items():
            if code:
                codes.setdefault(api, []).append(code)
        for api in late:
            if api not in problems:
                codes.setdefault(api, []).append("E140")
        self.rec["problems"] = codes
        last = {}
        for r in self.runs:
            last[r.get("tag")] = r
        revisions = faults.revision_problems(self.root, list(last.values()))
        past = faults.history(self.root)
        found = faults.judge(problems, late, fails, warns, revisions, self.rec, past) + self.extra
        counts, _, _ = faults.call_summary(self.root, self.rec["started_utc"])
        if counts.get("minute") and not any(f.code == "E110" for f in found):
            found.append(Finding("E110", "info", f"限流 {counts['minute']} 次，程序已自动等待并降速"))
        for state, code in (("network", "E120"), ("error", "E121")):
            if counts.get(state) and not any(f.code == code for f in found):
                found.append(Finding(code, "info", f"{faults.title(code)} {counts[state]} 次，重试后已取到"))
        purity = last_check(self.root).get("purity") or {}
        if purity.get("tushare_foreign_rows") or purity.get("foreign_rows") or purity.get("unregistered") or purity.get("stray"):
            found.append(Finding("E205", "human", "来源不纯（eaqs doctor 列出是哪些文件），查清之前不发布；请负责人查是谁写入的"))
        return sorted(found, key=lambda f: (-faults.RANK[f.level], f.code))

    def finish(self, findings, verdict=None):
        from eaqs_db.files import atomic, load, save
        days = sorted({r.get("end") for r in self.runs if r.get("end")})
        done_days = sorted({r.get("end") for r in self.runs if r.get("end") and r.get("state") == "done"})
        closed = None
        if self.rec.get("trading") is False:
            closed = (f"今天休市，补上了漏跑的交易日（{'、'.join(done_days)}）" if done_days else
                      "今天休市，补跑漏掉的交易日没完成" if self.rec["attempted"] else "今天休市，没有更新")
        code, last = faults.ending(findings, f"{self.name}：{closed}" if closed else f"{self.name}完成")
        level = max((f.level for f in findings), key=faults.RANK.get, default="info")
        verdict = verdict or {"human": "需要处理", "next": "要先照做一条命令", "warn": "有提醒"}.get(level, "正常")
        if closed:
            verdict = closed + ("" if verdict == "正常" else f"；{verdict}")
        status = load(self.root / "_status/status.json", {}) or {}
        checks = load(self.root / "_log/checks.json", {}) or {}
        levels = {k: sum(v.get("level") == k for v in checks.values()) for k in ("OK", "WARN", "FAIL")}
        data_end = (status.get("last_update") or {}).get("end") or "—"
        last_runs = {}
        for r in self.runs:
            last_runs[r.get("tag")] = r
        sums = {k: sum(int(r.get(k) or 0) for r in last_runs.values()) for k in ("added", "changed", "withdrawn")}
        calls = sum(int(r.get("calls") or 0) for r in self.runs)
        secs = sum(s["secs"] for s in self.rec["steps"])
        failed = sorted(k for k, (c, _) in self.current().items() if c and k != "*")
        if days:
            numbers = (f"更新 {len(days)} 个交易日（{'、'.join(days)}），新增 {sums['added']:,} 行，改 {sums['changed']:,} 格，"
                       f"撤 {sums['withdrawn']:,} 行；调用 {calls:,} 次，用时 {secs:.0f} 秒；"
                       f"迟到 {len(self.rec['late'])} 张，失败 {len(failed)} 张")
        else:
            numbers = "这次没有更新数据"
        numbers += f"；校验 通过 {levels['OK']}、提醒 {levels['WARN']}、失败 {levels['FAIL']}。"
        head = f"{self.now:%Y-%m-%d} {self.name}（北京时间 {self.now:%H:%M}）：{verdict}。数据截至 {data_end}。"
        self.rec.update(ending={0: "OK", 3: "NEXT", 4: "HUMAN"}[code], line=last, verdict=verdict, data_end=data_end,
                        findings=[dict(code=f.code, level=f.level, text=f.text, tables=f.tables, command=f.command)
                                  for f in findings],
                        finished_utc=utc_text(self.clock()), log=self.log_name)
        with (self.root / "_log/jobs.jsonl").open("a", encoding="utf-8") as h:
            h.write(json.dumps(self.rec, ensure_ascii=False) + "\n")
        with atomic(self.root / "_status/today.txt") as temp:
            temp.write_text("\n".join([head, numbers, last]) + "\n", encoding="utf-8")
        save(self.root / "_status/today.json", dict(head=head, numbers=numbers, line=last, slot=self.slot,
                                                   date=self.rec["date"], started=self.rec["started"], verdict=verdict,
                                                   data_end=data_end, findings=self.rec["findings"]))
        for f in findings:
            if f.level in ("human", "next", "warn"):
                self.say(f.code, f.text)
        self.say("结论", f"写进 {paths.relative(self.root / '_status')}/today.txt（作业日志 {self.log_name}）")
        print(last, file=self.out, flush=True)
        self.log.write(last + "\n")
        self.log.close()
        return code

    def run(self):
        print(f"EAQS-db {self.name}作业（北京时间 {self.now:%m-%d %H:%M}，数据根 {paths.relative(self.root)}）",
              file=self.out, flush=True)
        self.log.write(f"=== {self.rec['started']} {self.name} ===\n")
        lock = job_lock(self.root, self.lock_wait)
        try:
            with self.capture():
                lock.__enter__()
        except RuntimeError:
            return self.finish([Finding("E300", "human", f"另一个定时作业还在跑，等了 {self.lock_wait / 60:g} 分钟还没结束")])
        try:
            return self.body()
        except Exception as exc:
            self.log.write(traceback.format_exc())
            return self.finish([Finding("E900", "human", f"作业出错：{type(exc).__name__}: {str(exc)[:200]}")])
        finally:
            lock.__exit__(None, None, None)

    def body(self):
        gap = faults.cadence(faults.history(self.root), self.now)
        if gap:  # 这次作业在跑，说明定时器现在是好的；漏掉的多半是关机，记成提醒（漏的交易日下面会补）
            self.extra.append(Finding("E520", "warn", gap.text + "；这次是开机后补跑或手动运行", gap.evidence))
        stop = self.wait_lock() or self.preflight()
        if stop:
            return self.finish([stop, *self.extra])
        token, stop = self.token()
        if stop:
            return self.finish([stop, *self.extra])
        for attempt in (1, 2):
            is_open, problem = self.trading_day(token)
            if problem and problem[0] in faults.TRANSIENT and attempt == 1:
                self.say("提醒", f"确认今天开不开市没成功（{problem[1][:80]}），{self.retry_wait / 60:g} 分钟后再试")
                self.sleep(self.retry_wait)
                continue
            break
        if problem:
            self.rec["attempted"] = True
            self.failed["*"] = problem
            return self.finish(self.judge())
        self.rec["trading"] = is_open
        today = self.rec["date"]
        before = max((d for d in self.sessions if d < today), default=None)
        if is_open:
            self.say("通过", f"今天是交易日（{today}）")
            self.work(today if self.slot != "morning" else before)
        else:
            if not before or self.done(before):
                self.say("休市", f"{self.now:%Y-%m-%d} 不是交易日，不更新")
                return self.finish(self.extra)
            self.say("休市", f"{self.now:%Y-%m-%d} 不是交易日；最近的交易日 {before} 还没有完整的晚档更新，先补上")
            self.work(before, extras=False)
        found = self.judge()
        failed_site = self.rebuild_site()
        if failed_site:
            found.append(failed_site)
        return self.finish(sorted(found, key=lambda f: (-faults.RANK[f.level], f.code)))


def run(slot, *, now=None, clock=None, sleep=time.sleep, lock_wait=LOCK_WAIT, retry_wait=RETRY_WAIT, out=None):
    """跑一次作业，返回退出码。now 是作业开始的北京时间，clock() 给之后的时刻
    （模拟时钟用；平时都是 None，即现在）。"""
    import os
    import sys
    from .protocol import human
    out = out or sys.stdout
    env = os.environ.get("EAQS_DB_DIR")
    if env is not None and not os.path.isabs(env):
        with contextlib.redirect_stdout(out):
            return human("E401", "环境变量 EAQS_DB_DIR 须为绝对路径")
    try:
        root = paths.data_root()
    except ValueError as exc:
        with contextlib.redirect_stdout(out):
            return human("E401", f"配置有误：{exc}")
    if root.resolve() == (paths.HOME / "data").resolve():
        with contextlib.redirect_stdout(out):
            return human("E401", "数据根是包里自带的一周库 data/（公开的展示库），定时作业不更新它："
                                 "在 config/local.toml 写 [paths] db = \"db\" 改用工作库")
    if not (root / "_log").is_dir() or root.resolve() != root or root == root.parent:
        with contextlib.redirect_stdout(out):
            return human("E401", f"数据根 {paths.relative(root)} 不完整（没有 _log/）或是卷根、重定向路径，先用 eaqs doctor 查")
    clock = clock or now_bj
    now = (now or clock()).astimezone(BJ)
    return Job(slot, root, now, clock, sleep, lock_wait, retry_wait, out).run()


def main(argv):
    p = argparse.ArgumentParser(prog="eaqs job", description="定时作业：晚档 evening、补档 late、晨档 morning（北京时间）")
    p.add_argument("slot", choices=tuple(SLOTS))
    p.add_argument("--lock-wait", type=float, default=LOCK_WAIT / 60, help="等作业锁、写锁的分钟数（默认 60）")
    a = p.parse_args(argv)
    if not 0 <= a.lock_wait <= 24 * 60:
        p.error("--lock-wait 应在 0～1440 分钟")
    return run(a.slot, lock_wait=a.lock_wait * 60)
