"""每张表的行踪：最近一次真的去来源取、库里内容最近一次真有变化、该到哪天、查了哪几项。site.py 调用，只读数据根，不改记录。

时间从哪来（都是记录里原有的，不取当前时间，也不拿整轮更新的开始时间顶替）：
- 去取的时间：回执 _log/backfill、_log/updates/<轮次> 里每个取数单位自己的 utc，取这一次最晚的一个。
  回执写 done、但一次都没调用来源的（没有要取的单位），不算去取过。
- 文件入库的表：去取的时间是文件里记的采集时间（有的只到日，就只写到日），进库的时间在入库回执里。
- 变化：新程序（回执带 tier）自己记了新增几行、改几格、撤几行。老回执没记，能从别处算准的才算，算不准写 null：
    改几格    修订记录里这段时间的条数，和回执记的总条数对得上才用；「计算截至日」每天跟着变，不算改数；
    新增几行  这一次写进来的行（每行自带采集时间）减去改过的行；后面又变过就看不全了，不算；
    撤几行    上一次的总行数 + 新增 − 这一次的总行数。
检查程序只记问题、不记通过：这一项开着、又没有记下问题，写 ok；没条件判的写 unsure；对这张表什么都没查的写 na。
"""
from collections import Counter, defaultdict
from functools import lru_cache

from .files import load

KEEP = 8  # 每张表最多留几次
MARKET = {"SSE": "上交所", "SZSE": "深交所", "BSE": "北交所", "CFFEX": "中金所", "INE": "上期能源", "SHFE": "上期所",
          "DCE": "大商所", "CZCE": "郑商所", "GFEX": "广期所", "HK": "香港", "US": "美国"}
PERIOD = {"week": "哪一周", "month": "哪个月", "quarter": "哪个季度", "mixed": "哪一周、哪个月"}


def when(text):
    """记录里的时刻 → 2026-12-18T02:46:11Z（秒以下舍去）。原来只记到日的照旧只写日，不补时分。"""
    if not text:
        return None
    return text[:19] + "Z" if len(text) >= 19 else text


def _md(text):
    """2026-12-18T… 或 20261218 → 12-18。"""
    text = str(text).replace("-", "")
    return f"{text[4:6]}-{text[6:8]}"


# ---------------------------------------------------------------- 去取过几次、每次变了什么

def _receipts(root, api):
    """这张表的取数回执，早的在前：[(轮次或 backfill, 回执)]。"""
    log = root / "_log"
    paths = [log / "backfill" / f"{api}.json", *sorted((log / "updates").glob(f"*/{api}.json"))]
    out = [(p.parent.name, load(p, {}) or {}) for p in paths if p.is_file()]
    return sorted(out, key=lambda x: (x[1].get("started_utc") or "", x[0]))


def _revised(root):
    import pyarrow.parquet as pq
    path, out = root / "_log/revisions.parquet", defaultdict(list)
    if path.is_file():
        for r in pq.read_table(path, columns=["api", "utc", "kind", "key", "field"]).to_pylist():
            out[r["api"]].append(r)
    return out


def _stamps(root, files):
    """数据里每行自带的采集时间：时间 → 行数。没变的行重取时保留原来的时间，所以它就是「哪一次写进来的」。"""
    import pyarrow.compute as pc
    import pyarrow.parquet as pq
    out = Counter()
    for f in files:
        if f["rows"] and "_fetched_utc" in pq.read_schema(root / f["path"]).names:
            column = pq.read_table(root / f["path"], columns=["_fetched_utc"], read_dictionary=["_fetched_utc"]).column(0)
            for item in pc.value_counts(column).to_pylist():
                if item["values"]:
                    out[str(item["values"])] += item["counts"]
    return out


def _total(receipt):
    """这一次写完以后全表几行；只碰了一部分文件、或没写成的，说不准，返回 None。"""
    stats = receipt.get("stats") or {}
    whole = receipt.get("state") == "done" and "rows" in stats and stats.get("files") == len(receipt.get("published") or [])
    return stats["rows"] if whole else None


def _visit(tag, receipt):
    """一张回执 → 一次去取；没有真的调用来源时返回 None。"""
    asked = [u for u in (receipt.get("units") or {}).values()
             if u.get("utc") and u.get("calls") != 0 and u.get("state") in ("merged", "ready", "empty", "failed")]
    if not asked:
        return None
    states = {u["state"] for u in asked}
    # 有一个单位没成，整批都不进库（store.commit），所以这一次算没成
    got = "没成" if receipt.get("state") != "done" or "failed" in states else "来源是空的" if states == {"empty"} else "取到了"
    return dict(utc=when(max(u["utc"] for u in asked)), got=got, add=None, edit=None, drop=None, tag=tag, real=False)


def _visits(receipts, revised, stamps, clocks):
    """新的在前。stamps()：数据里的采集时间，用到才读。clocks：每天跟着变的「计算截至日」列，不算改数。real：内容真有变化（变了多少说不准时也可能知道变了）。"""
    out, before, first = [], None, True
    for tag, receipt in receipts:
        visit, after = _visit(tag, receipt), _total(receipt)
        if visit:
            out.append((visit, receipt, before, after, first))
        if after is not None:
            before = after
        elif receipt.get("stats"):
            before = None
        if receipt.get("stats"):
            first = False
    exact = True  # 后面几次都没变过：这一次写进来的行还原样留着，新增几行算得准
    for visit, receipt, before, after, first in reversed(out):
        stats, lo, hi = receipt.get("stats") or {}, receipt.get("started_utc") or "", receipt.get("finished_utc") or ""
        if visit["got"] == "没成":
            continue
        if visit["got"] == "来源是空的" and not stats:
            visit.update(add=0, edit=0, drop=0)  # 来源什么都没给，库里保留原样
            continue
        if "tier" in receipt:
            visit.update(add=stats.get("added", 0), edit=stats.get("changed", 0), drop=stats.get("withdrawn", 0))
            visit["real"] = any(visit[k] for k in ("add", "edit", "drop"))
            exact = exact and not visit["real"] and not stats.get("timestamp_rows")
            continue
        if visit["tag"] == "backfill" and first and "rows" in stats:
            visit.update(add=stats["rows"], edit=0, drop=0, real=stats["rows"] > 0)  # 第一次整批下载，之前是空表
            continue
        mine = [r for r in revised if lo <= (r["utc"] or "") <= hi]
        cells = [r for r in mine if r["kind"] == "changed"]
        full = stats.get("revisions") == len(mine)
        if full:
            visit["edit"] = sum(r["field"] not in clocks for r in cells)
        if any(v[0]["real"] for v in out):
            exact = False  # 后面已经有过真的变化：再早的新增几行、撤几行都看不全了
            continue
        wrote = sum(n for t, n in stamps().items() if lo <= t <= hi)
        rows = {r["key"] for r in cells}
        if exact and full:
            add = wrote - len(rows)
            drop = None if before is None or after is None else before + add - after
            if add >= 0 and (drop is None or drop >= 0):
                visit.update(add=add, drop=drop)
        only_clock = rows - {r["key"] for r in cells if r["field"] not in clocks}
        visit["real"] = bool(visit["add"] or visit["edit"] or visit["drop"] or any(r["kind"] != "changed" for r in mine)
                             or wrote > len(only_clock) or (before is not None and after is not None and before != after))
        exact = exact and not visit["real"] and not wrote
    return [v[0] for v in reversed(out)]


def _ingested(receipt, runs, stamps):
    """文件入库的表只有一次：文件是哪天采的（数据里记的）、哪天进的库（回执里记的）。"""
    stored = when(receipt.get("utc"))
    wrote = sum(1 for r in runs if receipt.get("dataset") in (r.get("written") or []))
    first = wrote == 1  # 只进过一次库，之前是空表；进过几次的，记录里没写每次差多少
    return dict(utc=when(max(stamps(), default=None)) or stored, got="取到了", add=receipt.get("rows") if first else None,
                edit=0 if first else None, drop=0 if first else None, stored=stored, tag="ingest", real=True)


# ---------------------------------------------------------------- 最近一轮为什么没取

def _last_round(root):
    """最近一轮更新的报告（文件名是轮次，重跑的在后面多一段）。"""
    reports = [load(p, {}) or {} for p in sorted((root / "_log/reports").glob("*.json"))]
    return max(reports, key=lambda r: r.get("utc") or "", default={})


def _cadence(api, freq):
    """多久去取一次（schedule.reason 的规则）。"""
    from .catalog import SPECS
    from .schedule import FULL_QUARTER, reports
    spec = SPECS.get(api)
    if spec and reports(spec):
        return "这张表平时一周取一次，出财报的月份每天取"
    if api in FULL_QUARTER or freq == "季":
        return "这张表一季取一次"
    return "这张表一周取一次" if freq == "周" else "这张表一个月取一次"


def _skip(api, meta, last, visits, asked, by_file):
    if by_file:
        return "它不在自动更新里，要有人放新文件进来才会变"
    if not last.get("utc"):
        return "" if asked else "还没去取过"
    tag = (last.get("tag") or "").split("/")[-1]
    if any(v["tag"] == tag for v in visits) or (asked and asked > when(last["utc"])):
        return ""
    day, item = _md(last["utc"]), (last.get("tables") or {}).get(api)
    before = f"，上次去取是 {_md(asked)}" if asked else ""
    if item is None:
        if not asked:
            return f"{day} 那轮没安排它，还没去取过"
        return f"{day} 那轮没安排它{before}" + ("" if meta.get("rows") else "，来源给的是空的")
    why = item.get("reason") or ""
    if why.startswith("未到重取日"):
        return f"{day} 那轮没轮到它：{_cadence(api, meta.get('freq'))}{before}"
    if item.get("state") == "done":
        return f"{day} 那轮没有新的一期要取，所以没去取{before}"
    if why == "依赖失败":
        return f"{day} 那轮没去取：要先有另一张表，那张没取成{before}"
    return f"{day} 那轮没取到它就停了{before}"


# ---------------------------------------------------------------- 查了哪几项

NAMES = {"列与登记一致": "列全不全", "主键不重复": "有没有重复的行", "跨分区主键不重复": "有没有重复的行", "分区日期": "日期放没放错",
         "日期格式": "日期放没放错", "最新日期不落后": "到没到最新一天", "取值范围": "数合不合理", "行数骤降": "行数有没有突然变少",
         "近十日校验": "最近十个交易日的行数正不正常", "有交易日没有数据": "最近十个交易日的行数正不正常", "没有数据": "最近十个交易日的行数正不正常",
         "行数比前 20 天中位数少 10% 以上": "最近十个交易日的行数正不正常", "交易日齐全": "交易日全不全", "期数连续": "中间有没有缺", "活跃代码末日": "每只代码到没到最后一天",
         "行情照抄": "行情有没有整天照抄前一天", "整天照抄前一天（开高低收量额全同的比例 > 50%）": "行情有没有整天照抄前一天",
         "收盘价 < 0 或成交额 < 0": "数合不合理", "换手率不在 0～100": "数合不合理",
         "份额照抄": "份额有没有整天照抄前一天", "深交所 ETF 份额与前一天全同的比例 > 95%（疑似照抄）": "份额有没有整天照抄前一天",
         "板块成分核对": "成分数和板块名单对不对得上", "快照单文件与排序": "整份名单有没有被拆散", "来源纯度": "有没有混进别的来源的数",
         "采集时间": "每行有没有写哪天采的", "行数与入库回执一致": "行数和入库时一不一样", "入库回执": "行数和入库时一不一样",
         "原文件留档": "原来的文件还在不在，有没有被改过", "登记与入库一致": "入库以后规矩变没变过"}
ORDER = list(dict.fromkeys(NAMES.values()))
FILE_RULES = ("列与登记一致", "主键不重复", "分区日期", "最新日期不落后", "来源纯度", "采集时间", "行数与入库回执一致", "原文件留档", "登记与入库一致")
# 只是说明，不是一项检查：来源回了几次空、全都通过、换源中（页面另有提示）、用户上传的说明
NOTES = ("请求过但为空", "综合校验", "换源中", "用户上传")
RANK = {"bad": 3, "unsure": 2, "na": 1, "ok": 0}


def _days(days):
    days = sorted(d for d in days if d)
    text = "、".join(_md(d) if len(d) == 8 and d.isdigit() else d for d in days[:3])
    return text + (f" 等 {len(days)} 天" if len(days) > 3 else "")


def _bad(rule, found, meta, grouped):
    """出了什么事，一句话。grouped 是 site._issues 归好类的；逐条核对过、不影响用的（config/site/usable.csv 写 ok）说一声。"""
    from .site import _reason_kind
    kinds = {_reason_kind(i) for i in found}
    mine = [g for g in grouped if g["kind"] in kinds]
    return _what(rule, found, meta, mine) + ("。核对过，不影响用" if mine and all(g.get("can") == "ok" for g in mine) else "")


def _what(rule, found, meta, grouped):
    n = sum(i.get("n") or 0 for i in found)
    last, due = meta.get("last_date"), found[0].get("period") or ""
    if rule == "取值范围":
        say = {"零价": "{n} 行有价格写着 0", "占比越界": "{n} 行的占比不在 0 到 100 之间",
               "没披露": "{n} 行的开盘、最高、最低价和成交量来源没公布，填的是 0", rule: "{n} 行超出了合理范围"}
        return "；".join(say[g["kind"]].format(n=f"{g['n']:,}") for g in grouped if g["kind"] in say) or found[0]["reason"]
    if rule in ("主键不重复", "跨分区主键不重复"):
        return f"有 {n:,} 行是重复的" if n else found[0]["reason"]
    if rule == "最新日期不落后":
        return f"该到 {_md(due) if len(due) == 8 else due}，库里只到 {_md(last) if last and len(last) == 8 else last or '（没有）'}"
    if rule == "交易日齐全":
        return f"缺 {_days({i['period'] for i in found})}"
    if rule == "期数连续":
        return f"缺 {len(found)} 期：" + "、".join(str(i["period"]) for i in found[:3])
    if rule == "活跃代码末日":
        gone = sum(g.get("expired") or 0 for g in grouped)
        return f"{n:,} 只停在更早的日子" + (f"，其中 {gone:,} 只是已经到期的合约" if gone else "")
    if rule == "板块成分核对":
        return f"{n:,} 个板块的成分数和名单上写的不一样"
    if rule == "行数骤降":
        return f"{_days({i['period'] for i in found})} 的行数比平时少了一成以上"
    return found[0]["reason"]


def _unsure(rule, found):
    """没条件判：程序原话写了「未判」「不确认」的。"""
    from .periods import LIMITS
    out = []
    for i in found:
        why, who = i.get("reason") or "", next((v for k, v in MARKET.items() if k in (i.get("reason") or "").split()[:2]), "")
        if rule == "行数骤降":
            out.append("只取过一次，没有上一次可以比" if "快照" in why else f"库里才有 {i.get('n') or 0} 天，超过 {LIMITS['history']} 天才能比")
        elif "独立日历" in why:
            out.append(f"{who}没有单独的开市日历，是照上交所的开市日查的")
        elif "无独立记录" in why:
            out.append(f"这段时间没有{who}的行，说不准是缺了还是本来就没有")
        elif rule == "期数连续":
            out.append(f"还没有{'周' if i.get('field') == 'week' else '月'}线的数，缺没缺没法判")
        else:
            out.append("没有对得上的交易日历，缺没缺没法判")
    return "；".join(dict.fromkeys(out))


def _nothing(rule, policy, meta, bounds):
    """这一项对这张表其实什么都没查的，说清为什么；真查了的返回空。"""
    kind = policy.get("kind")
    if rule == "取值范围" and not bounds:
        return "没有一列登记过合理范围，所以没查"
    if rule == "最新日期不落后" and kind in ("snapshot", "event"):
        return "这是一份名单，没有「该到哪天」" if kind == "snapshot" else "有事才有数，没有「该到哪天」"
    if rule == "分区日期" and (kind == "snapshot" or meta.get("date") in (None, "", "无")):
        return "整份名单存在一起，不按日期分"
    return ""


def _one_period(kind, meta):
    from .periods import period_key
    first, last = meta.get("first_date"), meta.get("last_date")
    return bool(first and last and kind in ("week", "month", "quarter") and period_key(first, kind) == period_key(last, kind))


def _checks(api, meta, check, found, grouped):
    from .catalog import SPECS
    from .checks import field_bounds
    from .dictionary import RULES
    from .periods import LIMITS
    policy = RULES["tables"].get(api) or {}
    rules = [r for r in (policy.get("rules") or FILE_RULES) if r not in NOTES]
    by_rule = defaultdict(list)
    for i in found:
        if i.get("rule") not in NOTES:
            by_rule[i.get("rule") or "其他"].append(i)
    if not check or not meta.get("rows"):  # 没有数的表没得查；只有出了事的才列
        rules = [r for r in by_rule if any(i["level"] != "OK" for i in by_rule[r])]
    elif policy:
        rules = [*rules, "来源纯度"]  # 每张 tushare 表都查，登记的规则里没写
    crashed = "读取与校验" in by_rule
    broken = any(i["level"] == "FAIL" and "列或类型不符" in (i.get("reason") or "") for i in by_rule.get("列与登记一致", []))
    bounds = field_bounds(SPECS[api]) if api in SPECS and "取值范围" in rules else {}
    out = {}
    for rule in dict.fromkeys([*rules, *(r for r in by_rule if any(i["level"] != "OK" for i in by_rule[r]))]):
        mine = by_rule.get(rule, [])
        bad = [i for i in mine if i["level"] != "OK"]
        open_ = [i for i in mine if i["level"] == "OK" and any(w in (i.get("reason") or "") for w in ("未判", "不确认"))]
        name = NAMES.get(rule, rule)
        if bad:
            result, say = "bad", _bad(rule, bad, meta, grouped)
        elif crashed or (broken and rule not in ("列与登记一致", "来源纯度")):
            result, say = "unsure", "检查程序出错，没查成" if crashed else "列对不上，后面的没查"
        elif _nothing(rule, policy, meta, bounds):
            result, say = "na", _nothing(rule, policy, meta, bounds)
        elif open_:
            result, say = "unsure", _unsure(rule, open_)
        elif rule == "期数连续" and _one_period(policy.get("kind"), meta):
            result, say = "unsure", "库里只有一期，没有第二期可以比"
        elif rule == "近十日校验" and any((i.get("n") or 0) < LIMITS["legacy_min"] for i in by_rule.get("行数骤降", []) if "历史不足" in (i.get("reason") or "")):
            result, say = "unsure", f"库里的天数还不到 {LIMITS['legacy_min']} 天，没法比"
        elif rule == "主键不重复" and mine:  # 登记过「来源会给重复的行」的表：记下行数，不判错
            result, say = "na", f"来源本来就会给重复的行（{mine[0].get('n') or 0:,} 行），照原样留着，不算错"
        else:
            result, say = "ok", f"只查了登记过合理范围的 {len(bounds)} 列" if rule == "取值范围" else ""
        if rule == "期数连续":
            name = f"中间有没有缺{PERIOD.get(policy.get('kind'), '哪一期')}"
        elif rule == "交易日齐全" and policy.get("kind") == "calendar":
            name = "每一天全不全"
        elif rule == "最新日期不落后" and policy.get("kind") in PERIOD:
            name = "到没到最新一期"
        if name not in out or RANK[result] > RANK[out[name]["result"]]:
            out[name] = dict(name=name, result=result, say=say, at=ORDER.index(NAMES[rule]) if rule in NAMES else len(ORDER))
    return [{k: v[k] for k in ("name", "result", "say")} for v in sorted(out.values(), key=lambda v: v["at"])]


# ---------------------------------------------------------------- 交给 site.py

def _due(check, meta):
    """该到哪天或哪期（照最近一次检查那天算）。发布时间是估的、而库里已经比估的新，说明估得不准：写 null。"""
    due, last = check.get("expected_last"), meta.get("last_date") or ""
    if due and "估算" in (meta.get("release") or "") and last[:len(due)] > due:
        return None
    return due


class Tracker:
    """一次读好全库共用的记录，再逐表算。"""

    def __init__(self, root):
        import json
        self.root, self.revised, self.last = root, _revised(root), _last_round(root)
        path, self.runs = root / "_log/runs.jsonl", []
        for line in path.read_text(encoding="utf-8").splitlines() if path.is_file() else []:
            try:
                self.runs.append(json.loads(line))
            except ValueError:
                continue  # 写到一半的最后一行

    def table(self, api, meta, files, check, found, grouped):
        """返回（index 里每张表加的几项，详情页的 track）。found 是逐条的校验明细，grouped 是归好类的。"""
        from .catalog import SPECS
        stamps = lru_cache(maxsize=1)(lambda: _stamps(self.root, files))
        receipt = load(self.root / "_log/ingest" / f"{api}.json")
        if receipt:
            visits = [_ingested(receipt, self.runs, stamps)]
        else:
            visits = _visits(_receipts(self.root, api), self.revised.get(api, []), stamps,
                             (SPECS.get(api) or {}).get("timestamps") or ())
        good = next((v for v in visits if v["got"] != "没成"), None)
        real = next((v for v in visits if v["real"]), None)
        asked = good and good["utc"]
        counts = good and {k: good[k] for k in ("add", "edit", "drop")}
        # 有数、却没有一次对得上的记录：退回数据里自带的采集时间
        changed = (real.get("stored") or real["utc"]) if real else when(max(stamps(), default=None))
        entry = dict(
            asked=asked, via="" if not good else "文件入库" if receipt else "来源", changed=changed,
            moved=counts if counts and any(v is not None for v in counts.values()) else None,
            due=_due(check, meta),
            late=any(i.get("rule") == "最新日期不落后" and i.get("level") != "OK" for i in found),
            skip=_skip(api, meta, self.last, visits, asked, bool(receipt)))
        keep = ("utc", "got", "add", "edit", "drop", "stored")
        return entry, dict(visits=[{k: v[k] for k in keep if k in v} for v in visits[:KEEP]],
                           checks=_checks(api, meta, check, found, grouped))
