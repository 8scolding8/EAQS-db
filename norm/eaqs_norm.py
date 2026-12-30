"""取数：把数据库里的一张表取成 pandas 表格。只读本机文件，不联网，没有行数上限。

    import eaqs_norm as db

    df = db.get("AShareEODPrices", codes=["600519.SH"], start="20261201", end="20261229",
                fields=["TRADE_DT", "S_INFO_WINDCODE", "S_DQ_CLOSE"])
    df = db.sql("SELECT TRADE_DT, count(*) AS n FROM AShareEODPrices WHERE TRADE_DT >= '20261201' GROUP BY 1 ORDER BY 1")
    db.stocks()                 # 在市的 A 股：代码、名称、申万一级行业
    db.tables("日行情")          # 按中文名、英文名找表
    db.fields("AShareEODPrices")  # 这张表有哪些列、单位、怎么来的
    db.moved("daily.close")     # 旧名字现在在哪张表哪一列

- 表名写英文名：规范层（AShareEODPrices）、应用层（APP_…）、贴源层（daily）都认。
- 来源后来撤掉的行还留在库里（CHANGE_FLAG = 来源撤掉），取数时自动去掉。
- 日期写法：每天的数 20261229，月度 202612，季度 2026Q3；月度、季度写成 20261229 也认。
- 要装 duckdb 和 pandas。数据位置默认是本文件旁边的 data 文件夹，环境变量 EAQS_DATA 可以改。
"""
import csv
from functools import lru_cache
import json
import os
from pathlib import Path
import re

from eaqs_db import norm

HOME = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("EAQS_DATA") or HOME / "data")
MEMORY = os.environ.get("EAQS_MEMORY", "4GB")   # 一次查询最多用多少内存
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_.]*")
__all__ = ["get", "sql", "stocks", "tables", "fields", "moved"]


def _read(rel):
    return json.loads(norm.place(ROOT, f"_site/{rel}").read_text(encoding="utf-8"))


@lru_cache(None)
def _index():
    return {t["id"]: t for t in _read("index.json")["tables"]}


@lru_cache(None)
def _meta(table):
    if table not in _index():
        near = [t["id"] for t in _index().values() if t["id"].lower() == str(table).lower()]
        raise KeyError(f"没有 {table} 这张表" + (f"，是不是 {near[0]}" if near else "。用 db.tables(\"关键字\") 找表名"))
    return _read(f"tables/{table}.json")


def _paths(table, start=None, end=None):
    """这张表的文件；给了日期就只留可能有那几天的。"""
    files = [f for f in _meta(table)["files"] if f["rows"]]
    keep = [f for f in files if not (start and f["last"] and f["last"] < _day(start, "0")) and not (end and f["first"] and f["first"] > _day(end, "9"))]
    keep = keep or files[-1:]          # 一个都不剩时也要给出列名，条件照样会筛成空表
    if not keep:
        raise ValueError(f"{table} 还没有数据")
    return [str(norm.place(ROOT, f["path"])) for f in keep]


def _day(value, pad):
    """库里的写法 → 八位，用来和文件的起止日期比。"""
    s = str(value)
    if m := re.fullmatch(r"(\d{4})Q([1-4])", s):
        s = m[1] + f"{int(m[2]) * 3 - (2 if pad == '0' else 0):02d}"
    return s.ljust(8, pad)


def _date(value, kind, what):
    """各种写法 → 这张表存的写法。"""
    if value in (None, ""):
        return None
    s = str(value).strip().upper().replace("-", "")
    if kind == "quarter":
        if re.fullmatch(r"\d{4}Q[1-4]", s):
            return s
        if re.fullmatch(r"\d{6}(\d\d)?", s):
            return f"{s[:4]}Q{(int(s[4:6]) + 2) // 3}"
    elif kind == "month" and re.fullmatch(r"\d{6}(\d\d)?", s):
        return s[:6]
    elif kind not in ("month", "quarter") and re.fullmatch(r"\d{8}", s):
        return s
    raise ValueError(f"{what} 写成 {value} 不认识：" + {"month": "月度的数写 202612", "quarter": "季度的数写 2026Q3"}.get(kind, "写 20261229"))


def _q(name):
    return '"' + str(name).replace('"', '""') + '"'


def _from(paths):
    return "read_parquet([" + ", ".join("'" + p.replace("'", "''") + "'" for p in paths) + "], union_by_name = true, hive_partitioning = false)"


def _alive(table):
    return f"\"CHANGE_FLAG\" IS DISTINCT FROM '{norm.GONE}'" if any(f["field"] == "CHANGE_FLAG" for f in _meta(table)["fields"]) else ""


def _run(query, args=()):
    import duckdb
    c = duckdb.connect()
    try:
        c.execute(f"SET memory_limit = '{MEMORY}'")
        c.execute("SET preserve_insertion_order = false")
        for table, view in (args if isinstance(args, dict) else {}).items():
            c.execute(f"CREATE VIEW {_q(table)} AS {view}")
        return c.execute(query, None if isinstance(args, dict) else list(args)).df()
    finally:
        c.close()


def get(table, start=None, end=None, codes=None, fields=None):
    """取一张表。start、end 两头都包括；codes 是代码的列表；fields 是要哪几列，不写就全要。按主键排好序。"""
    meta = _meta(table)
    shape, have = meta["shape"], [f["field"] for f in meta["fields"]]
    if isinstance(codes, str):
        codes = [codes]
    if isinstance(fields, str):
        fields = [fields]
    wrong = [f for f in fields or [] if f not in have]
    if wrong:
        raise KeyError(f"{table} 没有这几列：{', '.join(wrong)}。用 db.fields(\"{table}\") 看有哪些列")
    if (start or end) and not shape["date"]:
        raise ValueError(f"{table} 不分日期，去掉 start、end")
    if codes is not None and not shape["code"]:
        raise ValueError(f"{table} 不是一行一个代码，去掉 codes")
    start, end = _date(start, shape["date_kind"], "start"), _date(end, shape["date_kind"], "end")
    where, args = [w for w in [_alive(table)] if w], []
    if start:
        where.append(f"{_q(shape['date'])} >= ?")
        args.append(start)
    if end:
        where.append(f"{_q(shape['date'])} <= ?")
        args.append(end)
    if codes is not None:
        codes = [str(c) for c in codes]
        where.append(f"{_q(shape['code'])} IN (SELECT unnest(?::VARCHAR[]))")
        args.append(codes)
    query = f"SELECT {', '.join(map(_q, fields or have))} FROM {_from(_paths(table, start, end))}"
    if where:
        query += " WHERE " + " AND ".join(where)
    if shape["key"]:
        query += " ORDER BY " + ", ".join(map(_q, shape["key"]))
    return _run(query, args)


def sql(query):
    """用 SQL 查，表名写英文名。只读：用到哪几张表就挂哪几张。"""
    low = {t.lower(): t for t in _index()}
    said = {low[w.lower()] for w in NAME.findall(str(query)) if w.lower() in low}
    views = {}
    for t in sorted(said):
        if any(f["rows"] for f in _meta(t)["files"]):
            keep = _alive(t)
            views[t] = f"SELECT * FROM {_from(_paths(t))}" + (f" WHERE {keep}" if keep else "")
    return _run(query, views)


def stocks():
    """现在在市的 A 股：代码、名称、申万一级行业。"""
    import pandas as pd
    w = _read("words.json")
    rows = [(c, n, k or None) for (c, n, *_), k in zip(w["stocks"], w["sw"], strict=True)]   # sw 和 stocks 一行对一行
    return pd.DataFrame(rows, columns=["代码", "名称", "申万一级行业"])


def tables(word=""):
    """按中文名、英文名、来源表名找表。"""
    import pandas as pd
    w = str(word).lower()
    rows = [(t["id"], t["name"], t["layer"], t["stage"], t["first"], t["last"], t["rows"]) for t in _index().values()
            if w in t["id"].lower() or w in (t["name"] or "").lower() or w in " ".join(t.get("from") or []).lower()]
    return pd.DataFrame(rows, columns=["表名", "中文名", "哪一层", "做到哪一步", "从哪天", "到哪天", "行数"])


def fields(table):
    """一张表有哪些列。"""
    import pandas as pd
    return pd.DataFrame([(f["field"], f.get("name") or f.get("meaning"), f.get("unit"), f.get("how"), f.get("note")) for f in _meta(table)["fields"]],
                        columns=["列名", "中文名", "单位", "怎么来的", "说明"])


def moved(old):
    """旧看板里的「表.列」现在在哪：daily.close → AShareEODPrices.S_DQ_CLOSE。没搬的原样返回。"""
    with open(HOME / "config/norm/moved.csv", encoding="utf-8-sig", newline="") as h:
        return next((r["new"] for r in csv.DictReader(h) if r["old"] == old), old)
