"""规范层看板的数据侧：贴源层、规范层、应用层三层的表登记成一份目录，算应用层的表，逐张检查。

数据在哪（config/norm/places.json）：
- data/norm/<表>/        规范层里还在试算的表（各来源接口 2026-12-17 前后那次试跑的数据转出来的），一张一个文件；
- 正式的 7 张不抄，直接读 qe/data/norm-pilot/表/<表>/（每天更新的程序写在那里）；
- data/raw/…             贴源层试跑的表；下完全部历史的 10 张不抄，直接读 qe/data/eaqs-full/；
- 补过历史、还没有每天更新的（places.json 的 long），文件也在 data/norm、data/raw，登记时多写一个 long；
- data/app/<表>/         应用层：看板要用、规范层里没有现成的几个数，由这里从规范层算出来。
表名就是数据集编号：规范层照结构表（AShareEODPrices），应用层都以 APP_ 开头，贴源层照旧是接口名（daily）。

register(root) 写 catalog/、_manifest/、_status/、_log/checks.json，格式和原来的一样，site.py、finder.py 照旧读；多出来的几项：
layer（规范层、贴源层、应用层）、stage（正式、试算、原样）、big / small（大类、小类）、apis（来源接口）、until（这张表停在哪天的那次试跑）。
检查只记查到的问题，查不了的不写通过。正式的大表只查最近两年的文件（全查要读 4 GB），页面上写明。
来源表查出来的问题，还留在规范表、应用表里的，也写到它们身上（eaqs_db/carried.py）。

main(root) 是 board.py refresh：文件齐不齐 → 应用层 → 登记检查 → 和上次比少没少（eaqs_db/guard.py）→ 按股票另存 → 网页数据，
全部写在草稿里，都查过了才一次换上（eaqs_db/swap.py）。哪一步停下，看板都还是完整的上一版。
"""
from collections import defaultdict
import csv
import json
import os
from pathlib import Path
import re
import shutil

from . import swap
from .paths import HOME

CONFIG = HOME / "config" / "norm"
PLACES = json.loads((CONFIG / "places.json").read_text(encoding="utf-8")) if (CONFIG / "places.json").is_file() else {}
COMMON = ("SRC_API", "SRC_FETCH_TIME", "DB_LOAD_TIME", "CHANGE_FLAG")
GONE = "来源撤掉"          # CHANGE_FLAG 写它的行：来源后来撤掉了，行还留着，看数和算数都不要
TRIAL_END = "20261217"     # 试跑的数据到这天
FORMAL, DAILY = set(PLACES.get("formal") or ()), set(PLACES.get("daily") or ())
LONG = set(PLACES.get("long") or ())   # 还没有每天更新、但本机已有的历史都补进来了：页面上不说「只有最近一小段」。stage 照旧是试算、试跑
SCAN = 2                   # 正式的大表查最近几个文件


class Stop(ValueError):
    """这次不生成：话已经写清楚是哪张表、哪一列、怎么办，照原样给人看，不截断。"""


APPS = {
    "APP_AShareVolumeRatio": dict(name="A股量比", row="一只股票一天", theme="价格和成交", kind="panel", date="TRADE_DT", code="S_INFO_WINDCODE", src=["AShareEODPrices"], stage="正式",
        fields=[("S_INFO_WINDCODE", "Wind代码", "str", "—", "取自日行情"), ("TRADE_DT", "交易日期", "str", "—", "取自日行情"),
                ("VOLUME_RATIO", "量比", "float", "倍", "当天成交量 ÷ 前 5 个有成交的交易日的平均成交量"), ("AVG_VOLUME_5D", "前5日平均成交量", "float", "手", "前 5 个有成交的交易日的平均成交量")]),
    "APP_AShareDividendYield": dict(name="A股股息率", row="一只股票一天", theme="估值和市值", kind="panel", date="TRADE_DT", code="S_INFO_WINDCODE", src=["AShareEODDerivativeIndicator"], stage="试算",
        fields=[("S_INFO_WINDCODE", "Wind代码", "str", "—", "取自行情衍生指标"), ("TRADE_DT", "交易日期", "str", "—", "取自行情衍生指标"),
                ("DIVIDEND_YIELD_TTM", "股息率（近12个月）", "float", "%", "100 ÷ 股价/每股派息")]),
    "APP_SWIndexReturn": dict(name="申万行业涨跌幅", row="一个申万指数一天", theme="指数和行业", kind="panel", date="TRADE_DT", code="S_INFO_WINDCODE", src=["ASWSIndexEOD"], stage="正式",
        fields=[("S_INFO_WINDCODE", "Wind代码", "str", "—", "取自申万指数行情"), ("TRADE_DT", "交易日期", "str", "—", "取自申万指数行情"),
                ("S_DQ_PCTCHANGE", "涨跌幅", "float", "%", "（收盘价 ÷ 昨收盘价 − 1）× 100"), ("S_DQ_CLOSE", "收盘价", "float", "点", "取自申万指数行情")]),
    "APP_AShareTopListNet": dict(name="龙虎榜净买入", row="一只股票一天一种上榜原因", theme="涨停和龙虎榜", kind="panel", date="TRADE_DT", code="S_INFO_WINDCODE", src=["AShareStrangeTrade", "AShareDescription"], stage="试算",
        key=["S_INFO_WINDCODE", "TRADE_DT", "VARIANT_TYPE"],
        fields=[("S_INFO_WINDCODE", "Wind代码", "str", "—", "取自龙虎榜席位"), ("S_INFO_NAME", "证券简称", "str", "—", "取自股票基本资料"), ("TRADE_DT", "交易日期", "str", "—", "取自龙虎榜席位"),
                ("VARIANT_TYPE", "上榜原因", "str", "—", "取自龙虎榜席位"), ("NET_AMOUNT", "净买入额", "float", "元", "上榜席位的买入金额合计 − 卖出金额合计"),
                ("BUY_AMOUNT", "买入额", "float", "元", "上榜席位的买入金额合计"), ("SELL_AMOUNT", "卖出额", "float", "元", "上榜席位的卖出金额合计")]),
    "APP_AShareInstitutionSeat": dict(name="龙虎榜机构席位净买入", row="一只股票一天一种上榜原因", theme="涨停和龙虎榜", kind="panel", date="TRADE_DT", code="S_INFO_WINDCODE", src=["AShareStrangeTrade", "AShareDescription"], stage="试算",
        key=["S_INFO_WINDCODE", "TRADE_DT", "VARIANT_TYPE"],
        fields=[("S_INFO_WINDCODE", "Wind代码", "str", "—", "取自龙虎榜席位"), ("S_INFO_NAME", "证券简称", "str", "—", "取自股票基本资料"), ("TRADE_DT", "交易日期", "str", "—", "取自龙虎榜席位"),
                ("VARIANT_TYPE", "上榜原因", "str", "—", "取自龙虎榜席位"), ("NET_AMOUNT", "机构净买入额", "float", "元", "机构专用席位的买入金额合计 − 卖出金额合计"),
                ("SEATS", "机构席位数", "float", "个", "营业部名称写「机构专用」的席位有几个")]),
    "APP_AShareSTNow": dict(name="现在的 ST 股票", row="一只股票", theme="名单和日历", kind="snapshot", date="", code="S_INFO_WINDCODE", src=["AShareST", "AShareDescription"], stage="试算",
        fields=[("S_INFO_WINDCODE", "Wind代码", "str", "—", "取自特别处理"), ("S_INFO_NAME", "证券简称", "str", "—", "取自股票基本资料"),
                ("TYPE_ST", "类型", "str", "—", "取自特别处理：S 是 ST，Y 是 *ST"), ("ENTRY_DT", "从哪天起", "str", "—", "取自特别处理的实施日期")]),
}


def structure():
    return json.loads((CONFIG / "structure.json").read_text(encoding="utf-8"))


def shapes():
    with (CONFIG / "shapes.csv").open(encoding="utf-8", newline="") as h:
        out = {r["table"]: r for r in csv.DictReader(h)}
    out.update({k: dict(table=k, kind=v["kind"], date=v["date"], code=v["code"], theme=v["theme"]) for k, v in APPS.items()})
    return out


def origin(root, rel):
    """清单里的相对路径 → 真正的文件。正式的规范表、下完历史的贴源表在原处，别的在数据文件夹里。"""
    parts = rel.split("/")
    if parts[0] == "norm" and parts[1] in FORMAL and "norm" in PLACES:     # 演示版没写原处，全部数据都在数据文件夹里
        return Path(os.path.normpath(HOME / PLACES["norm"])) / "表" / Path(*parts[1:])
    if parts[:2] == ["raw", "tushare"] and parts[2] in DAILY and "raw" in PLACES:
        return Path(os.path.normpath(HOME / PLACES["raw"])) / Path(*parts)
    return swap.see(root, rel)      # 正在换的那一版在 data/.next/ 里


def place(root, rel):
    """同 origin；环境变量 EAQS_NEAR 指一个就近的副本（同样的相对路径、大小一样才用）：在共享盘上生成时快得多。"""
    far, near = origin(root, rel), os.environ.get("EAQS_NEAR")
    if near and not far.is_relative_to(root) and (at := Path(near) / rel).is_file() and at.stat().st_size == far.stat().st_size:
        return at
    return far


def _stamp(root, table):
    """这张表的文件现在是什么样（名字、大小、时间），用来看动没动过。"""
    return [[p.name, p.stat().st_size, int(p.stat().st_mtime)] for p in (origin(root, r) for r in _rels(root, table))]


def other():
    """贴源层正式那一套数据根（10 张下完历史的表的记录、检查结果都在它的 _log 里）。"""
    return Path(os.path.normpath(HOME / PLACES["raw"]))


# ---------------------------------------------------------------- 应用层

def _duck():
    import duckdb
    c = duckdb.connect()
    c.execute("set memory_limit='3GB'; set threads=4; set enable_progress_bar=false")
    return c


def _list(paths):
    return "[" + ",".join("'" + str(p).replace("'", "''") + "'" for p in paths) + "]"


def _live(files, formal):
    """读几个文件，来源撤掉的行不要。"""
    return f"(select * from read_parquet({_list(files)}, union_by_name=true)" + (f" where CHANGE_FLAG is null or CHANGE_FLAG <> '{GONE}')" if formal else ")")


def _write(c, sql, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name("." + path.name + ".tmp")
    c.execute(f"copy ({sql}) to '{temp}' (format parquet, compression zstd, row_group_size 100000)")
    os.replace(temp, path)


def _app(c, name, sql, draft, rel):
    """算一个应用层的文件，写进草稿。算不出来就说清是哪张、缺哪一列。"""
    import duckdb
    try:
        _write(c, sql, draft.path(rel))
    except duckdb.Error as err:
        lost = re.search(r'Referenced column "([^"]+)" not found', str(err))
        what = f"缺 {lost[1]} 这一列" if lost else str(err).strip().splitlines()[0]
        raise Stop(f"应用层的 {name}（{APPS[name]['name']}）算不出来：{what}。它是从 {'、'.join(APPS[name]['src'])} 算的") from err
    draft.done(rel)


def apps(root, say=print):
    """算应用层。按年放的几张只重算来源文件变过的年份（比对大小和时间，记在 _log/norm-apps.json）。写在草稿里，不直接动 data/app。"""
    root = Path(root)
    if swap.now(root) is None:      # 单独叫它：自己开一份草稿，算完就换上
        with swap.drafting(root) as draft:
            apps(root, say)
            draft.commit()
        swap.fold(root)
        return
    draft, c = swap.now(root), _duck()
    log = root / "_log" / "norm-apps.json"
    seen = json.loads(log.read_text(encoding="utf-8")) if log.is_file() else {}

    def files(table):
        return [place(root, r) for r in _rels(root, table)]

    def mark(paths):
        return [[p.name, p.stat().st_size, int(p.stat().st_mtime)] for p in paths]

    def fresh(name, paths, rel):
        now = mark(paths)
        if (root / rel).is_file() and seen.get(name) == now:
            return False
        seen[name] = now
        return True
    # 量比：最新一年的（算头几天要用到去年末的成交量），加上以前算过的每一年。
    # 只看最新一年的话，12-31 和 01-04 一起到的那次，12-31 会漏掉，以后也不会补
    eod = files("AShareEODPrices")
    for at in range(len(eod)):
        year = eod[at].stem[-4:]
        rel = f"app/APP_AShareVolumeRatio/APP_AShareVolumeRatio_{year}.parquet"
        if (at == len(eod) - 1 or (root / rel).is_file()) and fresh(Path(rel).name, eod[max(0, at - 1):at + 1], rel):
            _app(c, "APP_AShareVolumeRatio", f"""with v as (select S_INFO_WINDCODE, TRADE_DT, S_DQ_VOLUME v from {_live(eod[max(0, at - 1):at + 1], True)} where S_DQ_VOLUME > 0),
                w as (select *, avg(v) over p a, count(v) over p n from v window p as (partition by S_INFO_WINDCODE order by TRADE_DT rows between 5 preceding and 1 preceding))
                select S_INFO_WINDCODE, TRADE_DT, case when n = 5 then round(v / a, 4) end VOLUME_RATIO, case when n = 5 then a end AVG_VOLUME_5D
                from w where TRADE_DT like '{year}%' order by TRADE_DT, S_INFO_WINDCODE""", draft, rel)
    for f in files("ASWSIndexEOD"):
        rel = f"app/APP_SWIndexReturn/APP_SWIndexReturn_{f.stem[-4:]}.parquet"
        if fresh(Path(rel).name, [f], rel):
            _app(c, "APP_SWIndexReturn", f"""select S_INFO_WINDCODE, TRADE_DT, case when S_DQ_PRECLOSE > 0 then round((S_DQ_CLOSE / S_DQ_PRECLOSE - 1) * 100, 6) end S_DQ_PCTCHANGE, S_DQ_CLOSE
                from {_live([f], True)} order by TRADE_DT, S_INFO_WINDCODE""", draft, rel)
    names = f"(select S_INFO_WINDCODE, S_INFO_NAME, S_INFO_DELISTDATE from {_live(files('AShareDescription'), True)})"
    small = {
        "APP_AShareDividendYield": f"""select S_INFO_WINDCODE, TRADE_DT, case when S_PRICE_DIV_DPS > 0 then round(100 / S_PRICE_DIV_DPS, 4) end DIVIDEND_YIELD_TTM
            from {_live(files('AShareEODDerivativeIndicator'), False)} order by TRADE_DT, S_INFO_WINDCODE""",
        # 风险警示股按投资者类别公布，不列营业部：「自然人」＝「中小投资者」＋「其他自然人」，三个都加会多算一遍
        "APP_AShareTopListNet": f"""select s.S_INFO_WINDCODE, any_value(n.S_INFO_NAME) S_INFO_NAME, S_STRANGE_ENDDATE TRADE_DT, S_VARIANT_TYPE VARIANT_TYPE,
            round(coalesce(sum(S_STRANGE_BUYAMOUNT), 0) - coalesce(sum(S_STRANGE_SELLAMOUNT), 0), 2) NET_AMOUNT, sum(S_STRANGE_BUYAMOUNT) BUY_AMOUNT, sum(S_STRANGE_SELLAMOUNT) SELL_AMOUNT
            from (select * from {_live(files('AShareStrangeTrade'), False)}
                qualify not (S_STRANGE_TRADERNAME in ('中小投资者', '其他自然人') and coalesce(bool_or(S_STRANGE_TRADERNAME = '自然人') over (partition by S_INFO_WINDCODE, S_STRANGE_ENDDATE, S_VARIANT_TYPE), false))) s
            left join {names} n using (S_INFO_WINDCODE) group by 1, 3, 4 order by 3, 1, 4""",
        "APP_AShareInstitutionSeat": f"""select s.S_INFO_WINDCODE, any_value(n.S_INFO_NAME) S_INFO_NAME, S_STRANGE_ENDDATE TRADE_DT, S_VARIANT_TYPE VARIANT_TYPE,
            round(coalesce(sum(S_STRANGE_BUYAMOUNT), 0) - coalesce(sum(S_STRANGE_SELLAMOUNT), 0), 2) NET_AMOUNT, count(*)::double SEATS
            from {_live(files('AShareStrangeTrade'), False)} s left join {names} n using (S_INFO_WINDCODE) where S_STRANGE_TRADERNAME = '机构专用' group by 1, 3, 4 order by 3, 1, 4""",
        # 只看还没撤销的不够：退市的股票多半没有撤销日期，会多出一百多只，所以和股票基本资料对一遍
        "APP_AShareSTNow": f"""select s.S_INFO_WINDCODE, any_value(n.S_INFO_NAME) S_INFO_NAME, arg_max(S_TYPE_ST, ENTRY_DT) TYPE_ST, max(ENTRY_DT) ENTRY_DT
            from {_live(files('AShareST'), False)} s join {names} n using (S_INFO_WINDCODE)
            where REMOVE_DT is null and S_TYPE_ST in ('S', 'Y') and n.S_INFO_DELISTDATE is null group by 1 order by 1"""}
    need = {k: [p for t in v["src"] for p in files(t)] for k, v in APPS.items() if k in small}
    for name, sql in small.items():
        rel = f"app/{name}/{name}.parquet"
        if fresh(name, need[name], rel):
            _app(c, name, sql, draft, rel)
    draft.path("_log/norm-apps.json").write_text(json.dumps(seen, ensure_ascii=False), encoding="utf-8")
    draft.done("_log/norm-apps.json")


# ---------------------------------------------------------------- 按代码另存一份

BY_CODE = ("AShareEODPrices",)   # 正式的表按日期存，看一只股票的全部历史要把几十年全市场都翻一遍。最常看的这张另按股票排好存一份，网页看单只时读它
FOLD = 370      # 新的那一小份攒过这么多天，就和老的合成一份
MANY = 80       # 老历史改了这么多个代码段以上，不如整份重做


def by_code(root, say=print):
    """data/by_code/<表>/：和原表同样的行、列（来源撤掉的行不要），按代码、日期排好，代码第 5、6 位相同的放一个文件。

    <段>.parquet 是到某一天（made.json 的 upto）为止的全部历史，<段>-new.parquet 是那天以后的。每天多出来的日子只写后一种（几 MB），
    不用把 1.3 GB 重写一遍。老历史也会变（除权以后前复权价从头改）：动过的那几年读出来，每个代码段算一个指纹（几行、内容的哈希），
    和上次的比，只重做变了的段。原表没动就什么都不做。攒过 FOLD 天、变的段太多、或者没有上次的记录，整份重做。"""
    root, look = Path(root), shapes()
    draft = swap.now(root)
    if draft is None:
        with swap.drafting(root) as draft:
            by_code(root, say)
            draft.commit()
        swap.fold(root)
        return
    for table in BY_CODE:
        rel, code, date = f"by_code/{table}", look[table]["code"], look[table]["date"]
        now, log = _stamp(root, table), root / rel / "made.json"
        made = json.loads(log.read_text(encoding="utf-8")) if log.is_file() else None
        if made and made["from"] == now:
            continue
        c = _duck()
        c.execute(f"set temp_directory='{draft.path(rel + '/.spill').as_posix()}'")
        try:
            got = made and _patch(c, root, table, code, date, made, now, draft, say) or _whole(c, root, table, code, date, draft, say)
        finally:
            c.close()
        want = got.pop("want")
        have = sum(x["rows"] for part in ("files", "new") for x in got[part].values())
        if have != want:
            raise Stop(f"{table} 按股票另存以后行数对不上（原表 {want:,} 行，另存 {have:,} 行），没有启用")
        draft.path(f"{rel}/made.json").write_text(json.dumps({"from": now, **got}, ensure_ascii=False), encoding="utf-8")
        draft.done(f"{rel}/made.json")


def _prints(c, src, code, date, cols):
    """每年每个代码段的指纹：{年: {段: [几行, 哈希]}}。和行的先后没有关系。"""
    mix = "hash(" + ", ".join(f'"{x}"' for x in sorted(cols)) + ")"
    out = defaultdict(dict)
    for y, k, n, h in c.execute(f"select substr({date}, 1, 4), substr({code}, 5, 2), count(*), sum({mix})::varchar from {src} group by 1, 2").fetchall():
        out[y][k] = [n, h]
    return dict(out)


def _sorted(c, sql, code, date, draft, rel):
    """一段按代码、日期排好写一个文件；返回它的几行、几只、起止日、多大。一行都没有就不写。"""
    rows, stocks, first, last = c.execute(f"select count(*), count(distinct {code}), min({date}), max({date}) from ({sql})").fetchone()
    if not rows:
        draft.gone(rel)
        return None
    at = draft.path(rel)
    c.execute(f"copy ({sql} order by {code}, {date}) to '{at}' (format parquet, compression zstd, row_group_size 8192)")
    size = at.stat().st_size
    draft.done(rel)
    return dict(rows=rows, stocks=stocks, first=first, last=last, bytes=size)


def _whole(c, root, table, code, date, draft, say):
    """整份重做：先分成十堆（只把原表读一遍），再一堆一堆排好。"""
    import duckdb
    rel, files, prints = f"by_code/{table}", {}, defaultdict(dict)
    src = _live([place(root, r) for r in _rels(root, table)], True)
    temp = draft.path(f"{rel}/.parts/x").parent
    # 记来源的四列不带，来源撤掉的行已经去掉了
    c.execute(f"copy (select * exclude ({', '.join(COMMON)}), substr({code}, 5, 1) part from {src}) to '{temp}' (format parquet, compression zstd, compression_level 1, partition_by (part), overwrite_or_ignore)")
    say(f"{table} 分好堆了")
    for tens in range(10):
        c.execute(f"create or replace temp table t as select * exclude (part) from read_parquet('{temp}/part={tens}/*.parquet', hive_partitioning=true)")
        cols = [r[0] for r in c.execute("describe t").fetchall()]
        for y, x in _prints(c, "t", code, date, cols).items():
            prints[y].update(x)
        for one in range(10):
            k = f"{tens}{one}"
            if got := _sorted(c, f"select * from t where substr({code}, 5, 2) = '{k}'", code, date, draft, f"{rel}/{k}.parquet"):
                files[k] = got
            draft.gone(f"{rel}/{k}-new.parquet")
        shutil.rmtree(temp / f"part={tens}", ignore_errors=True)
        say(f"{table} 按股票另存：{tens + 1}/10")
    shutil.rmtree(temp, ignore_errors=True)
    want = c.execute(f"select count(*) from {src} where substr({code}, 5, 2) between '00' and '99'").fetchone()[0]
    return dict(files=files, new={}, upto=max(x["last"] for x in files.values()), prints=dict(prints), engine=duckdb.__version__, want=want)


def _patch(c, root, table, code, date, made, now, draft, say):
    """只补有变化的。返回新的记录；不适合补（见 by_code）就返回 None。"""
    import duckdb
    rel, files, before = f"by_code/{table}", dict(made["files"]), {x[0]: x for x in made["from"]}
    upto = made.get("upto") or max(x["last"] for x in files.values())
    names = {x[0]: r for x, r in zip(now, _rels(root, table))}
    old = lambda k: root / rel / f"{k}.parquet"
    if set(before) - set(names) or any(not old(k).is_file() or old(k).stat().st_size != x["bytes"] for k, x in files.items()):
        say(f"{table} 按股票另存的那份缺文件，整份重做")
        return None
    moved = [x[0] for x in now if before.get(x[0]) != x]
    src = _live([place(root, names[n]) for n in moved], True)
    small = sum(x[1] for x in now if x[0] in moved) < 3e8      # 平常只动当年那个文件：整个读进来，后面几步不用在共享盘上再读一遍
    c.execute(f"create temp {'table' if small else 'view'} src as select * exclude ({', '.join(COMMON)}) from {src} where substr({code}, 5, 2) between '00' and '99'")
    cols, own = [r[0] for r in c.execute("describe src").fetchall()], [r[0] for r in c.execute(f"describe select * from '{old(next(iter(files)))}'").fetchall()]
    if set(cols) != set(own):
        say(f"{table} 的列变了，按股票另存的整份重做")
        return None
    years = [n[-12:-8] for n in moved]
    last = c.execute(f"select max({date}) from src").fetchone()[0]
    if last and int(last[:4]) * 365 + int(last[4:6]) * 30 + int(last[6:]) - (int(upto[:4]) * 365 + int(upto[4:6]) * 30 + int(upto[6:])) > FOLD:
        say(f"{table} 新的那份攒过一年了，和老的合成一份")
        return None
    prints = made.get("prints") if made.get("engine") == duckdb.__version__ else None
    if not prints:       # 头一次用这种办法：指纹从已经另存的那份算
        say(f"{table} 头一次只补有变化的，先给老的那份算指纹")
        prints = _prints(c, f"(select * from read_parquet({_list(old(k) for k in files)}, union_by_name=true))", code, date, cols)
    fresh = _prints(c, f"(select * from src where {date} <= '{upto}')", code, date, cols)
    bad = sorted({k for y in years for k in set(prints.get(y, {})) | set(fresh.get(y, {})) if prints.get(y, {}).get(k) != fresh.get(y, {}).get(k)})
    if len(bad) > MANY:
        say(f"{table} 老历史改了 {len(bad)} 个代码段，整份重做")
        return None
    pick = ", ".join(f'"{x}"' for x in own)
    if bad:
        c.execute(f"create temp table redo as select {pick} from src where {date} <= '{upto}' and substr({code}, 5, 2) in ({', '.join(repr(k) for k in bad)})")
    for k in bad:
        keep = f"select {pick} from '{old(k)}' where substr({date}, 1, 4) not in ({', '.join(map(repr, years))}) union all by name " if k in files else ""
        got = _sorted(c, f"select * from ({keep}select {pick} from redo where substr({code}, 5, 2) = '{k}')", code, date, draft, f"{rel}/{k}.parquet")
        files.pop(k, None)
        files.update({k: got} if got else {})
    new = {k: x for k, x in (made.get("new") or {}).items()}
    if last and last > upto or new:
        # 新的那一小份每次整份写：来自 upto 以后的那几个文件，没动过的年份也要读进来
        late = [place(root, r) for n, r in names.items() if n[-12:-8] >= upto[:4]]
        here = "src" if {n for n in names if n[-12:-8] >= upto[:4]} <= set(moved) else _live(late, True)
        c.execute(f"create temp table late as select {pick} from {here} where {date} > '{upto}' and substr({code}, 5, 2) between '00' and '99'")
        new = {}
        for k in (f"{n:02d}" for n in range(100)):
            if got := _sorted(c, f"select * from late where substr({code}, 5, 2) = '{k}'", code, date, draft, f"{rel}/{k}-new.parquet"):
                new[k] = got
    say(f"{table} 按股票另存：老历史重做了 {len(bad)} 段，{upto} 以后的 {sum(x['rows'] for x in new.values()):,} 行另放")
    # 该有几行：动过的文件现数，没动的年份用上次记的（upto 以后又没动的，在 late 里数）
    want = c.execute("select count(*) from src").fetchone()[0] + sum(n for y, x in prints.items() if y not in years for n, _ in x.values())
    if new:
        want += c.execute(f"select count(*) from late where substr({date}, 1, 4) not in ({', '.join(map(repr, years))})").fetchone()[0]
    return dict(files=dict(sorted(files.items())), new=new, upto=upto, prints={**prints, **{y: fresh.get(y, {}) for y in years}}, engine=duckdb.__version__, want=want)


def single(shape, files):
    """主键里除了日期、代码还有别的列（报表类型），可库里一个代码一天其实只有一行：画走势时可以当一家一行合起来。只看最近三个文件。"""
    date, code, more = shape.get("date"), shape.get("code"), set(shape.get("key") or ()) - {shape.get("date"), shape.get("code")}
    paths = [str(f["at"]) for f in files if f["rows"]][-3:]
    if not (date and code and more and paths) or shape["kind"] not in ("panel", "report"):
        return False
    n, own = _duck().execute(f'SELECT count(*), count(DISTINCT ("{date}", "{code}")) FROM read_parquet({_list(paths)}, union_by_name = true)').fetchone()
    return n == own


def by_code_of(root, table):
    """站点数据用：按代码另存的那一份有哪些文件 {段: {rows, first, last, bytes, …}}；没有、或者比原表旧，就是 None（网页照旧读原表）。
    有「新的那一小份」时这里也是 None，两份一起写在 by_code_parts：只认一份的网页不会少看最近几天，只是慢一点。"""
    made = _made(root, table)
    return made["files"] if made and not made.get("new") else None


def by_code_parts(root, table):
    """分成两份存的：{段: [{path, rows, stocks, first, last, bytes}, …]}，早的在前；没有分开存的是 None。"""
    made = _made(root, table)
    if not made or not made.get("new"):
        return None
    out = defaultdict(list)
    for part, tail in (("files", ""), ("new", "-new")):
        for k, x in made[part].items():
            out[k].append(dict(path=f"by_code/{table}/{k}{tail}.parquet", **x))
    return dict(sorted(out.items()))


def _made(root, table):
    log = swap.see(root, f"by_code/{table}/made.json")
    made = json.loads(log.read_text(encoding="utf-8")) if log.is_file() else None
    return made if made and made["from"] == _stamp(Path(root), table) else None


# ---------------------------------------------------------------- 登记和检查

def _rels(root, table):
    """这张表有哪些文件（相对路径，按名字排）。"""
    layer = "app" if table.startswith("APP_") else "norm"
    if table in FORMAL:
        base = Path(os.path.normpath(HOME / PLACES["norm"])) / "表" / table
        names = sorted(p.name for p in base.glob("*.parquet") if not p.name.startswith(".")) if base.is_dir() else []
    else:
        names = [n for n in swap.names(root, f"{layer}/{table}") if n.endswith(".parquet")]
    return [f"{layer}/{table}/{n}" for n in names]


def missing(root):
    """该有却一个文件都没有的表：[「表名（中文名）」]。规范层照结构表数，贴源层照各自的文件清单数。"""
    from concurrent.futures import ThreadPoolExecutor
    import pyarrow.parquet as pq
    root, s = Path(root), structure()
    out = [f"{t}（{x['name']}）" for t, x in s["norm"].items() if not _rels(root, t)]
    want = []
    for base, mine in ((root / "trial", False), (other(), True)):
        got = pq.read_table(base / "_manifest/manifest.parquet", columns=["api", "path"]).to_pylist()
        want += [(r["api"], r["path"]) for r in got if (r["api"] in DAILY) == mine]
    with ThreadPoolExecutor(8) as pool:
        here = list(pool.map(lambda r: origin(root, r[1]).is_file(), want))
    lost = defaultdict(list)
    for (api, rel), ok in zip(want, here):
        if not ok:
            lost[api].append(rel.rsplit("/", 1)[1])
    return out + [f"{a}（贴源层，缺 {len(v)} 个文件：{'、'.join(v[:3])}{'…' if len(v) > 3 else ''}）" for a, v in lost.items()]


def inputs(root):
    """每天有别的程序在更新的那几张表，文件现在是什么样。生成前后各看一次：中途变了，前后几步读到的就不是同一版。"""
    far = other() / "raw" / "tushare"
    out = {t: _stamp(root, t) for t in FORMAL}
    for t in DAILY:
        out[t] = [[p.name, p.stat().st_size, int(p.stat().st_mtime)] for p in sorted((far / t).rglob("*.parquet"))]
    return out


def _facts(path, date):
    """一个文件：行数、起止日、每列占多少字节。只读文件尾，不读数据。"""
    import pyarrow.parquet as pq
    m = pq.ParquetFile(path).metadata
    size, low, high, known = defaultdict(int), None, None, True
    for g in range(m.num_row_groups):
        rg = m.row_group(g)
        for i in range(rg.num_columns):
            col = rg.column(i)
            size[col.path_in_schema] += col.total_compressed_size
            if col.path_in_schema == date:
                s = col.statistics
                if s is None or not s.has_min_max:
                    known = known and (s is not None and s.null_count == rg.num_rows)
                    continue
                low, high = min(low or s.min, s.min), max(high or s.max, s.max)
    return dict(rows=m.num_rows, first=low if known else None, last=high if known else None, size=dict(size))


def _utc(path):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def runs():
    """正式的规范表每天更新的记录（norm-pilot/运行记录/汇总.jsonl）：新的在后。"""
    path = Path(os.path.normpath(HOME / PLACES["norm"])) / "运行记录" / "汇总.jsonl"
    out = []
    for line in path.read_text(encoding="utf-8").splitlines() if path.is_file() else []:
        try:
            r = json.loads(line)
        except ValueError:
            continue
        tag = str(r.get("批次") or "")
        if len(tag) >= 15 and r.get("表"):
            out.append(dict(utc=f"{tag[:4]}-{tag[4:6]}-{tag[6:8]}T{tag[9:11]}:{tag[11:13]}:{tag[13:15]}Z", secs=r.get("用时秒"), tables=r["表"], command=r.get("命令")))
    return sorted(out, key=lambda r: r["utc"])


def _check(c, table, fields, key, date, paths, formal, whole, due):
    """逐项查。返回 (issues, done, facts)：issues 是查出来的问题，done 是查了哪几项、结果怎样（数据质量页照它写）。"""
    src = f"read_parquet({_list(paths)}, union_by_name=true)"
    have = {r[0]: r[1] for r in c.execute(f"describe select * from {src}").fetchall()}
    issues, done = [], []
    part = "" if whole else f"查的是最近 {len(paths)} 年的文件"

    def tell(name, bad, say, level="WARN", rule=None, n=0, field="", period=""):
        if bad:
            issues.append(dict(level=level, rule=rule or name, period=period, reason=say, field=field, n=n))
        done.append(dict(name=name, result="bad" if bad else "ok", say=say if bad else part))
    want = [f["f"] for f in fields] + (list(COMMON) if formal else [])
    lost, more = [f for f in want if f not in have], [f for f in have if f not in want]
    tell("列和结构表对不对得上", lost or more, ("少了 " + "、".join(lost) if lost else "") + ("多了 " + "、".join(more) if more else ""), "FAIL", field=",".join(lost + more))
    live = f"(select * from {src}" + (f" where CHANGE_FLAG is null or CHANGE_FLAG <> '{GONE}')" if formal else ")")
    key = [k for k in key if k in have]
    cols = ", ".join(f'"{k}"' for k in key)
    # 一次读完：每列有几个数、主键有几个是空的
    parts = ["count(*)"] + [f'count("{f}")' for f in have]
    got = c.execute(f"select {', '.join(parts)} from {live}").fetchone()
    rows, count = got[0], dict(zip(have, got[1:]))
    # 主键里有的列本来就可以空（结构表写明）：按「空也算一个值」数重复
    twice = c.execute(f"select coalesce(sum(n - 1), 0) from (select count(*) n from {live} group by {cols} having count(*) > 1)").fetchone()[0] if key else 0
    tell("主键有没有重复", twice, f"有 {twice:,} 行主键重复", rule="主键不重复", n=int(twice))
    lead = [k for k in key if count[k] < rows and k in (date, key[0])]
    tell("日期和代码有没有空的", lead, "、".join(f"{k} 有 {rows - count[k]:,} 行是空的" for k in lead), rule="主键不空", n=sum(rows - count[k] for k in lead), field=",".join(lead))
    blank = [f for f in fields if f["how"] != "暂无" and f["f"] in have and not count[f["f"]]] if rows else []
    tell("该有数的列有没有数", blank, f"{len(blank)} 列写好了取法，但这批数据里一个数都没有：" + "、".join(f["n"] or f["f"] for f in blank[:6]) + ("等" if len(blank) > 6 else ""), rule="列里没见到数", n=len(blank),
         field=",".join(f["f"] for f in blank))
    odd = [f for f in fields if f["how"] == "暂无" and count.get(f["f"])]
    tell("标「暂无」的列是不是真空着", odd, "、".join(f["f"] for f in odd[:6]) + " 标的是暂无，却有数", rule="暂无却有数", n=len(odd), field=",".join(f["f"] for f in odd))
    if date and date in have:
        bad = c.execute(f"""select count(*) from {live} where "{date}" is not null and not regexp_matches("{date}"::varchar, '^\\d{{6}}(\\d{{2}})?$')""").fetchone()[0]
        tell("日期写得对不对", bad, f"{bad:,} 行的日期不是年月日", rule="日期格式", n=bad, field=date)
    last = c.execute(f'select max("{date}") from {live}' + (f""" where "{date}" <= '{due}'""" if due else "")).fetchone()[0] if date and date in have else None
    if due:
        tell("到没到最新一天", (last or "") < due, f"该到 {due[4:6]}-{due[6:]}，只到 {last}", rule="最新日期不落后", period=due)
    gone = c.execute(f"select count(*) from {src} where CHANGE_FLAG = '{GONE}'").fetchone()[0] if formal and "CHANGE_FLAG" in have else 0
    if formal:
        done.append(dict(name="来源撤掉的行", result="ok", say=f"{gone:,} 行，都标出来了，看数时不显示" if gone else "没有"))
    times = c.execute(f"select max(SRC_FETCH_TIME), max(DB_LOAD_TIME) from {src}").fetchone() if formal and {"SRC_FETCH_TIME", "DB_LOAD_TIME"} <= set(have) else (None, None)
    return issues, done, dict(rows=rows, last=last, gone=int(gone), fetched=times[0] and times[0].strftime("%Y-%m-%dT%H:%M:%SZ"), loaded=times[1] and times[1].strftime("%Y-%m-%dT%H:%M:%SZ"), blank=[f["f"] for f in blank])


def register(root, say=print):
    """三层一起登记，写进草稿。贴源层试跑的那份目录留在 data/trial/，每次从它和 eaqs-full 的目录重新拼。
    返回 {"counts": 每张表最近几期有几个数, "names": 中文名, "called": {表: {列: 中文名}}, "panels": 一行一个代码一天的表}，和上次比要用。"""
    import duckdb
    import pandas as pd
    from . import carried, finder, guard
    from .files import load, save
    pd.set_option("compute.use_numexpr", False)   # 这台机器上多线程的 numexpr 偶尔算错
    root, far, s, look = Path(root), other(), structure(), shapes()
    draft, old = swap.now(root), root / "trial"
    read = lambda base, rel: pd.read_parquet(base / rel)
    done_log = root / "_log" / "norm-checks.json"
    cache, turned = load(done_log, {}) or {}, load(root / "_log/norm-converted.json", {}) or {}   # turned：试算的表是什么时候转出来的
    # ── 贴源层：试跑的底子，换上下完历史的 10 张
    tables, fields, files = (read(old, p) for p in ("catalog/tables.parquet", "catalog/fields.parquet", "_manifest/manifest.parquet"))
    status, checks, details = load(old / "_status/status.json", {}), load(old / "_log/checks.json", {}), load(old / "_log/check-details.json", {}) or {}
    ft, ff, fm = (read(far, p) for p in ("catalog/tables.parquet", "catalog/fields.parquet", "_manifest/manifest.parquet"))
    fs, fc, fd = load(far / "_status/status.json", {}), load(far / "_log/checks.json", {}), load(far / "_log/check-details.json", {}) or {}
    trade = lambda a, b, col: pd.concat([a[~a[col].isin(DAILY)], b[b[col].isin(DAILY)]], ignore_index=True)
    order = {a: i for i, a in enumerate(tables["api"])}
    tables = trade(tables, ft, "api").sort_values("api", key=lambda x: x.map(order), kind="stable")
    fields, files = trade(fields, ff, "api"), trade(files, fm, "api")
    checks = {**{k: v for k, v in checks.items() if k not in DAILY}, **{k: v for k, v in fc.items() if k in DAILY}}
    details = {**{k: v for k, v in details.items() if k not in DAILY}, **{k: v for k, v in fd.items() if k in DAILY}}
    marks = {t["api"]: t for t in status.get("tables") or [] if t["api"] not in DAILY} | {t["api"]: t for t in fs.get("tables") or [] if t["api"] in DAILY}
    if odd := sorted(LONG - set(s["norm"]) - set(tables["api"])):
        raise Stop(f"config/norm/places.json 的 long 里有 {len(odd)} 个表名，规范层和贴源层都没有：{'、'.join(odd)}。改名单，或者先把表补上")
    used = defaultdict(list)
    for name, t in s["norm"].items():
        for a in t["src"]:
            used[a].append(name)
    extra = {r.api: dict(layer="贴源层", stage="正式" if r.api in DAILY else "试跑", big=(s["raw"].get(r.api) or {}).get("big"), small=(s["raw"].get(r.api) or {}).get("small"), into=used.get(r.api, []),
                         until=None if r.api in DAILY else TRIAL_END, long=r.api in LONG) for r in tables.itertuples()}
    # ── 规范层、应用层
    c, logs, now = _duck(), runs(), []
    end = (fs.get("last_update") or {}).get("end") or TRIAL_END
    cal = [str(place(root, r)) for r in _rels(root, "AShareCalendar")]
    due = c.execute(f"select max(TRADE_DAYS) from read_parquet({_list(cal)}) where TRADE_DAYS <= '{end}'").fetchone()[0] if cal else end
    row_t, row_f, row_m = [], [], []
    counts, called, info = {}, {}, {}
    for name in [*s["norm"], *APPS]:
        app, formal = name in APPS, name in FORMAL
        t = s["norm"].get(name) or dict(name=APPS[name]["name"], big="应用层", small=APPS[name]["theme"], own=False, key=APPS[name].get("key") or [k for k in (APPS[name]["code"], APPS[name]["date"]) if k], src=APPS[name]["src"], freq="每个交易日", start="", redo="",
                                      fields=[dict(f=f, n=n, t=ty, u=u, k=0, how="计算" if "取自" not in h else "直接取", api=[], src=h) for f, n, ty, u, h in APPS[name]["fields"]])
        shape, rels = look[name], _rels(root, name)
        date = shape["date"] or ("" if shape["kind"] == "snapshot" else shape["date"])
        paths = [place(root, r) for r in rels]
        mark = [[r, p.stat().st_size, int(p.stat().st_mtime)] for r, p in zip(rels, paths)] + [due if formal else ""]
        got = cache.get(name)
        if not got or got["mark"] != mark:
            try:
                facts = [dict(_facts(p, date), rel=r, bytes=p.stat().st_size) for r, p in zip(rels, paths)]
            except (OSError, ValueError) as err:
                raise Stop(f"{name}（{t['name']}）的文件读不出来，可能没写完：{str(err).splitlines()[0]}") from err
            whole = not formal or len(paths) <= SCAN or sum(f["bytes"] for f in facts) < 2e8
            daily = formal and shape["kind"] in ("panel", "series") and name != "USExCalendar" and name != "AShareCalendar"
            issues, done, sums = _check(c, name, t["fields"], t["key"], date, paths if whole else paths[-SCAN:], formal, whole, due if daily else None)
            if whole and date and not formal:   # 有的文件尾没写起止日：读出来
                lo, hi = c.execute(f'select min("{date}"), max("{date}") from read_parquet({_list(paths)}, union_by_name=true)').fetchone()
                facts[0].update(first=facts[0]["first"] or lo, last=facts[0]["last"] or hi) if len(facts) == 1 else None
            got = cache[name] = dict(mark=mark, facts=facts, issues=issues, done=done, sums=sums, checked=_now())
            say(f"  查了 {name}：{'、'.join(i['reason'] for i in issues) or '没有问题'}")
        if not got.get("tail"):
            near = paths if len(paths) <= SCAN else paths[-SCAN:]
            src = f"read_parquet({_list(near)}, union_by_name=true)"
            have = [r[0] for r in c.execute(f"describe select * from {src}").fetchall()]
            got["tail"] = guard.tail(c, _live(near, formal and "CHANGE_FLAG" in have), have, date, {f["rel"]: f["rows"] for f in got["facts"]}, COMMON if formal else ())
        counts[name], called[name] = got["tail"], {f["f"]: f["n"] for f in t["fields"]}
        facts, sums = got["facts"], got["sums"]
        rows = sum(f["rows"] for f in facts)
        # 将来的日子不算「数据到哪天」（交易日历排到明年底）
        first = min((f["first"] for f in facts if f["first"]), default=None) if date else None
        last = max((f["last"] for f in facts if f["last"]), default=None) if date else None
        last = min(last, end) if last and formal else last
        visits = [dict(utc=r["utc"], got="取到了" if r["tables"][name].get("结果") in ("有变动", "没有变动") else str(r["tables"][name].get("结果")), add=r["tables"][name].get("新增"), edit=r["tables"][name].get("修改"),
                       drop=r["tables"][name].get("来源撤掉")) for r in reversed(logs) if name in r["tables"]] if formal else []
        loaded = sums.get("loaded") or (_utc(paths[-1]) if paths and app else turned.get(name) if paths else None)
        stage = APPS[name]["stage"] if app else "正式" if formal else "试算"
        big = f"{t['big']} / {t['small']}" if t["small"] and t["small"] != t["big"] else t["big"]
        row_t.append(dict(api=name, name=t["name"], group=big, availability="有权限", source="规范层" if not app else "应用层", mode="snapshot" if shape["kind"] == "snapshot" else "by_date", key="+".join(t["key"]), date=date or "无",
                          freq=_freq(t["freq"]), start=_since(_start(t["start"]), first), first_date=first, last_date=last, rows=rows, files=len(facts), bytes=sum(f["bytes"] for f in facts), updated_utc=loaded, checked_utc=got["checked"], role="主源", visibility="public",
                          source_id="norm" if not app else "app", fields=len(t["fields"]), business_fields=len(t["fields"])))
        extra[name] = dict(layer="应用层" if app else "规范层", stage=stage, big=t["big"], small=t["small"], own=t["own"], apis=t["src"], until=None if stage == "正式" else TRIAL_END, long=name in LONG, fetched=sums.get("fetched"), loaded=loaded, gone=sums.get("gone") if formal else None,
                           visits=visits[:8], done=got["done"], redo=t["redo"], share=_share(facts), into=[k for k, v in APPS.items() if name in v["src"]])
        blank = set(sums.get("blank") or ())
        for i, f in enumerate(t["fields"] + ([dict(f=x["f"], n=x["n"], t=x["t"], u="—", k=0, how="公共", api=[], src="") for x in s["common"]] if formal else [])):
            row_f.append(dict(api=name, table=name, ordinal=i, field=f["f"], type=f["t"], meaning=f["n"], unit=f["u"], default="Y", all_null="是" if f["f"] in blank or f["how"] == "暂无" else "否", availability="有权限", source="norm"))
        for f in facts:
            row_m.append(dict(path=f["rel"], api=name, bytes=f["bytes"], rows=f["rows"], first_date=f["first"], last_date=f["last"], sha256=None, source="norm"))
        level = "FAIL" if any(i["level"] == "FAIL" for i in got["issues"]) else "WARN" if got["issues"] else "OK"
        info[name] = t
        checks[name] = dict(level=level if rows else "OK", reason="；".join(i["reason"] for i in got["issues"]), issues=got["issues"], availability="有权限", expected_last=due if formal and date and shape["kind"] == "panel" else None, empty_units=None)
    # ── 指标用到的贴源表：也数一遍最近几期有几个数
    theirs = {r["api"]: r for r in tables.to_dict("records")}
    for name in sorted({t for _, t, _ in finder.wanted()} & set(theirs)):
        rels = sorted(files.loc[(files["api"] == name) & (files["rows"] > 0), "path"])
        paths = [place(root, r) for r in rels]
        mark = [[r, p.stat().st_size, int(p.stat().st_mtime)] for r, p in zip(rels, paths)]
        key = f"raw/{name}"
        if rels and (cache.get(key) or {}).get("mark") != mark:
            src = f"read_parquet({_list(paths[-SCAN:])}, union_by_name=true)"
            have = [r[0] for r in c.execute(f"describe select * from {src}").fetchall()]
            cache[key] = dict(mark=mark, tail=guard.tail(c, src, have, theirs[name]["date"], dict(zip(rels, (int(x) for x in files.set_index("path").loc[rels, "rows"]))), ("_src", "_fetched_utc")))
        if rels:
            counts[name], called[name] = cache[key]["tail"], dict(zip(*(fields.loc[fields["api"] == name, x] for x in ("field", "meaning"))))
    save(done_log, {k: v for k, v in cache.items() if k in s["norm"] or k in APPS or k.startswith("raw/")})   # 先记下：后面出了错，下次不用重查。它只是省事用的，不算网页数据，不进草稿
    # ── 来源表的问题，还在规范表里的，写到规范表上
    book = {**theirs, **{r["api"]: r for r in row_t}}
    norms = {k: info[k] for k in s["norm"]}
    here = lambda t: _live([place(root, r) for r in _rels(root, t)], t in FORMAL)
    more, left = carried.carry(c, norms, {k: info[k] for k in APPS}, book, checks, details, finder.usable(), look, here, DAILY | LONG, FORMAL | LONG)
    for name, items in more.items():
        own = checks[name]
        own.update(carried=items, own=own["level"], level="WARN" if own["level"] == "OK" else own["level"], reason="；".join(filter(None, [own["reason"], *(i["say"] for i in items)])))
    for name, items in finder.known().items():   # 人工核对出来的坏数：检查程序查不出来，单独登记
        if name not in checks or not book[name]["rows"]:
            continue
        own = checks[name]
        own.update(carried=(own.get("carried") or []) + items, own=own.get("own") or own["level"], level="WARN" if own["level"] == "OK" else own["level"], reason="；".join(filter(None, [own.get("reason"), *(i["say"] for i in items)])))
    say(f"来源表的问题带到了 {len(more)} 张表上：{'、'.join(more)}" + (f"。没带的 {len(left)} 处记在 _log/norm-left.json" if left else ""))
    draft.save("_log/norm-left.json", left)
    tables = pd.concat([pd.DataFrame(row_t), tables], ignore_index=True)
    fields = pd.concat([pd.DataFrame(row_f), fields], ignore_index=True)
    files = pd.concat([pd.DataFrame(row_m), files], ignore_index=True)
    for rel, df in (("catalog/tables.parquet", tables), ("catalog/fields.parquet", fields), ("_manifest/manifest.parquet", files)):
        df.to_parquet(draft.path(rel), index=False)
        draft.done(rel)
    levels = [v.get("level") for v in checks.values()]
    update = dict(fs.get("last_update") or {})
    draft.save("_status/status.json", dict(
        generated_utc=max(x for x in (fs.get("generated_utc"), logs[-1]["utc"] if logs else None, max(g["checked"] for g in cache.values() if "checked" in g)) if x), last_update=update,
        last_check=dict(utc=max(g["checked"] for g in cache.values() if "checked" in g), end=end), data_root_bytes=int(files["bytes"].sum()),
        summary=dict(tables=len(tables), rows=int(tables["rows"].fillna(0).sum()), ok=levels.count("OK"), warn=levels.count("WARN"), fail=levels.count("FAIL"), pending=levels.count("未下载")),
        runs=[dict(utc=r["utc"], end=(r["tables"].get("AShareEODPrices") or {}).get("最后一天"), ok=True, secs=r["secs"], old=sum((t.get("修改") or 0) + (t.get("来源撤掉") or 0) for t in r["tables"].values()), added=sum(t.get("新增") or 0 for t in r["tables"].values()), command=r["command"], what="规范层")
              for r in logs], tables=list(marks.values()), failover=[], purity=fs.get("purity")))
    draft.save("_log/checks.json", checks)
    draft.save("_log/check-details.json", details)
    draft.save("_log/norm-extra.json", extra)
    draft.save(guard.LOG, counts)
    say(f"登记了 {len(tables)} 张表（规范层 {len(s['norm'])}、应用层 {len(APPS)}、贴源层 {len(tables) - len(s['norm']) - len(APPS)}），{int(tables['rows'].fillna(0).sum()):,} 行")
    return dict(counts=counts, called=called, names={r["api"]: r["name"] for r in book.values()}, panels={k for k in info if look[k]["kind"] == "panel"})


def _now():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _freq(text):
    """更新规则里的「什么时候更新」→ 看板的写法。"""
    for word, freq in (("停更", "停更"), ("每周第一个", "周"), ("每月第一个", "月"), ("每季度第一个", "季"), ("出了新一个月", "月"), ("出了新一周", "周"), ("晚上 8 点；1–4 月", "季"), ("次更新之后；1–4 月", "季"), ("交易日", "日")):
        if word in (text or ""):
            return freq
    return "不定期"


def _start(text):
    """「1990-12-19」「2000-01-01 起取，来源最早有哪天取了才知道」→ 8 位日期；只有当前这一份的没有起点。"""
    head = (text or "")[:10].replace("-", "")
    return head if len(head) == 8 and head.isdigit() else None


def _since(start, first):
    """登记的「来源最早到」比文件里的第一天还晚，就用文件里的第一天。只写到月的（202003）比到月为止，同一个月不算早。"""
    if not start or not first or not str(first).isdigit() or len(str(first)) not in (6, 8):
        return start
    n = min(len(start), len(str(first)))
    return start if str(first)[:n] >= start[:n] else str(first) if n == 8 else f"{first}01"


def _share(facts):
    """每列占文件的几分之几（看最新的那个文件）：页面照它估要读多少，不拿整个文件的大小吓人。"""
    size = (facts[-1]["size"] if facts else None) or {}
    whole = sum(size.values()) or 1
    return {k: round(v / whole, 4) for k, v in size.items()}


def fields_of(name, s):
    """详情页要的：每列怎么来的。{列: {how, from}}"""
    if name in APPS:
        return {f: dict(how="直接取" if "取自" in h else "计算", src=h) for f, _, _, _, h in APPS[name]["fields"]}
    return {f["f"]: dict(how=f["how"], src=f.get("way") or f["src"], api=f["api"], memo=f.get("memo"), sure=f.get("sure")) for f in s["norm"][name]["fields"]}


def prepare(root, trial, bundle, say=print):
    """头一次：试算的表照结构表留列、按日期和代码排好放进 data/norm/；试跑的贴源层整份拷进来（下完历史的 10 张不拷，它们读原处）。"""
    from .files import save
    root, trial, bundle, c, s, look, turned = Path(root), Path(trial), Path(bundle), _duck(), structure(), shapes(), {}
    for name, t in s["norm"].items():
        if name in FORMAL:
            continue
        path, shape = trial / f"{name}.parquet", look[name]
        cols = ", ".join(f'cast("{f["f"]}" as {"varchar" if f["t"] == "str" else "double"}) as "{f["f"]}"' for f in t["fields"])
        order = ", ".join(f'"{k}"' for k in dict.fromkeys([k for k in (shape["date"], shape["code"], *t["key"]) if k]))
        _write(c, f"select {cols} from '{path}'" + (f" order by {order}" if order else ""), root / "norm" / name / f"{name}.parquet")
        turned[name] = _utc(path)
    save(root / "_log/norm-converted.json", turned)
    for p in sorted((bundle / "raw").rglob("*.parquet")):
        rel = p.relative_to(bundle)
        if rel.parts[1] == "tushare" and rel.parts[2] in DAILY:
            continue
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(p, root / rel)
    for d in ("catalog", "_manifest", "_status", "_log"):
        shutil.copytree(bundle / d, root / "trial" / d, dirs_exist_ok=True, ignore=shutil.ignore_patterns("*.lock", "calls", "*.sqlite*"))
    say(f"试算的表 {len(turned)} 张放好了")


def main(root, accept=(), say=print):
    """board.py refresh。全部写在草稿里，查过了才一次换上；停下的那次什么都不换。
    accept 是放行的表：数比上次少了很多、看过确实该少的（board.py refresh --accept 表名）。"""
    import time
    from . import finder, guard, site
    from .files import Lock, load
    if "raw" not in PLACES:
        raise Stop("演示版只放了最近一小段数据，不能在这里重新生成")
    began, root, accept = time.monotonic(), Path(root).resolve(), list(dict.fromkeys(accept))
    known = set(structure()["norm"]) | set(APPS) | {t for _, t, _ in finder.wanted()}
    if wrong := [t for t in accept if t not in known]:
        raise Stop(f"--accept 后面写的 {'、'.join(wrong)} 不是表名（区分大小写）")
    if not (root / "trial/_manifest/manifest.parquet").is_file() or not (other() / "_manifest/manifest.parquet").is_file():
        raise Stop(f"数据文件夹不完整：{root} 里要有 trial/，旁边要有 {other()}")
    with Lock(root), swap.drafting(root) as draft:
        if lost := missing(root):
            raise Stop(f"少了 {len(lost)} 张表的文件：\n  " + "\n  ".join(lost))
        was = inputs(root)
        apps(root, say)
        got = register(root, say)
        # 缺指标要的列、数比上次少太多：一次说全
        halt = guard.lacking(finder.wanted(), got["counts"])
        told = ["缺了指标和页面要用的列（这种不能放行，要把表补好，或者改 config/site/ 里的清单）：", *(f"  {x}" for x in halt.values())] if halt else []
        bad, passed = guard.compare(load(root / guard.LOG), got["counts"], got["panels"], got["names"], lambda t: got["called"].get(t) or {}, accept, say, halt)
        if bad:
            told += [f"有 {len(bad)} 张表比上次生成时少了很多：", *(f"  {line}" for _, line in bad),
                     "看过确实该少的，这样放行：python board.py refresh " + " ".join(f"--accept {t}" for t in [*accept, *(t for t, _ in bad)])]
        if told:
            raise Stop("\n".join(told))
        for t, line in passed:
            say(f"放行了：{line}")
        if idle := [t for t in accept if t not in {t for t, _ in passed}]:
            say(f"--accept 没用上（这几张没有比上次少）：{'、'.join(idle)}")
        by_code(root, say)
        out = site.build(root)
        if moved := [t for t, x in inputs(root).items() if x != was[t]]:
            raise Stop(f"生成到一半，{'、'.join(moved)} 的文件又变了，多半是每天的取数、转换还在跑。等它跑完再来一次")
        if passed:
            log = root / "_log/accepted.jsonl"
            before = log.read_text(encoding="utf-8") if log.is_file() else ""
            draft.path("_log/accepted.jsonl").write_text(before + "".join(json.dumps(dict(utc=_now(), table=t, what=line), ensure_ascii=False) + "\n" for t, line in passed), encoding="utf-8")
            draft.done("_log/accepted.jsonl")
        n = draft.commit()
        left = swap.fold(root)
    say(f"换上了 {n} 个文件" + (f"，其中 {left} 个正被看板开着，先放在 .next/ 里，看板照样读新的，下次 refresh 再搬" if left else ""))
    say(f"生成好了：{out['tables']} 张表，样例 {out['samples']} 张，共 {out['bytes'] / 1e6:.1f} MB，用时 {time.monotonic() - began:.0f} 秒")
    return 0
