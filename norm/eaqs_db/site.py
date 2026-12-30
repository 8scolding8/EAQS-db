"""站点数据（第二版计划 4.2～4.5）：eaqs site build 从数据目录、清单、状态、校验结果、运行记录生成 _site/。

看板网页只读 _site/ 和数据文件（Parquet），不依赖后台服务；放 GitHub、本机、工作站都一样。

生成三类文件（全部写相对路径；同样的输入逐字节相同：时间取自状态和运行记录，不取当前时间）：
- _site/index.json：总览（数据截止日、最近更新、最近检查、校验汇总、来源纯度、换源提示）、分类树
  （照 tushare 文档目录，顺序同数据目录）、每张表一行（列表和筛选用）、每张表的字段名、含义和单位（搜索用；
  同名字段在不同表里单位可能不同，搜索结果要写出来；单位要另说一句的字段带第四项，写依据）。每张表另有两组真实行数，首页的全库图照它画，
  不拿首尾两天连成一条线：recent 是最近 14 天每天几行，years 是每年几行（没有行的年份图上断开）。
  提醒、失败的表另有 issues：校验明细按原因归类，写明涉及哪些字段、几天、共多少、最近 14 天每天多少（原话仍在 why）；
  逐条核对过的另带 can、say、fix：还能不能用、一句大白话、怎么解决（config/site/usable.csv）。
  zeros 是判通过、但价格是零占位的行数（没有成交、只有参考价之类），页面上要说，不能让人以为避开「待核」的就行。
  判通过、但有校验项没法判的表有 unsure（哪一项、为什么），页面上不把它们说成「全查过」。来源改过旧数的表有 revised。
  几张有人人认得的数的表有 anchor（最新一天的一个数，如上证指数收盘），看的人能和手边的行情软件对。
- _site/tables/<编号>.json：详情页的元数据：概览、来源、历史区间、更新频率、最近一次更新和检查、字段、
  文件（路径、大小、行数、起止日、SHA-256）、形态和控件、修订和换源。
- _site/finder.json、words.json、stocks/00～99.json：首页「找数」用的常用指标、股票名单、每只股票的小份（eaqs_db/finder.py）。
- _site/samples/<编号>.json：最新 10 行真实数据。它是来源数据的摘录，隐私扫描按来源数据扫（ops/privacy.py）。
tushare 表的官网文档链接取自 sources/tushare_docs.json（接口名 → 文档编号）。

数据形态（我定，4.4 节；由数据目录里已有的登记项推出，190 张 tushare 表不用补登记）：
  snapshot  快照、名单：取法是 snapshot，或没有日期列。没有日期控件，样例是前 10 行
  period    月度、季度：日期列是 month（YYYYMM）或 quarter（YYYYQn）。月份或季度区间
  report    报告期：取法 by_period、主键里有代码。报告期区间 + 代码
  series    单条时间序列：主键只有日期，数值字段不超过 2 个
  wide      宽表曲线：主键只有日期，数值字段多于 2 个（例如收益率曲线），多条线
  event     事件、公告：频率是「不定期」，主键里除日期外还有别的列。公告日区间 + 代码；图表是按日计数
  panel     面板（代码 × 日期）：其余主键里除日期外还有别的列的表。日期区间 + 代码；图表先选代码
按上面的顺序判断，先符合哪条就是哪种。代码列取主键里第一个出现在 CODE_COLUMNS 里的列（顺序即优先级）。
数值字段：类型是 float、int 的字段，去掉日期列、代码列和技术列（来源把数值写成文字的表，例如 vix_index，
这里没有数值字段，图表要另行转换）。
"""
from collections import Counter
import json
import math
import re

SOFT = re.compile(r"TYPE(CODE)?$|STATUSCODE$|_ID$|CODE$|FLAG$|SIGN$|_NUMBER$|^ANN_|YEAR$", re.I)   # 存成数字的类型、编号、标识：不拿来当默认画的那一列
TECH = ("_src", "_fetched_utc", "SRC_API", "SRC_FETCH_TIME", "DB_LOAD_TIME", "CHANGE_FLAG")  # 每行都带的：贴源层两列，规范层四列（入库约定）
CODE_COLUMNS = ("ts_code", "index_code", "con_code", "symbol", "code", "o_code", "exchange_id", "exchange",
                "bank", "category", "curr_type", "market", "name")
OHLC = ("open", "high", "low", "close")
OHLC_NORM = ("S_DQ_OPEN", "S_DQ_HIGH", "S_DQ_LOW", "S_DQ_CLOSE")
SAMPLE_ROWS = 10
MAX_SAFE = 2 ** 53 - 1  # 超过它的整数写成文字，浏览器里的数才不会被改
RECENT_DAYS = 14  # 全库图右格放大的天数（日历日，到数据截止日为止）
VERSION = 1
DOC_URL = "https://tushare.pro/document/2?doc_id={}"


def _docs():
    """tushare 接口名 → 官网文档编号（sources/tushare_docs.json；出处写在文件里）。"""
    from .paths import HOME
    path = HOME / "sources" / "tushare_docs.json"
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8")).get("doc_id") or {}


def _text(v):
    if v is None:
        return None
    if isinstance(v, float) and math.isnan(v):
        return None
    return v


def shape_of(table, fields, told=None):
    """返回形态和控件配置。table 是数据目录的一行（dict），fields 是这张表的字段（按顺序的 dict 列表）。
    told 是规范层、应用层的（config/norm/shapes.csv 里写好了哪列是日期、哪列是代码、哪一种形态），不用猜。"""
    names = [f["field"] for f in fields]
    if told:
        return _told(table, fields, names, told)
    date = table.get("date")
    if date in (None, "", "无") or date not in names:
        date = None
    key = [k.strip() for k in (table.get("key") or "").split("+") if k.strip()]
    others = [k for k in key if k != date and not k.startswith("_p_")]
    code = next((c for c in CODE_COLUMNS if c in others), None)
    numeric = [f["field"] for f in fields if f.get("type") in ("float", "int")
               and f["field"] not in (date, code) and not f["field"].startswith("_")]
    if table.get("mode") == "snapshot" or date is None:
        kind = "snapshot"
    elif date in ("month", "quarter"):
        kind = "period"
    elif table.get("mode") == "by_period" and code:
        kind = "report"
    elif not others:
        kind = "series" if len(numeric) <= 2 else "wide"
    elif table.get("freq") == "不定期":
        kind = "event"
    else:
        kind = "panel"
    if kind == "snapshot":
        date = None  # 快照、名单没有日期控件（上市日期之类只是普通字段）
    date_kind = None if date is None else "month" if date == "month" else "quarter" if date == "quarter" else "day"
    ohlc = list(OHLC) if all(c in names for c in OHLC) else None
    if kind == "snapshot":
        chart = None
    elif kind == "event":
        chart = {"type": "count"}  # 按日计数
    elif kind == "wide":
        chart = {"type": "lines", "fields": numeric[:12]}
    else:
        chart = {"type": "line", "field": "close" if "close" in numeric else (numeric[0] if numeric else None)}
    if chart and ohlc:
        chart["ohlc"] = ohlc
    return dict(kind=kind, date=date, date_kind=date_kind, code=code, key=key, values=numeric,
                technical=[c for c in names if c in TECH], chart=chart)


def _told(table, fields, names, told):
    date, code, kind = told["date"] or None, told["code"] or None, told["kind"]
    key = [k for k in (table.get("key") or "").split("+") if k in names]
    numeric = [f["field"] for f in fields if f.get("type") == "float" and f["field"] not in (date, code) and f.get("how") != "暂无"]
    ohlc = list(OHLC_NORM) if all(c in names for c in OHLC_NORM) else None
    last = str(table.get("last_date") or "")
    if kind == "snapshot":
        date, chart = None, None
    elif kind == "event":
        chart = {"type": "count"}
    elif kind == "wide":
        chart = {"type": "lines", "fields": numeric[:12]}
    else:
        plain = [c for c in numeric if not SOFT.search(c)] or numeric   # 类型、编号这些存成数字的列，画出来没有意思
        chart = {"type": "line", "field": "S_DQ_CLOSE" if "S_DQ_CLOSE" in plain else (plain[0] if plain else None)}
    if chart and ohlc:
        chart["ohlc"] = ohlc
    return dict(kind=kind, date=date, date_kind=None if date is None else "month" if len(last) == 6 else "day", code=code, key=key, values=numeric,
                technical=[c for c in names if c in TECH], chart=chart)


def _tree(tables):
    """分类树：节点按数据目录里第一次出现的顺序排（数据目录本来就照 tushare 文档目录登记）。"""
    root = {"name": "", "children": [], "tables": []}
    index = {(): root}
    for t in tables:
        parts = tuple(p.strip() for p in (t["group"] or "其他").split("/") if p.strip()) or ("其他",)
        for i in range(1, len(parts) + 1):
            if parts[:i] not in index:
                node = {"name": parts[i - 1], "children": [], "tables": []}
                index[parts[:i - 1]]["children"].append(node)
                index[parts[:i]] = node
        index[parts]["tables"].append(t["api"])

    def count(node):
        node["count"] = len(node["tables"]) + sum(count(c) for c in node["children"])
        return node["count"]
    count(root)
    return root["children"]


def _json_value(v):
    """样例里的取值 → JSON：空值和 NaN 写 null，超过 2^53 的整数写成文字，时间写成 ISO 文字。"""
    if v is None:
        return None
    if isinstance(v, float):
        return None if math.isnan(v) or math.isinf(v) else v
    if isinstance(v, int) and not isinstance(v, bool):
        return v if -MAX_SAFE <= v <= MAX_SAFE else str(v)
    if hasattr(v, "isoformat"):
        return v.isoformat()
    if isinstance(v, bytes):
        return v.hex()
    return v


def _sample(root, files, shape):
    """最新 10 行：最新的分区里按日期从新到旧（同一天按主键）取 10 行；没有日期列的取前 10 行。"""
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq
    usable = [f for f in files if f["rows"]]
    if not usable:
        return None
    if shape["date"]:
        usable.sort(key=lambda f: (f["last"] or "", f["path"]))
        latest = usable[-1]["last"]
        chosen = [f for f in usable if f["last"] == latest]
    else:
        chosen = sorted(usable, key=lambda f: f["path"])[:1]
    table = pa.concat_tables([pq.read_table(f["at"]) for f in chosen], promote_options="default")
    if shape["date"]:
        keys = [(shape["date"], "descending")] + [(k, "ascending") for k in shape["key"]
                                                     if k != shape["date"] and k in table.column_names]
        table = table.take(pc.sort_indices(table, sort_keys=keys, null_placement="at_end"))
    table = table.slice(0, SAMPLE_ROWS)
    columns = table.column_names
    rows = [[_json_value(r[c]) for c in columns] for r in table.to_pylist()]
    return {"columns": columns, "rows": rows, "files": [f["path"] for f in chosen],
            "order": "按日期从新到旧" if shape["date"] else "文件里的前 10 行"}


def _window(end):
    """最近 14 天的日期（8 位文字，从早到晚）；没有截止日时为空。"""
    from datetime import date, timedelta
    if not (end and len(end) == 8 and end.isdigit()):
        return []
    last = date(int(end[:4]), int(end[4:6]), int(end[6:]))
    return [(last - timedelta(days=RECENT_DAYS - 1 - i)).strftime("%Y%m%d") for i in range(RECENT_DAYS)]


def _recent(root, files, shape, window):
    """最近 14 天每天几行（按这张表自己的日期列数）；没有日期列、日期不到天、这段时间没有行时返回 None。"""
    import pyarrow.compute as pc
    import pyarrow.parquet as pq
    if not window or shape["date_kind"] != "day":
        return None
    count = Counter()
    for f in files:
        if not f["rows"] or not f["last"] or f["last"] < window[0]:
            continue
        column = pq.read_table(f["at"], columns=[shape["date"]]).column(0)
        for item in pc.value_counts(column).to_pylist():
            count[str(item["values"])] += item["counts"]
    out = [count.get(d, 0) for d in window]
    return out if any(out) else None


def _years(files):
    """每年几行：[[年, 行数], …]，按文件算（带日期的表一年一个文件）。有文件跨年、没有日期时返回 None。"""
    count = Counter()
    for f in files:
        if not f["rows"]:
            continue
        if not f["first"] or not f["last"] or f["first"][:4] != f["last"][:4]:
            return None
        count[int(f["first"][:4])] += f["rows"]
    return [[y, n] for y, n in sorted(count.items())] or None


# 校验规则 → 页面上的原因分类（一张表可以占几类；没列到的规则直接用规则名）
REASONS = {"活跃代码末日": "没到最后一天", "最新日期不落后": "没到最后一天", "交易日齐全": "缺交易日", "期数连续": "缺期数",
           "板块成分核对": "成分对不上", "主键不重复": "重复行"}


def _reason_kind(issue):
    rule, text = issue.get("rule") or "其他", issue.get("reason") or ""
    if rule == "取值范围":
        if "未披露" in text:
            return "没披露"  # 编制方就没给，来源填的 0：原因是知道的，不算「待核」
        return "占比越界" if "占比" in text else "零价" if "零" in text else rule
    return REASONS.get(rule, rule)


def _entries(check, details):
    """校验明细逐条。同一类超过 10 天时，校验程序把逐日的合成一条（period 写成「甲 至 乙」，n 是条数、不再是行数），
    逐条的在 _log/check-details.json 里：这种要换回逐条，不能拿条数当行数。"""
    out = []
    for i in check.get("issues") or []:
        if " 至 " in str(i.get("period") or "") and (details or {}).get(i.get("rule")):
            out += details[i["rule"]]
        else:
            out.append(i)
    return out


def _issues(entries, window, last=None, expired=0):
    """提醒、失败的明细按原因归类：[{kind, level, fields, n: 共多少, k: 几天, days: [[日期, 数量], …]}]，按第一次出现的顺序。
    同一类同一天有几条（例如分字段各记一条）时取最大的那个，不相加，免得同一行数两遍；没有数量的记 0。
    days 只留最近 14 天的和不按天的（报告期），全量以后不会越来越长。expired：没到最后一天的代码里，有几个是已经到期的合约。"""
    out = {}
    for i in entries:
        if i.get("level") not in ("WARN", "FAIL"):
            continue
        kind = _reason_kind(i)
        if kind == "缺交易日" and last and str(i.get("period") or "") > last:
            kind = "没到最后一天"  # 缺的都在库里最后一天之后：就是还没更新到，不说两遍
        item = out.setdefault(kind, {"kind": kind, "level": i["level"], "fields": [], "days": {}})
        if i["level"] == "FAIL":
            item["level"] = "FAIL"
        for f in (i.get("field") or "").split(","):
            if f and f not in item["fields"]:
                item["fields"].append(f)
        day = str(i.get("period") or "")
        item["days"][day] = max(item["days"].get(day, 0), i.get("n") or 0)
    done = []
    for v in out.values():
        days = sorted(v["days"].items())
        near = [[d, n] for d, n in days if not window or len(d) != 8 or d >= window[0]] or [[d, n] for d, n in days[-1:]]
        item = dict(v, n=sum(n for _, n in days), k=len(days), days=near[-RECENT_DAYS:])
        if expired and v["kind"] == "没到最后一天":
            item["expired"] = min(expired, item["n"])
        done.append(item)
    return done


def _zeros(entries):
    """判通过、但价格或金额是零占位的行数（同一天分字段记几条时取最大的）。"""
    days = {}
    for i in entries:
        if i.get("level") == "OK" and i.get("rule") == "取值范围" and "零" in (i.get("reason") or ""):
            key = (i.get("period"), (i.get("reason") or "").split("，")[0])
            days[key] = max(days.get(key, 0), i.get("n") or 0)
    return sum(days.values())


# 合约会到期的行情表 → 登记到期日的表：到期以后没有行情是正常的，不能说成「数据没到最后一天」
CONTRACTS = {"opt_daily": ("opt_basic", "delist_date"), "fut_daily": ("fut_basic", "delist_date")}


def _expired(root, api, file_map, window, end):
    """最近 14 天有过行情、但没到最后一天的代码里，有几个是已经到期的合约。"""
    import pyarrow.compute as pc
    import pyarrow.parquet as pq
    if api not in CONTRACTS or not window:
        return 0
    basic, column = CONTRACTS[api]
    last = {}
    for f in file_map.get(api, []):
        if f["rows"] and f["last"] and f["last"] >= window[0]:
            t = pq.read_table(f["at"], columns=["ts_code", "trade_date"]).group_by("ts_code").aggregate([("trade_date", "max")])
            for code, day in zip(t["ts_code"].to_pylist(), t["trade_date_max"].to_pylist()):
                last[code] = max(last.get(code, ""), day)
    late = {c for c, d in last.items() if window[0] <= d < end}
    out = {}
    for f in file_map.get(basic, []):
        if f["rows"] and late:
            t = pq.read_table(f["at"], columns=["ts_code", column])
            t = t.filter(pc.less_equal(t[column], end))
            out.update(zip(t["ts_code"].to_pylist(), t[column].to_pylist()))
    return len(late & set(out))


# 日期、代码、名称本来就没有单位，登记里也是「未注明」，照抄会让人以为缺了东西；存成文字的数（限额、报价、今值……）才照写
_TEXT_NUMBER = re.compile(r"价(位|$)|[今前]值$|预测值$|量($|（)|限额$|上限$|涨跌幅$|波幅$|幅度$|预报$|倍数$|次数$")


_ID = re.compile(r"(?<![\w.])[a-z][a-z0-9_]*(?![\w.(])")


def _say(note, called):
    """说明里提到同一张表别的列时，写那一列的名字：fin_balance+sec_balance → 融资余额+融券余额。认不出的（别的表的列、专有名词）照原样。"""
    return _ID.sub(lambda m: called.get(m.group(), m.group()) if len(m.group()) > 2 else m.group(), note)


def _named(fields, known):
    """字段的名字、单位、说明换成核过的（config/site/names.csv，known 是这张表的那一份）；登记的原文留在 meaning。
    没核到的字段：文字类的「未注明」写成「—」，其余照登记写。返回新的列表，不改传进来的。"""
    out, called = [], {k: v[0] for k, v in known["fields"].items() if v[0]} if known else {}
    for f in fields:
        own = known["fields"].get(f["field"]) if known else None
        if own:
            f = dict(f, name=own[0], unit=own[1] or "—", **({"note": _say(own[2], called)} if own[2] else {}))
            if known["values"].get(f["field"]):
                f["values"] = known["values"][f["field"]]  # 存成代码的列：每个代码说的是什么
        elif f.get("unit") == "未注明" and f.get("type") == "str" and not _TEXT_NUMBER.search(f.get("meaning") or ""):
            f = dict(f, unit="—")
        out.append(f)
    return out


def _unsure(entries, meta):
    """判通过、但没法判的校验项：[{rule, why}]。原话写明「未判」「不确认」的照原话；
    周、月、季的表库里只有一期时，「期数连续」没有第二期可比，也算没法判。"""
    out = {}
    for i in entries:
        if i.get("level") == "OK" and any(w in (i.get("reason") or "") for w in ("未判", "不确认")):
            out.setdefault(i.get("rule") or "其他", i["reason"])
    first, last, freq = meta.get("first_date"), meta.get("last_date"), meta.get("freq")
    one = {"周": lambda a, b: a[:6] == b[:6] and int(b[-2:]) - int(a[-2:]) < 5, "月": lambda a, b: a[:6] == b[:6],
           "季": lambda a, b: a == b}.get(freq)
    if one and first and last and one(first, last):
        out.setdefault("期数连续", "库里只有一期，没有第二期可比")
    return [dict(rule=k, why=v) for k, v in out.items()]


# 人人认得、能和行情软件当场对上的数：表 → 名称、日期列、数值列、单位、取哪一行（列, 值）；没写取哪一行的把当天各行相加
ANCHORS = {
    "AIndexEODPrices": dict(label="上证指数收盘", date="TRADE_DT", field="S_DQ_CLOSE", unit="点", pick=("S_INFO_WINDCODE", "000001.SH")),
    "AShareEODPrices": dict(label="平安银行收盘", date="TRADE_DT", field="S_DQ_CLOSE", unit="元", pick=("S_INFO_WINDCODE", "000001.SZ")),
    "EA_AShareMarginMarket": dict(label="融资融券余额", date="TRADE_DT", field="TOTAL_BALANCE", unit="元"),
    "index_daily": dict(label="上证指数收盘", date="trade_date", field="close", unit="点", pick=("ts_code", "000001.SH")),
    "daily": dict(label="平安银行收盘", date="trade_date", field="close", unit="元", pick=("ts_code", "000001.SZ")),
    "margin": dict(label="融资融券余额", date="trade_date", field="rzrqye", unit="元"),
    "shibor": dict(label="隔夜 Shibor", date="date", field="on", unit="%"),
    "eastmoney.cn_bond_10y": dict(label="10 年期国债收益率", date="trade_date", field="yield_10y", unit="%"),
}


def _anchor(root, api, files):
    """这张表最新一天的那个数；文件、列或那一行不在时返回 None（不猜）。"""
    import pyarrow.compute as pc
    import pyarrow.parquet as pq
    rule = ANCHORS.get(api)
    usable = [f for f in files if f["rows"] and f["last"]]
    if not rule or not usable:
        return None
    path = max(usable, key=lambda f: (f["last"], f["path"]))["at"]
    want = [rule["date"], rule["field"]] + ([rule["pick"][0]] if rule.get("pick") else [])
    if not set(want) <= set(pq.read_schema(path).names):
        return None
    table = pq.read_table(path, columns=want)
    if rule.get("pick"):
        table = table.filter(pc.equal(table[rule["pick"][0]], rule["pick"][1]))
    if not table.num_rows:
        return None
    day = pc.max(table[rule["date"]]).as_py()
    values = table.filter(pc.equal(table[rule["date"]], day))[rule["field"]].to_pylist()
    if not values or any(v is None or v != v for v in values):
        return None
    return dict(label=rule["label"], field=rule["field"], date=str(day), value=sum(values), unit=rule["unit"])


def _filled(fields, plain, ways, layout):
    """规范层、应用层的列：名字、单位照结构表，另写清每列怎么来的（how：直接取、换算、计算、固定值、自编、暂无、公共）和一句说明。"""
    out = []
    for f in fields:
        way = ways.get(f["field"]) or dict(how="公共", src=COMMON_SAY.get(f["field"], ""), api=[])
        how, src, api = way["how"], way.get("src") or "", "、".join(way.get("api") or [])
        note = {"直接取": f"直接取自 {src}" if not api or "." in src else f"直接取自 {api} 的 {src}", "换算": src, "计算": src or "算出来的", "固定值": f"固定写：{src}",
                "自编": f"自己编的：{src}", "暂无": "来源里没有这个数，留着位置", "公共": src}.get(how, src)
        note = "。".join(x.strip().rstrip("：。") for x in ((way.get("memo") if how == "暂无" and way.get("memo") else note), way.get("memo") if how != "暂无" else "", way.get("sure")) if x)
        item = dict(f, name=f.get("meaning") or f["field"], how=how, note=note or None, **({"api": way.get("api")} if way.get("api") else {}))
        if plain and plain["values"].get(f["field"]):
            item["values"] = plain["values"][f["field"]]
        out.append(item)
    return out


COMMON_SAY = {"SRC_API": "这一行从哪几个来源接口来", "SRC_FETCH_TIME": "从来源抓取的时间（UTC）", "DB_LOAD_TIME": "转进规范层的时间（UTC）", "CHANGE_FLAG": "新增、修改、来源撤掉；来源撤掉的行还留着，看数时不显示"}


def _row(shape, fields):
    """一行是什么，照主键说：一个代码一天。"""
    names = {f["field"]: f.get("name") or f["field"] for f in fields}
    if not shape["key"]:
        return ""
    return "一行一个：" + " + ".join(names.get(k, k) for k in shape["key"][:4]) + ("…" if len(shape["key"]) > 4 else "")


def _links(layout, extra):
    """每张表从哪几张来（from）、被哪几张用到（into）；来源表整张没进规范层的，写为什么。"""
    lost = {r["api"]: r for r in layout["left"] if r["part"] == "整张表"}
    out = {}
    for name, x in extra.items():
        item = {"big": x.get("big"), "small": x.get("small")}
        if x.get("layer") == "贴源层":
            item["into"] = x.get("into") or []
            if name in lost:
                item["left"] = lost[name]["why"]
        else:
            item.update({"from": x.get("apis") or [], "into": x.get("into") or [], "own": bool(x.get("own"))})
        out[name] = item
    return out


def _big(entries, extra):
    """规范层的 11 个大类：[{name, count, small: [{name, tables}]}]，照结构表的顺序。"""
    out = {}
    for e in entries:
        if e["layer"] == "规范层":
            out.setdefault(e["big"], {}).setdefault(e["small"], []).append(e["id"])
    return [dict(name=b, count=sum(map(len, v.values())), small=[dict(name=k, tables=x) for k, x in v.items()]) for b, v in out.items()]


def _tracked(more, check, found, stopped=False):
    """规范层、应用层每张表的行踪：什么时候从来源抓的、什么时候转进来的、这次加了几行、来源撤掉几行。试算的表只转过一次。"""
    visits, trial = more.get("visits") or [], more.get("stage") != "正式"
    last = next((v for v in visits if v.get("add") is not None), None)
    entry = dict(asked=more.get("fetched"), via="", changed=more.get("loaded"), moved={k: last.get(k) for k in ("add", "edit", "drop")} if last else None, due=check.get("expected_last"),
                 late=any(i.get("rule") == "最新日期不落后" and i.get("level") != "OK" for i in found), skip=("来源已经停更，转过一次就不用再更新" if stopped else "试算的表：转过一次，还没有每天更新") if trial and more.get("layer") == "规范层" else "")
    checks, from_ = list(more.get("done") or []), [i for i in check.get("carried") or [] if i.get("from")]
    if from_:   # 有提醒的表，「查了哪几项」里要有对得上的一项没过
        checks.append(dict(name="来源表自己有没有问题", result="bad", say=f"{'、'.join(dict.fromkeys(i['from'] for i in from_))} 有 {len(from_)} 条提醒，这张表也受影响"))
    return entry, dict(visits=visits, checks=checks)


def _standby(root, manifest, failover):
    """登记的备用源：平时不进数据目录（计划 3.1），「数据来源」页从这里列出待命还是换源中、备用库里有哪段。
    登记表读不了（不合规）时给空表：闸门在别处拦，站点照常生成。"""
    try:
        from sources import load
        reg = load(root=root)
    except Exception:
        return []
    active = {f.get("standby") for f in failover.values()}
    out = []
    for ident in reg.standby():
        item = reg.get(ident)
        parts = [m for m in manifest if m["api"] == ident and m["path"].startswith("standby/")]
        out.append(dict(id=ident, name=item.get("name"), backs=item.get("backs"), source=reg.source_name(item["source"]),
                        visibility=item.get("visibility"), state="换源中" if ident in active else "待命",
                        rows=sum(m["rows"] or 0 for m in parts), files=len(parts),
                        first=min((m["first_date"] for m in parts if m["first_date"]), default=None),
                        last=max((m["last_date"] for m in parts if m["last_date"]), default=None)))
    return out


def _receipts(root):
    """每张表最近一次更新：取最近一次包含这张表的更新报告（_log/reports），加上该次运行的回执（_log/updates）。"""
    from .files import load
    found = {}
    reports = sorted((root / "_log/reports").glob("*.json"), key=lambda p: int(p.stem) if p.stem.isdigit() else -1)
    for path in reversed(reports):
        report = load(path, {}) or {}
        for api, item in (report.get("tables") or {}).items():
            if api in found or not isinstance(item, dict):
                continue
            receipt = load(root / "_log/updates" / path.stem / f"{api}.json", {}) or {}
            stats = receipt.get("stats") or {}
            found[api] = dict(
                run_utc=report.get("utc"), mode=report.get("mode"), end=report.get("end"),
                run_ok=report.get("ok"), state=item.get("state"), tier=item.get("tier"),
                quality=item.get("quality"), reason=item.get("reason") or "", calls=item.get("calls"),
                secs=item.get("secs"), added=item.get("added"), changed_cells=item.get("changed"),
                withdrawn=item.get("withdrawn"), finished_utc=receipt.get("finished_utc"),
                as_of=receipt.get("as_of"), rows=stats.get("rows"))
    for path in sorted((root / "_log/ingest").glob("*.json")):
        receipt = load(path, {}) or {}
        api = receipt.get("dataset") or path.stem
        found[api] = dict(run_utc=receipt.get("utc"), mode="文件入库（eaqs ingest）", state="done",
                          rows=receipt.get("rows"), first_date=receipt.get("first_date"),
                          last_date=receipt.get("last_date"),
                          original_files=[{k: f.get(k) for k in ("name", "kind", "bytes", "sha256")}
                                          for f in receipt.get("files") or []])
    return found


def _revisions(root):
    """来源改过的历史数据（修订记录）：每张表按种类计数，加最近一次的时间。"""
    import pyarrow.parquet as pq
    path = root / "_log/revisions.parquet"
    out = {}
    if not path.is_file():
        return out
    t = pq.read_table(path, columns=["api", "utc", "kind", "field"]).to_pylist()
    for r in t:
        item = out.setdefault(r["api"], {"total": 0, "kinds": Counter(), "last_utc": None, "old": 0, "old_utc": []})
        item["total"] += 1
        item["kinds"][r["kind"] or ""] += 1
        # 真正动了旧数的：改值、撤回。第一次取到的新一天（added）、每天跟着变的计算截至日（end_date）不算
        if r["kind"] == "removed" or (r["kind"] == "changed" and r["field"] != "end_date"):
            item["old"] += 1
            item["old_utc"].append(r["utc"] or "")
        if r["utc"] and (item["last_utc"] is None or r["utc"] > item["last_utc"]):
            item["last_utc"] = r["utc"]
    return {k: {"total": v["total"], "old": v["old"], "kinds": dict(sorted(v["kinds"].items())), "last_utc": v["last_utc"],
                "old_utc": v["old_utc"]} for k, v in out.items()}


def ready(root):
    """生成站点数据要的输入都在（数据目录、清单、状态）。"""
    return all((root / p).is_file() for p in ("catalog/tables.parquet", "catalog/fields.parquet",
                                              "_manifest/manifest.parquet", "_status/status.json"))


def build(root, out=None):
    """生成 _site/：正开着草稿（eaqs_db/swap.py）就写进草稿，不然直接写；out 可另指（测试用）。返回摘要。只读数据根里的生成物和数据文件，只写 _site/。"""
    import pyarrow.parquet as pq
    from . import finder, norm, swap
    from .files import load, save as write
    from .track import Tracker
    draft = swap.now(root) if out is None else None
    see = lambda rel: swap.see(root, rel)
    tables = pq.read_table(see("catalog/tables.parquet")).to_pylist()
    fields = pq.read_table(see("catalog/fields.parquet")).to_pylist()
    manifest = pq.read_table(see("_manifest/manifest.parquet")).to_pylist()
    status = load(see("_status/status.json"), {}) or {}
    checks = load(see("_log/checks.json"), {}) or {}
    details = load(see("_log/check-details.json"), {}) or {}
    extra = load(see("_log/norm-extra.json"), {}) or {}   # 每张表在哪一层、正式还是试算、从哪几张来（eaqs_db/norm.py 写的）
    layout, told = norm.structure(), norm.shapes()
    # 贴源层的记录在两处：试跑那一套、下完历史每天更新的那一套（10 张）
    here, far = root / "trial", norm.other()
    receipts = {**{k: v for k, v in _receipts(here).items() if k not in norm.DAILY}, **{k: v for k, v in _receipts(far).items() if k in norm.DAILY}}
    revisions = {**{k: v for k, v in _revisions(here).items() if k not in norm.DAILY}, **{k: v for k, v in _revisions(far).items() if k in norm.DAILY}}
    trackers = {False: Tracker(here), True: Tracker(far)}
    docs = _docs()
    by_status = {t["api"]: t for t in status.get("tables") or []}
    # 状态页的换源记录按 dataset 记（overview.status）；原先按 api 取，详情页的换源提示条出不来（S9 换源演练查出）
    failover = {f.get("dataset"): f for f in status.get("failover") or [] if isinstance(f, dict)}

    field_map = {}
    for f in sorted(fields, key=lambda f: (f["api"], f["ordinal"])):
        field_map.setdefault(f["api"], []).append(
            {k: _text(f.get(k)) for k in ("field", "type", "meaning", "unit", "default", "all_null", "source_field")})
    file_map = {}
    for m in sorted(manifest, key=lambda m: m["path"]):
        file_map.setdefault(m["api"], []).append(
            dict(path=m["path"], bytes=m["bytes"], rows=m["rows"], first=m["first_date"], last=m["last_date"],
                 sha256=m["sha256"] or None, at=norm.place(root, m["path"])))

    known, said = finder.names(), finder.usable()
    end = (status.get("last_update") or {}).get("end") or (status.get("last_check") or {}).get("end")
    window = _window(end)
    out = root / "_site" if out is None else out
    save = (lambda path, obj: draft.save(path.relative_to(root).as_posix(), obj)) if draft else write
    entries, search, written, shapes = [], {}, set(), {}
    links = _links(layout, extra)
    levels = Counter()
    for t in tables:
        api = t["api"]
        meta = {k: _text(v) for k, v in t.items()}
        plain = known.get(api) or {}
        more = extra.get(api) or {}
        mine = field_map[api] = _named(field_map.get(api, []), plain) if more.get("layer") == "贴源层" else _filled(field_map.get(api, []), plain, norm.fields_of(api, layout), layout)
        shape = shapes[api] = shape_of(meta, mine, told.get(api))
        near = window if not more.get("until") or not window else _window(more["until"])   # 停在试跑那天的表，最近 14 天照它自己那天往回数
        files = file_map.get(api, [])
        check = checks.get(api) or {}
        found = _entries(check, details.get(api) if isinstance(details, dict) else None)
        st = by_status.get(api) or {}
        level = check.get("level") or st.get("check") or "—"
        levels[level] += 1
        reason = check.get("reason") or st.get("check_detail") or ""
        group = [p.strip() for p in (meta.get("group") or "其他").split("/") if p.strip()]
        entry = dict(
            id=api, name=meta.get("name"), group=group, role=meta.get("role"), source=meta.get("source"),
            source_id=meta.get("source_id"), freq=meta.get("freq"), kind=shape["kind"],
            availability=meta.get("availability"), start=meta.get("start"), first=meta.get("first_date"),
            last=meta.get("last_date"), rows=meta.get("rows") or 0, files=len(files),
            bytes=sum(f["bytes"] for f in files), check=level, visibility=meta.get("visibility"),
            fields=len(mine), failover=bool(failover.get(api)), layer=more.get("layer"), stage=more.get("stage"), long=bool(more.get("long")), theme=(told.get(api) or {}).get("theme"),
            **links.get(api, {}))
        if near != window:
            entry["window"] = near
        if more.get("layer") != "贴源层":
            entry["empty"] = sum(f.get("how") == "暂无" for f in mine)   # 结构里留了位置、现在没有数的列
            entry.update(fetched=more.get("fetched"), loaded=more.get("loaded"), gone=more.get("gone"), row=(norm.APPS.get(api) or {}).get("row") or _row(shape, mine))
        if plain.get("name"):
            entry["name"], entry["row"] = plain["name"], plain["row"] or entry.get("row")  # 大白话的表名，和「一行是什么」；登记的名字留在 catalog.name
        if level not in ("OK", "未下载") and reason:
            entry["why"] = reason  # 提醒、失败的原因原文（目录和「数据质量」页直接显示，不用再读详情）
            entry["issues"] = [dict(i, **(said.get((api, i["kind"])) or (said.get(("*", i["kind"])) if i["level"] == "WARN" else None) or {}))  # 没通过的只认逐表登记的说明，级别照旧是「没通过」
                               for i in _issues(found, near, meta.get("last_date"), _expired(root, api, file_map, near, end))] + (check.get("carried") or [])   # 来源表带过来的（eaqs_db/carried.py），说法已经写好
        if _zeros(found):
            entry["zeros"] = _zeros(found)
        unsure = _unsure(found, meta) if check.get("own", level) == "OK" else []
        if unsure:
            entry["unsure"] = unsure
        anchor = None if failover.get(api) else _anchor(root, api, files)
        if anchor:
            entry["anchor"] = anchor
        if (revisions.get(api) or {}).get("old"):
            entry["revised"] = revisions[api]["old"]  # 来源改过或撤回的旧数，取过这张表的人要知道
        if meta.get("backup") and meta["backup"] != "无":
            entry["backup"] = meta["backup"]  # 登记的备用源（待命，平时不用；「数据来源」页列出）
        recent = _recent(root, files, shape, near)
        if recent:
            entry["recent"] = recent
        years = _years(files) if shape["date"] else None
        if years:
            entry["years"] = years
        if more.get("layer") == "贴源层":
            took, track = trackers[api in norm.DAILY].table(api, meta, files, check, found, entry.get("issues") or [])
            if api not in norm.DAILY and meta.get("rows"):
                took["skip"] = "每天的更新现在只取 10 张来源表，这张停在试跑那次"
        else:
            took, track = _tracked(more, check, found, meta.get("freq") == "停更")
        if mine_bad := [i for i in check.get("carried") or [] if not i.get("from")]:
            track["checks"].append(dict(name="人工核对过的坏数", result="bad", say=f"查出 {len(mine_bad)} 条，都写在「能不能用」里"))
        if meta.get("freq") == "停更":
            took["late"] = False      # 来源早就没有新数了，不算「该到没到」
        entry.update(took)  # asked、via、changed、moved、due、late、skip（eaqs_db/track.py）
        entries.append(entry)
        search[api] = [[f["field"], f.get("name") or f.get("meaning") or "", "" if f.get("unit") in (None, "—") else f["unit"]]
                       for f in mine if f.get("how") not in ("暂无", "公共")]
        if more.get("layer") != "贴源层" and norm.single(shape, files):
            shape = dict(shape, one=True)
        detail = dict(
            version=VERSION, id=api, entry=entry, catalog=meta, shape=shape, fields=mine, files=[{k: v for k, v in f.items() if k != "at"} for f in files],
            share=more.get("share") or None, by_code=norm.by_code_of(root, api), redo=more.get("redo"), when=(layout["norm"].get(api) or {}).get("freq"), key_text=(layout["norm"].get(api) or {}).get("key"),
            doc=DOC_URL.format(docs[api]) if meta.get("source_id") == "tushare" and api in docs else None,
            check=dict(level=level, reason=reason,
                       issues=(check.get("issues") or []) + [dict(level=i["level"], rule=f"来源表 {i['from']}：{i['kind']}" if i.get("from") else f"人工核对：{i['kind']}", period="", reason=i["say"], field=",".join(i["fields"]), n=i["n"]) for i in check.get("carried") or []], expected_last=check.get("expected_last"),
                       empty_units=check.get("empty_units"), checked_utc=meta.get("checked_utc")),
            update=receipts.get(api), backfill=st.get("backfill"),
            revisions={k: v for k, v in revisions[api].items() if k != "old_utc"} if api in revisions else None,
            revised_cells_30d=st.get("revised_cells_30d"), failover=failover.get(api), track=track)
        if parts := norm.by_code_parts(root, api):
            detail["by_code_parts"] = parts
        save(out / "tables" / f"{api}.json", detail)
        written.add(f"tables/{api}.json")
        sample = _sample(root, files, shape)
        if sample:
            save(out / "samples" / f"{api}.json", dict(version=VERSION, id=api, **sample))
            written.add(f"samples/{api}.json")

    summary = status.get("summary") or {}
    last_update = status.get("last_update") or {}
    index = dict(
        version=VERSION,
        generated_from=dict(status_utc=status.get("generated_utc"), check_utc=(status.get("last_check") or {}).get("utc")),
        summary=dict(
            tables=len(entries), with_data=sum(1 for e in entries if e["rows"]),
            rows=summary.get("rows"), levels=dict(sorted(levels.items())),
            data_end=end, window=window, revised_since=min((u for v in revisions.values() for u in v["old_utc"] if u), default=None),
            last_update=dict(utc=last_update.get("utc"), end=last_update.get("end"), ok=last_update.get("ok"),
                             calls=last_update.get("calls"), secs=last_update.get("secs"),
                             revised_cells=last_update.get("revised_cells"), fails=last_update.get("fails")),
            last_check=status.get("last_check"), purity=status.get("purity"),
            roles=dict(sorted(Counter(e["role"] or "" for e in entries).items())),
            failover=[f.get("notice") for f in failover.values() if f.get("notice")],
            standby=_standby(root, manifest, failover),
            bytes=status.get("data_root_bytes"),
            layers={k: dict(tables=sum(e["layer"] == k for e in entries), rows=sum(e["rows"] for e in entries if e["layer"] == k), stage=dict(Counter(e["stage"] for e in entries if e["layer"] == k)), long=sum(e["long"] for e in entries if e["layer"] == k))
                    for k in ("规范层", "贴源层", "应用层")},
            trial_end=norm.TRIAL_END),
        runs=(status.get("runs") or [])[-30:],
        tree=_tree([t for t in tables if (extra.get(t["api"]) or {}).get("layer") == "贴源层"]), big=_big(entries, extra), tables=entries, fields=search,
        left=layout["left"], roles={**finder.roles(), "groups": finder.books()}, moved=finder.moved())
    found, words, stocks, market = finder.build(root, shapes, field_map, file_map, known, end)
    for name, part in {"finder.json": found, "words.json": words, **{f"stocks/{k}.json": v for k, v in stocks.items()},
                       **{f"market/{k}.json": v for k, v in market.items()}}.items():
        save(out / name, dict(version=VERSION, **part))
        written.add(name)
    # 总目录最后写：网页和 ops/faults.py 都凭它认「看板换上新数据了」，它先写，中途出错或正好有人打开，就是新目录配旧数
    save(out / "index.json", index)
    written.add("index.json")
    stale = [p for p in out.rglob("*") if p.is_file() and p.relative_to(out).as_posix() not in written]
    for p in stale:  # 已经不在数据目录里的表，旧的站点文件删掉
        draft.gone(p.relative_to(root).as_posix()) if draft else p.unlink()
    return dict(tables=len(entries), samples=sum(1 for w in written if w.startswith("samples/")),
                removed=len(stale), bytes=sum((see(f"_site/{w}") if draft else out / w).stat().st_size for w in written))


def main(root):
    """eaqs site build。返回退出码，最后一行按约定（ops/protocol.py）。"""
    import time
    from . import swap
    from .files import Lock
    began = time.monotonic()
    if not ready(root):
        print("EAQS HUMAN: E401 数据根里缺数据目录、清单或状态文件（catalog/、_manifest/、_status/），"
              "先运行一次 eaqs check 或 eaqs update", flush=True)
        return 4
    lock = Lock(root)
    try:
        lock.__enter__()
    except RuntimeError as exc:  # 写锁被占
        print(f"EAQS HUMAN: E300 数据根的写锁被占（{exc}），等正在跑的更新结束后再生成站点数据", flush=True)
        return 4
    try:
        with swap.drafting(root) as draft:
            out = build(root)
            draft.commit()
        swap.fold(root)
    except Exception as exc:  # 重建失败（E500 找人）：网页照旧读上一次生成的站点数据；最后一行仍按约定，不是一屏报错
        print(f"EAQS HUMAN: E500 站点数据生成失败（{type(exc).__name__}：{exc}），看板还是上一次生成的",
              flush=True)
        return 4
    finally:
        lock.__exit__(None, None, None)
    print(f"EAQS OK site 站点数据已生成：{out['tables']} 张表，样例 {out['samples']} 张，"
          f"共 {out['bytes'] / 1e6:.1f} MB，用时 {time.monotonic() - began:.1f} 秒"
          + (f"，删掉旧文件 {out['removed']} 个" if out["removed"] else ""), flush=True)
    return 0
