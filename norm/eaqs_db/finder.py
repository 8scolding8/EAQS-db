"""看板的「找数」索引：常用指标、字段和表的大白话名字、在市股票名单 → data/_site/finder.json、words.json、stocks/。

看板首页按人的问法找数（市盈率、两融余额、上证指数），不按表名找。这里把三样东西配齐：
- config/site/indicators.csv：常用指标，一行一个。主题、名字、在哪张表哪一列、看谁（pick）、一句大白话说明。加指标就加一行。
  名字说的是一种数的（市盈率、行业市盈率、ETF 份额），pick 写「*」：点进去就是全部股票、全部行业，不替人挑一只；
  名字说的就是某一个的（上证指数、螺纹钢主力）才写它的代码（用户 2026-12-23 定）。
  know 是「要知道」那一行，不写就用 names.csv 里这一列的说明，写「-」就是不放。
- config/site/names.csv：每张表、每个字段的名字、单位、说明；field 空的那一行说的是表本身（note 是「一行是什么」）。
- config/site/values.csv：存成代码的几列（涨停 U、跌停 D、买榜 0），每个代码说的是什么。依据是登记的官方字段说明。
  名字和单位取自全库模子的核定稿（2026-12-23 第三版，还没经负责人确认），只管看板上怎么显示，不改登记表和数据。
- 在市股票的代码、名字、拼音（stock_basic）：搜「茅台」「gzmt」「600519」都认得。

market/<表>.json 是「全部股票」「全部指数」那一页要的：最近一期每一个的数。每组叫什么、名字从哪张表来，写在 config/site/groups.csv。
stocks/00.json～99.json 是每只股票在各个个股指标上最近几期的数，按代码末两位分（600519 在 19.json，约 50 KB）。
没有它的话，页面上换一只股票要现读 12 张表、下载十几 MB；有了它读一个小文件就够。数和数据文件里的逐个相同。

指标的最新值和走势从数据文件现取，表、列、那一行不在就不写（页面显示「还没有数据」），不猜。
"""
from collections import defaultdict
import csv
import json
import math

from .norm import Stop, shapes
from .paths import HOME

CONFIG = HOME / "config" / "site"
POINTS = 40      # 走势最多带几期；更长的历史由页面打开时现读
SHORT = 12       # 每只股票的小份里每个指标带几期
FEW = 60         # 「全部」只有这么多个以内的（31 个行业、38 个指数），名字和数直接写进 finder.json：首页摆得出来，搜「中证500市盈率」也认得
STEADY = .9      # 每天的中位数、合计只用到齐的日子（_steady）：有数的个数够前后几期平常的九成。财报刚公布一半就加起来，会像是大跌
GONE = .01, .03  # 加起来的数再看少掉的那些上一期占多少：有行没有数的到 1%，连行都没有的（停牌的本来就没有行）到 3%，这一天也不用
AWAY = 5         # 连着几期都少，就当它们是真的不在了
def roles():
    """看板里几个固定位置用哪张表哪一列（config/site/roles.json）。"""
    return {k: v for k, v in json.loads((CONFIG / "roles.json").read_text(encoding="utf-8")).items() if k != "say"}


def moved():
    """指标原来在哪、换到了哪（config/norm/moved.csv）：[{name, old, new, say}]。拿旧名字来搜的，指到新的。"""
    path = HOME / "config/norm/moved.csv"
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


# 财报的累计数和去年同一期比，用来源公布的同比（公司后来改过去年的数，拿库里去年那一行去除会算错）。{表.字段: 同比在哪一列}
YOY, YOY_IN = roles()["yoy"], roles()["yoy_in"]
LOST = "亏"  # 小份里同比那一格写它：去年同期是亏的，百分比没有意义（site/js/figures.js 认得）
NEWEST = ("f_ann_date", "ann_date", "update_flag")  # 财务表同一报告期会有好几行（重述过、更新过）：留最后公告的，再看更新标识
NAMES = ("name", "ts_name", "underlying_name", "S_INFO_NAME", "F_INFO_NAME", "INDICATOR_NAME")


def _read(name):
    path = CONFIG / name
    if not path.is_file():
        return []
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def names():
    """{表: {"name", "row", "fields": {字段: (名字, 单位, 说明)}, "values": {字段: {代码: 说的是什么}}}}"""
    out = {}
    for r in _read("values.csv"):
        out.setdefault(r["table"], {"name": None, "row": "", "fields": {}, "values": {}})["values"].setdefault(r["field"], {})[r["value"]] = r["word"]
    for r in _read("names.csv"):
        t = out.setdefault(r["table"], {"name": None, "row": "", "fields": {}, "values": {}})
        if r["field"]:
            t["fields"][r["field"]] = (r["name"], r["unit"], r["note"])
        else:
            t.update(name=r["name"], row=r["note"])
    return out


def usable():
    """{(表, 提醒的归类): {"can", "say", "fix"}}：这条提醒说的是什么、还能不能用、怎么解决。依据是逐条核对过的数据质量记录（2026-12-21）。
    can：ok 能用；late 能用，最近几天可能缺；part 有一部分不能用。没登记的提醒，页面照校验原话写。"""
    return {(r["table"], r["kind"]): _told(r) for r in _read("usable.csv")}


def _told(r):
    """only：只说这几个品种的（VIX 缺的那 28 天，不该挂到标普500 上）；没写就是整张表的。"""
    return {k: r[k] for k in ("can", "say", "fix")} | ({"only": r["only"].split()} if r["only"] else {})


def known():
    """{表: [一条提醒…]}：核对时查出来、检查程序自己查不出来的坏数（config/site/known.csv）。来源表写坏在哪，规范表写因此少了哪一段。
    依据是补长历史那次的清洗记录（_jobs/20261230-06-norm-longer/核对/清洗规则改动.csv），每条都回来源表里看过。"""
    out = defaultdict(list)
    for r in _read("known.csv"):
        out[r["table"]].append(dict(kind=r["kind"], level="WARN", fields=[], n=0, k=0, days=[], **_told(r)))
    return dict(out)


def _number(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _rule(text):
    """pick 那一格 → {列: 值}。「列!=甲|乙」是除了这几个值以外的，写成 {列: {"not": [甲, 乙]}}（游资不算机构和沪深股通的席位）。"""
    out = {}
    for part in filter(None, text.split("&")):
        k, v = part.split("=", 1)
        out[k.removesuffix("!")] = {"not": v.split("|")} if k.endswith("!") else v
    return out


def _columns(root, files):
    import pyarrow.parquet as pq
    return set(pq.read_schema(files[-1]["at"]).names)


def _series(root, files, date, field, pick, newest=()):
    """最近 POINTS 期 [[日期, 数]…]。从最新的文件往回读，够了就停。
    newest 是财务表用来挑行的列（NEWEST 里这张表有的那几个）：同一报告期有好几行时留最后公告的那一行。
    别的表同一天还有好几行，说明 pick 没挑准，返回 None。"""
    import pyarrow.parquet as pq
    seen = {}
    for f in reversed(files):
        table = pq.read_table(f["at"], columns=list(dict.fromkeys([date, field, *pick, *newest])),
                              filters=[(k, "=", v) for k, v in pick.items()] or None)
        order = list(zip(*(map(lambda x: str(x or ""), table[c].to_pylist()) for c in newest))) or [()] * table.num_rows
        for d, v, rank in zip(table[date].to_pylist(), table[field].to_pylist(), order):
            d = str(d)
            if d in seen and not newest:
                return None
            if d not in seen or rank >= seen[d][1]:
                seen[d] = _number(v), rank
        if len(seen) >= POINTS:
            break
    rows = sorted((d, v) for d, (v, _) in seen.items() if v is not None)
    return [[d, v] for d, v in rows[-POINTS:]]


def _digest(root, files, date, field, how, stock, only=None, code="ts_code", end=None):
    """榜单类：最新一天有几条；how 是 top 时再给最大的那一条是谁、多少（和点进去看到的第一行是同一行，不加总）。没有日期列的数整张表。
    only 是只数哪些行（涨停封单只看涨停的：同一张表里还有跌停、炸板）；数出来比整天少的话，whole 记整天几条。"""
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq
    have = _columns(root, files)
    if date:
        files = [f for f in files if f["last"] == files[-1]["last"]]   # 交易日历排到明年：只看到今天（end）
    who = next((c for c in NAMES if c in have), code if code in have else None)
    want = [c for c in dict.fromkeys([date, field, who, *(only or {})]) if c]
    rows = pa.concat_tables([pq.read_table(f["at"], columns=want) for f in files], promote_options="default")
    out = {}
    if date:
        if end:
            rows = rows.filter(pc.less_equal(rows[date], end))
        day = pc.max(rows[date]).as_py()
        rows = rows.filter(pc.equal(rows[date], day))
        out["day"] = str(day)
    if only:
        out["whole"] = rows.num_rows
        for k, v in only.items():
            rows = rows.filter(pc.invert(pc.is_in(rows[k], value_set=pa.array(v["not"]))) if isinstance(v, dict) else pc.equal(rows[k], v))
    out["count"] = rows.num_rows
    if how == "top" and who:
        top = None  # 并列第一的取表里靠前的那一行：点进去的表也这样排，两边第一个才是同一个
        for k, v in zip(rows[who].to_pylist(), map(_number, rows[field].to_pylist())):
            if k is not None and v is not None and (top is None or v > top[1]):
                top = k, v
        if top:
            out["top"] = [stock.get(top[0], top[0]), top[1]]
    return out


BIG = {"T": 1e12, "B": 1e9, "M": 1e6, "K": 1e3}


def _published(root, files):
    """财经日历里公布过的数：{事件名: (公布日, 公布值, 前值)}，同一个事件留最近公布的一次。"""
    import pyarrow.parquet as pq
    out = {}
    if not files or not {"date", "event", "value", "pre_value"} <= _columns(root, files):
        return out
    for f in files:
        for r in pq.read_table(f["at"], columns=["date", "event", "value", "pre_value"]).to_pylist():
            if r["event"] and r["value"] and str(r["date"]) >= out.get(r["event"], ("",))[0]:
                out[r["event"]] = (str(r["date"]), r["value"], r["pre_value"])
    return out


def _stand(published, prefix, unit):
    """还没有历史的指标，先给最近公布的一次：{day, value, was, event}。
    日历里写 0.6%、1,600.0B（十亿）、3.384T（万亿），换成这个指标自己的单位；换不了的不给。"""
    got = [(day, event, value, was) for event, (day, value, was) in published.items() if event.startswith(prefix)]
    if not got:
        return None
    day, event, value, was = max(got)

    def number(text):
        text = str(text or "").replace(",", "").strip()
        if unit == "%":
            return _number(text[:-1]) if text.endswith("%") else None
        n = _number(text[:-1]) if text[-1:] in BIG and unit.startswith("亿") else None
        return None if n is None else round(n * BIG[text[-1]] / 1e8, 4)
    if number(value) is None:
        return None
    return dict(day=day, value=number(value), was=number(was), event=event)


def _called(root, files, book):
    """名单里的 (代码, 简称)。book 是 roles.json 里 books 的一项：[表, 代码列, 名字列]。"""
    import pyarrow.parquet as pq
    table, code, name = book
    if not files or not {code, name} <= _columns(root, files):
        return []
    now = roles().get("now", {}).get(table)   # 同一个代码有新旧两行的（申万行业），还在用的那行排在后面，留下的就是它
    rows = [r for f in files for r in pq.read_table(f["at"], columns=[c for c in (code, name, now) if c]).to_pylist() if r[code] and r[name]]
    return [(r[code], r[name]) for r in (sorted(rows, key=lambda r: r[now] or 0) if now else rows)]


def stocks(root, usable):
    """在市股票 [[代码, 名字, 拼音, 行业]…]，按代码排；没有股票名单时是空表。
    名单取规范层的股票基本资料，没有退市日期、已经上市的才算；行业是来源名单里的那一套（110 类，规范层没收），搜索时用。"""
    import pyarrow.parquet as pq
    w = roles()["stocks"]
    files = usable.get(w["table"]) or []
    if not files or not {w["code"], w["name"]} <= _columns(root, files):
        return []
    trade = dict(_called(root, usable.get(roles()["trade"]["table"]) or [], [roles()["trade"][k] for k in ("table", "code", "name")]))
    rows = [r for f in files for r in pq.read_table(f["at"], columns=[w[k] for k in ("code", "name", "py", "gone", "since")]).to_pylist()]
    return sorted([r[w["code"]], r[w["name"]], (r[w["py"]] or "").lower(), trade.get(r[w["code"]]) or ""] for r in rows if r[w["code"]] and r[w["name"]] and not r[w["gone"]] and r[w["since"]])


def sectors(root, usable, people):
    """在市股票现在属于哪个申万一级行业（31 个），和 people 一一对应；没有行业成分表时是空的。「全部股票」按它筛、按它汇总。
    规范层只写行业代码（480301）：前两位补零就是一级行业的代码，名字去行业代码表里查。"""
    import pyarrow.parquet as pq
    w = roles()["sector"]
    files, book = usable.get(w["table"]) or [], usable.get(w["names"]) or []
    if not files or not book or not {w["code"], w["class"], w["now"][0]} <= _columns(root, files):
        return []
    name = dict(_called(root, book, [w["names"], w["key"], w["name"]]))
    now = {r[w["code"]]: name.get(str(r[w["class"]])[:2] + "0000") for f in files
           for r in pq.read_table(f["at"], columns=[w["code"], w["class"], w["now"][0]], filters=[(w["now"][0], "=", w["now"][1])]).to_pylist() if r[w["class"]]}
    return [now.get(p[0]) or "" for p in people]


def sheets(root, usable, shapes, items, people):
    """每只股票的小份：{"19": {"keys": ["表.字段"…], "dates": {表: [日期…]}, "stocks": {"600519.SH": [[数…]…]}}}。
    stocks 里每只股票的第 n 串数对应 keys 的第 n 个；日期从早到晚，那天没有的写 null，整串都没有的写 0。
    同比那几串里，去年同期是亏的、那一格又空着的写 LOST。
    财务表同一报告期有好几行的，留最后公告的那一行，和 _series 同一条规矩。"""
    import numpy as np
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq
    keys = [(i["table"], i["field"], i.get("newest") or []) for i in items if i.get("stock") and i.get("has")]
    if rates := dict.fromkeys(i["yoy"] for i in items if i.get("stock") and i.get("yoy")):  # 来源公布的同比，跟着小份一起带
        by = [c for c in NEWEST if c in _columns(root, usable[YOY_IN])]
        keys += [(YOY_IN, c, by) for c in rates if (YOY_IN, c) not in {k[:2] for k in keys}]
    codes = sorted(p[0] for p in people)
    row = pa.array(codes)
    dates, blocks = {}, {}
    for table in dict.fromkeys(k[0] for k in keys):
        cols = [k[1] for k in keys if k[0] == table]
        newest = next(k[2] for k in keys if k[0] == table)
        date, code = shapes[table]["date"], shapes[table]["code"]
        days, parts = set(), []
        for f in reversed(usable[table]):  # 从最新的文件往回读，日期够了就停
            if len(days) >= SHORT and (f["last"] or "") < sorted(days)[-SHORT]:
                break
            part = pq.read_table(f["at"], columns=list(dict.fromkeys([date, code, *cols, *newest])))
            days |= {str(d) for d in part[date].unique().to_pylist()}
            parts.append(part)
        dates[table] = days = sorted(days)[-SHORT:]
        rows = pa.concat_tables(parts, promote_options="default")
        if newest:  # 先公告的在前，写进格子时后来的盖住它
            rows = rows.take(pc.sort_indices(rows, sort_keys=[(c, "ascending") for c in newest], null_placement="at_start"))
        r = pc.index_in(rows[code].cast(pa.string()), value_set=row)
        d = pc.index_in(rows[date].cast(pa.string()), value_set=pa.array(days))
        good = pc.and_(pc.is_valid(r), pc.is_valid(d))
        r, d = (pc.filter(x, good).to_numpy(zero_copy_only=False).astype(int) for x in (r, d))
        for c in cols:
            grid = np.full((len(codes), len(days)), np.nan)
            grid[r, d] = pc.filter(rows[c].cast(pa.float64()), good).to_numpy(zero_copy_only=False)
            blocks[table, c] = grid
    out = {f"{n:02d}": dict(keys=[f"{t}.{c}" for t, c, _ in keys], dates=dates, stocks={}) for n in range(100)}
    whole = [(np.isfinite(blocks[t, c]), blocks[t, c].tolist()) for t, c, _ in keys]
    # 去年同期那一格是空的（刚上市的公司常这样），今年是赚的，同一家去年同期的归母净利润是负的：同比那一格写 LOST。
    # 来源的同比不到 100% 的，说明它比的那个数是正的，不动。现金流的正负和赚不赚钱是两回事，不在这里认。
    at = {k[:2]: n for n, k in enumerate(keys)}
    for own, rate in ((tuple(a.split(".")), b) for a, b in roles()["lost"]):
        profit = tuple(roles()["profit"].split("."))
        if not {own, profit, (YOY_IN, rate)} <= set(at):
            continue
        ok, lists = whole[at[YOY_IN, rate]]
        for n, day in enumerate(dates[YOY_IN]):
            ago = f"{int(day[:4]) - 1}{day[4:]}"
            if day in dates[own[0]] and ago in dates[own[0]] and ago in dates[profit[0]]:
                now, was = (blocks[own][:, dates[own[0]].index(d)] for d in (day, ago))
                lost = (now > 0) & np.isnan(was) & ~(blocks[YOY_IN, rate][:, n] <= 100) & (blocks[profit][:, dates[profit[0]].index(ago)] < 0)
                for r in np.flatnonzero(lost):
                    lists[r][n], ok[r, n] = LOST, True
    for n, code in enumerate(codes):
        out[code[4:6]]["stocks"][code] = [
            [v if k else None for v, k in zip(lists[n], ok[n].tolist())] if ok[n].any() else 0 for ok, lists in whole]
    return out


def groups():
    """{表: 这张表的「全部」叫什么、一个叫什么、名字和类别从哪张表来}。个股的表不用写：一律是「全部股票」。
    measure 是「列:叫法」：清单里这一列的指标用的是某一个对象的名字（沪深300、螺纹钢主力），放到全部里要换成这一列自己的叫法。
    sort、middle 都是「大家的 某一列:它自己的」：怎么排；一句话怎么说（mid 中位数、sum 加起来、top 最大的是谁、none 只说有几个）。"""
    return {r["table"]: r for r in _read("groups.csv")}


def books():
    """{表: {names, tag, label, words}}：不是个股的表，名称、类别从哪张名单来，库里存成代码的类别叫什么。
    页面换到别的日子、写取数代码都照它（site/js/market.js、many-code.js），不在网页里另写一份。"""
    said = defaultdict(dict)
    for r in _read("values.csv"):
        said[r["table"], r["field"]][r["value"]] = r["word"]
    out = {}
    for t, g in groups().items():
        own = {"names": g["names"], "tag": g["tag"], "label": g["tag_name"]}
        at = g["tag"].rsplit(".", 2) if g["tag"] else None
        words = at and said.get((at[0] or t, at[-1]))
        out[t] = {k: v for k, v in {**own, "words": words}.items() if v}
    return out


def rules():
    """{(表, 字段): 「全部股票」里怎么分档、怎么排、没有数是因为什么}（config/site/market.csv）。没写的页面自己取整数界线、从大到小排。"""
    out = {}
    for r in _read("market.csv"):
        own = {k: r[k] for k in ("sort", "middle", "none", "know") if r.get(k)}
        if r.get("edges"):
            own["edges"] = [int(x) if float(x).is_integer() else x for x in map(float, r["edges"].split())]
        if r.get("with"):
            own["with"] = r["with"].split()
        out[r["table"], r["field"]] = own
    return out


def _own(text, field):
    """「desc pe:asc」：pe 这一列是 asc，别的列是 desc。"""
    first, *rest = text.split()
    return dict(w.split(":") for w in rest).get(field, first)


def _lookup(root, usable, spec, codes):
    """「表.代码列.要的列」→ 和 codes 一一对应的一列字；查不到的是空。同一个代码有好几行的，留最后一行（新旧两行的留还在用的，见 _called）。"""
    table, code, field = book = spec.rsplit(".", 2)
    want, found = set(codes), {}
    for f in usable.get(table) or []:
        found.update((k, v) for k, v in _called(root, [f], book) if k in want)
    return [str(found.get(c) or "") for c in codes]


def _usual(root, usable, shapes, rule, day, entry):
    """「全部指数」点进来先看哪些（config/site/groups.csv 的 first）：空格隔开的几条都要满足，返回留下的是第几个。
    单独的词是类别，写几个算「或」；表.列＝代码在那张表最近一天里；表.列=值＝那一列等于它；!甲|乙＝名字里不带这些词。"""
    import pyarrow.parquet as pq
    keep, tags = list(range(len(entry["codes"]))), {w for w in rule.split() if w[0] != "!" and "." not in w}
    for word in rule.split():
        if word.startswith("!"):
            keep = [i for i in keep if not any(w in entry["names"][i] for w in word[1:].split("|"))]
        elif "." in word:
            source, _, value = word.partition("=")
            table, field = source.split(".")
            found = {}
            for f in usable.get(table) or []:
                have = _columns(root, [f])
                date, code = shapes[table]["date"], shapes[table]["code"] or field   # 名单类的表没有日期，就是整张
                date = date if date in have and shapes[table]["kind"] != "snapshot" else None
                span = date == "STARTDATE" and "ENDDATE" in have   # 按「从哪天到哪天」记的（主力合约对照）：那天在这一段里的都算，不是只有当天换的那几个
                part = pq.read_table(f["at"], columns=list(dict.fromkeys([code, field, *([date] if date else []), *(["ENDDATE"] if span else [])])))
                for r in part.to_pylist():
                    at = str(r[date]) if date else ""
                    if at <= day and (not span or str(r["ENDDATE"] or day) >= day):
                        found.setdefault("" if span else at, set()).add(r[code] if not value or str(r[field]) == value else None)
            own = found[max(found)] if found else set()
            keep = [i for i in keep if entry["codes"][i] in own]
    return [i for i in keep if not tags or entry["tags"][i] in tags]


def _steady(days, by, total, report):
    """哪几天到齐了，能和别的日子比。by 是 {日期: 这一天有行的 {代码: 数，没有数的是 nan}}。看的是有数的个数，不是行数：
    2026-12-17 有 70 只 ETF 有行、没有规模，照行数算是齐的，加起来却像是一天跌了 4.45%。
    total 是要加起来的，report 是财报（没公布的连行都没有）。site/js/market.js 的 steady 是同一条规矩，两边要一起改。"""
    have = {d: {k: v for k, v in by.get(d, {}).items() if v == v} for d in days}
    counts, late = [len(have[d]) for d in days], [have[d].keys() for d in days if have[d]][-12:]
    def half(x):  # 平常有几个。一个数都没有的那几天不算进来：一列断供以后，接连几个 0 会把平常拉低，断供前残缺的那天就混过去了
        x = sorted(filter(None, x)) or [0]
        return (x[(len(x) - 1) // 2] + x[len(x) // 2]) / 2
    same = sorted(len(a & b) / min(len(a), len(b)) for a, b in zip(late, late[1:]))
    if same and same[len(same) // 2] <= .6:
        return list(days)  # 连板、龙虎榜这类名单，前后两天多半不是同一批，本来就忽多忽少。别的表前后两天有八成以上是同一批
    out, last, away = [], None, 0
    for n, d in enumerate(days):
        ok = counts[n] >= half(counts[max(0, n - 5):n + 6]) * STEADY
        if ok and total and last is not None:
            gone = [k for k in have[last] if k not in have[d]]
            whole, blank, none = sum(map(abs, have[last].values())), 0, 0
            for k in gone:
                if report or k in by[d]:
                    blank += abs(have[last][k])
                none += abs(have[last][k])
            ok = blank <= whole * GONE[0] and none <= whole * GONE[1] or away >= AWAY
            away = 0 if ok else away + 1
        if ok:
            out.append(d)
            last = d
    return out


def market(root, usable, shapes, items, people, known):
    """「全部股票」「全部指数」那一页要的数：{表: {"day", "days", "codes", "names", "tags", "cols": {字段: [数…]}}}，各串按 codes 的先后。
    个股的表只留在市的 A 股（两融表里还有 ETF，资金流表里还有退市的和 B 股），名字和行业在 words.json，这里不重复。
    gone 是这一天一行都没有的那几只（停牌、还没公布），记第几只。
    day 是最近一期大家都公布了的：行数不到平常一半的不算（财报刚开始公布时，最新一期只有几家）。
    顺手给每个指标记下 all：哪天、几行、几个有数。pick 写「*」的再配上全市场的一句话（_whole）。"""
    import numpy as np
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq
    spec, listed, out, rule = groups(), sorted(p[0] for p in people), {}, rules()
    ours = {}
    for i in items:
        if i.get("has") and (i.get("every") or i.get("code") and i.get("series")) and (i.get("stock") or i["table"] in spec) and shapes[i["table"]]["code"]:
            ours.setdefault((i["table"], bool(i.get("stock"))), []).append(i)
    for (table, stock), mine in ours.items():
        date, code = shapes[table]["date"], shapes[table]["code"]
        newest, cols = mine[0].get("newest") or [], list(dict.fromkeys(i["field"] for i in mine))
        own = [c[1:] for c in ((spec.get(table) or {}).get(k) or "" for k in ("names", "tag")) if c.startswith(".")]
        days, parts, most = set(), [], SHORT if newest else POINTS
        for f in reversed(usable[table]):
            if len(days) >= most and (f["last"] or "") < sorted(days)[-most]:
                break
            part = pq.read_table(f["at"], columns=list(dict.fromkeys([date, code, *cols, *newest, *own])))
            days |= {str(d) for d in part[date].unique().to_pylist()}
            parts.append(part)
        days = sorted(days)[-most:]
        rows = pa.concat_tables(parts, promote_options="default")
        rows = rows.set_column(rows.schema.get_field_index(date), date, rows[date].cast(pa.string()))
        rows = rows.filter(pc.is_in(rows[date], value_set=pa.array(days)))
        if stock:
            rows = rows.filter(pc.is_in(rows[code], value_set=pa.array(listed)))
        frame = rows.to_pandas()
        if newest:
            frame = frame.sort_values(newest, kind="stable", na_position="first").drop_duplicates([date, code], keep="last")
        if frame.duplicated([date, code]).any():
            continue  # 一个代码一天有好几行，不是一张「一行一个」的表，不给「全部」
        if not len(frame):
            continue  # 这张表里没有一只在名单上
        sizes = frame.groupby(date).size()
        full = [d for d in days if sizes.get(d, 0) * 2 >= sizes.median()]
        day = full[-1]
        last = frame[frame[date] == day].set_index(code)
        codes = listed if stock else sorted(last.index)
        last = last.reindex(codes)
        entry = dict(day=day, days=[[d, int(sizes.get(d, 0))] for d in days[-SHORT:]], rows=int(sizes[day]))
        if stock:  # 这一天一行都没有的（停牌、还没公布），和「有行、没有这个数」不是一回事
            here = set(frame[frame[date] == day][code])
            entry["gone"] = [i for i, c in enumerate(codes) if c not in here]
        if not stock:
            own_names = last[own[0]].fillna("").astype(str).tolist() if (spec[table]["names"] or "").startswith(".") else (
                _lookup(root, usable, spec[table]["names"], codes) if spec[table]["names"] else [""] * len(codes))
            words = (known.get(table) or {}).get("values", {}).get(code, {})
            entry.update(codes=codes, names=[n or words.get(c, "") for n, c in zip(own_names, codes)])
            if tag := spec[table]["tag"]:
                texts = last[tag[1:]].fillna("").astype(str).tolist() if tag.startswith(".") else _lookup(root, usable, tag, codes)
                over = tag.rsplit(".", 2)
                words = (known.get(over[0] or table) or {}).get("values", {}).get(over[-1], {})
                entry.update(tags=[words.get(t, t) for t in texts], tag=spec[table]["tag_name"])
            if (first := spec[table].get("first")) and first not in entry.get("tags", ()):  # 就是一个类别的，页面自己筛
                entry["usual"] = _usual(root, usable, shapes, first, day, entry)
        entry["cols"] = {}
        for c in cols:
            v = last[c].astype(float).to_numpy()
            entry["cols"][c] = [x if ok else None for x, ok in zip(v.tolist(), np.isfinite(v).tolist())]
        out[table] = entry
        for i in mine:
            c = i["field"]
            v = last[c].astype(float).to_numpy()
            good = v[np.isfinite(v)]
            if not len(good):
                continue
            i["all"] = dict(day=day, rows=entry["rows"], have=int(len(good)), **rule.get((table, c), {}))
            if not stock:
                i["all"].update({k: spec[table][k] for k in ("whole", "each") if spec[table].get(k)})
                i["all"].update({k: _own(spec[table].get(k) or usual, c) for k, usual in (("sort", "desc"), ("middle", "none"))})
                if first := spec[table].get("first"):
                    i["all"].update(dict(first="*", first_name=spec[table]["first_name"], first_rows=len(entry["usual"])) if "usual" in entry else dict(first=first))
                field, _, word = spec[table]["measure"].partition(":")
                if field == c:  # 「沪深300」是一个指数的名字，放到全部指数里这一列叫「收盘点位」，单位照这一列自己的
                    own = (known.get(table) or {"fields": {}})["fields"].get(c)
                    i["all"].update(measure=word, unit=(own[1] if own else "") or "—")
            if i.get("every"):
                if not stock and (first := i["all"].get("first")):  # 先看哪一类，一句话就说那一类：31 个一级行业，不是 439 个申万指数
                    keep = entry["usual"] if first == "*" else [n for n, t in enumerate(entry["tags"]) if t == first]
                else:
                    keep = range(len(codes))
                _whole(i, entry, frame, date, code, full, days, codes, keep)
    return out


def _whole(item, entry, frame, date, code, full, days, codes, keep):
    """名字说的是一种数的（市盈率、行业成交额）：全市场一句话怎么说。series 是每天的中位数或者合计，照着画走势；
    说涨跌的再记下每天几只涨、几只跌、几只没变（days），最近一天每一档几只（bars，分法和 site/js/market.js 的 splitter 一样）；
    top 是最大的那个；只有几十个的，名字和数全带上（list）。
    算哪几天：中位数、合计只用到齐的（_steady）；数涨跌几只的，最近一天到了一半以上就算上（full），不然首页的只数和日期对不上。"""
    import numpy as np
    c, told = item["field"], item["all"]
    how, keep = told.get("middle"), list(keep)
    names = entry.get("names")
    now = [(codes[n], names[n] or codes[n], entry["cols"][c][n]) for n in keep] if names else []
    if names and len(keep) <= FEW:
        way = 1 if told["sort"] == "asc" else -1
        told["list"] = [list(x) for x in sorted(now, key=lambda x: (x[2] is None, way * (x[2] or 0)))]
    if how == "top":
        best = max((x for x in now if x[2] is not None), key=lambda x: x[2], default=None)
        return item.update(day=entry["day"], count=len(keep), each=told["each"], **({"top": [best[1], best[2]]} if best else {}))
    if how not in ("mid", "sum", "updown"):
        return item.update(day=entry["day"], count=entry["rows"] if len(keep) == len(codes) else len(keep), each=told.get("each") or "只股票")
    some = frame if len(keep) == len(codes) else frame[frame[code].isin({codes[n] for n in keep})]
    each = {d: dict(zip(g[code], g[c].astype(float).to_numpy().tolist())) for d, g in some.groupby(date)}
    use = set(full if how == "updown" else _steady(days, each, how == "sum", bool(item.get("newest"))))
    by = {d: v[np.isfinite(v)] for d, v in ((d, np.array(list(x.values()), dtype=float)) for d, x in each.items()) if d in use}
    item["series"] = [[d, float(f"{(np.sum if how == 'sum' else np.median)(v):.12g}")] for d, v in sorted(by.items()) if len(v)]
    if how == "updown":
        told["days"] = [[d, int((v > 0).sum()), int((v < 0).sum()), int((v == 0).sum())] for d, v in sorted(by.items())]
        v, low, high = by[entry["day"]], [e for e in told["edges"] if e < 0], [e for e in told["edges"] if e > 0]
        side = lambda x, cuts: np.bincount(np.searchsorted(cuts, x, side="right"), minlength=len(cuts) + 1).tolist()  # 正好在界线上的归离 0 远的那一档
        told["bars"] = [*side(-v[v < 0], sorted(-e for e in low))[::-1], *([int((v == 0).sum())] if (v == 0).any() else []), *side(v[v > 0], high)]


class Missing(Stop):
    """指标清单里有的，库里找不到那张表、那一列，或者那一行：宁可这次不生成，也不悄悄少一个。"""


def wanted():
    """指标和页面几个固定位置要哪张表的哪一列：[(谁要的, 表, 列)]。生成前拿它和文件里真有的列对。"""
    out, w, spec, look = [], roles(), groups(), shapes()
    for r in _read("indicators.csv"):
        table, own = r["table"], look.get(r["table"]) or {}
        cols = [r["field"], *([] if r["pick"] == "*" else _rule(r["pick"])), own.get("date"), own.get("code")]
        out += [(r["name"], table, c) for c in cols if c]
        if (rate := YOY.get(f"{table}.{r['field']}")) and r["pick"] == "*":
            out.append((f"{r['name']}的同比", YOY_IN, rate))
        g = spec.get(table) or {}
        for at, what in ((g.get("names"), "名字"), (g.get("tag"), "类别")):
            if at:
                t, *rest = at.rsplit(".", 2)
                out += [(f"{r['name']}的{what}", t or table, c) for c in (rest if t else rest[-1:]) if c]
    s = w["stocks"]
    out += [("在市股票名单", s["table"], s[k]) for k in ("code", "name", "py", "gone", "since")]
    out += [("股票的行业", w["trade"]["table"], w["trade"][k]) for k in ("code", "name")]
    s = w["sector"]
    out += [("申万一级行业", s["table"], c) for c in (s["code"], s["class"], s["now"][0])] + [("申万一级行业", s["names"], s[k]) for k in ("key", "name")]
    out += [("申万一级行业", t, c) for t, c in w["now"].items()]
    out += [("首页", *w[k].rsplit(".", 1)) for k in ("profit", "rise", "sectors", "index")] + [(n, *at.rsplit(".", 1)) for at, n in w["keys"]]
    out += [("找名字", t, c) for b in w["books"].values() for t, code, name in b for c in (code, name)]
    return list(dict.fromkeys(out))


def build(root, shapes, fields, file_map, known, end=None):
    """返回 (finder, words, stocks, market)。shapes、fields、file_map 都按表名取；known 是 names() 的结果；end 是数据截止日。
    清单里的指标一个不能少：表名、列名换过、清单没跟着改的，在这里就停下报是哪几个。"""
    usable = {t: sorted((f for f in fs if f["rows"]), key=lambda f: (f["last"] or "", f["path"])) for t, fs in file_map.items()}
    people = stocks(root, usable)
    label = {code: name for book in ("fund", "index") for b in roles()["books"][book] for code, name in _called(root, usable.get(b[0]) or [], b)}
    label.update((code, name) for code, name, *_ in people)  # 榜单的第一名可能是股票，也可能是场内基金
    published, spec = _published(root, usable.get("eco_cal") or []), groups()
    items, gone = [], []
    for r in _read("indicators.csv"):
        table, field = r["table"], r["field"]
        own = next((f for f in fields.get(table) or [] if f["field"] == field), None)
        if own is None:
            gone.append(f"{r['name']}（{table}.{field}）")
            continue
        every = r["pick"] == "*"
        pick = {} if every else _rule(r["pick"])
        named = (known.get(table) or {"fields": {}})["fields"].get(field)
        item = dict(theme=r["theme"], name=r["name"], table=table, field=field, plain=r["plain"],
                    unit=r["unit"] or (named[1] if named else own.get("unit")) or "—", layer=r.get("layer") or "",
                    object=r["object"], **({"know": r["know"]} if r["know"] else {}), code=next(iter(pick.values())) if len(pick) == 1 and next(iter(pick)) == shapes[table]["code"] and not r["digest"] else "", alias=r["alias"].split())
        files, date = usable.get(table) or [], shapes[table]["date"]
        if not files and r.get("layer") in ("norm", "app"):
            gone.append(f"{r['name']}（{table} 里一行都没有）")
        if every:  # 说的是一种数，不是某一个：点进去就是全部
            item.update(every=True, object=(spec.get(table) or {}).get("whole") or "全部股票", **({} if table in spec or not people else {"stock": True}))  # 库里没有股票名单的，认不出哪些还在市：点进去开那张整表
        if files and {field, *pick} <= _columns(root, files):
            newest = [c for c in NEWEST if c in _columns(root, files)] if shapes[table]["kind"] == "report" else []
            if every:
                if newest:
                    item["newest"] = newest
                if (over := YOY.get(f"{table}.{field}")) and (more := usable.get(YOY_IN)) and over in _columns(root, more):
                    item["yoy"] = over  # 从名单里点进一只股票时，和去年同期比用它
            elif r["object"] and date:
                item["series"] = _series(root, files, date, field, pick, newest) or None
                if not item["series"]:
                    gone.append(f"{r['name']}（{table} 里没有 {r['pick'] or '这一列'} 的数）")
                if pick and not item["code"]:
                    item["only"] = pick   # 挑哪一行要看好几列（美债：名义收益率、10 年）：页面现读历史时照这几列挑
                if newest:
                    item["newest"] = newest  # 页面上现读更早的历史时照同一条规矩挑行
            elif r["digest"]:
                item.update(_digest(root, files, date, field, r["digest"], label, pick, shapes[table]["code"], end), each=r["each"])
                if pick:
                    item["only"] = pick
            item["has"] = True
        elif files:
            gone.append(f"{r['name']}（{table} 的文件里没有 {'、'.join(sorted({field, *pick} - _columns(root, files)))} 这一列）")
        elif r["stand"] and (stand := _stand(published, r["stand"], item["unit"])):
            item["stand"] = stand
        items.append(item)
    if gone:
        raise Missing(f"有 {len(gone)} 个指标在库里找不到：" + "、".join(gone) + "。改 config/site/indicators.csv，或者先把表补上")
    words = dict(stocks=people)
    if sw := sectors(root, usable, people):
        words["sw"] = sw
    return dict(items=items), words, sheets(root, usable, shapes, items, people), market(root, usable, shapes, items, people, known)
