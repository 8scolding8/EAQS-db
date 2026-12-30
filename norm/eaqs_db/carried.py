"""来源表查出来的问题，转成规范表以后还在的，写到规范表上；应用表再从用到的规范表接过去。

规矩（12-30 改看板的主对话定，用户没有逐条看过）：
- 照结构表登记的来源带（config/norm/structure.json 的 src、每列的 api）。
- 只带时间对得上的：来源表下完了全部历史、规范表只有一段的，那一段之外的不带。来源表本身就是同一次试跑的，不用比。
- 主来源（主键从它来的）的问题算整张表的；只引用了几列的，写明是哪几列，日子也只看这几列有数的那一段（月收益率 2021 年以前是空的，早年日线缺几天和它无关）。
  结构表没登记是哪几列的不带，列进返回的第二项。
- 转的时候处理掉了的不带：HANDLED 里写明的，和去规范表里数过、已经没有的（写着 0 的价格、超过 100% 的占比、停在早几天的代码）。
- 说法用来源表登记好的那句（config/site/usable.csv），前面写明是哪张来源表。登记成「能用」的只是说明，不是问题，不带。
"""
import re

HANDLED = {
    ("stk_limit", "零价"): "转的时候 0 改成了空",
    ("dividend", "重复行"): "转的时候一次分红只留一行",
}
WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _inside(period, first, last):
    """这条提醒说的日子，在不在这张表的起止日里。两边写法长短不一样时比前几位；没写日子的算在。"""
    ends = [x.strip() for x in str(period or "").split("至")]
    if not ends[0] or not first or not last:
        return True
    n = min(len(first), len(ends[0]))
    return ends[0][:n] <= last[:n] and ends[-1][:n] >= first[:n]


def _columns(fields, api, touched):
    """规范表里从这张来源表来的列。touched 是出问题的那几个来源列：只留直接照它写、或者只乘了个数的。"""
    own = [f for f in fields if api in (f["api"] or []) and f["how"] != "暂无"]
    if not touched:
        return own
    out = []
    for f in own:
        used = set(WORD.findall(str(f.get("sql") or f["src"] or "")))
        if len(used) == 1 and used <= set(touched):
            out.append(f)
    return out


def _still(c, src, kind, cols, shape, last, expected):
    """去规范表里数，这个问题还在不在：返回 (还剩几处, 是哪几列)；数不了的返回 None，当它还在。"""
    if kind in ("零价", "没披露", "占比越界"):
        test = '"{0}" not between 0 and 100' if kind == "占比越界" else '"{0}" = 0'
        if not cols:
            return 0, []
        got = c.execute(f"select {', '.join('count(*) filter (' + test.format(f['f']) + ')' for f in cols)} from {src}").fetchone()
        return sum(got), [f for f, n in zip(cols, got) if n]
    if kind == "没到最后一天" and shape["date"] and shape["code"]:
        # 早就不出数的（停编的指数）不算：只数最近 12 期里还有过数的
        n = c.execute(f"""with a as (select "{shape['code']}" k, max("{shape['date']}") d from {src} group by 1), b as (select distinct "{shape['date']}" d from {src} order by 1 desc limit 12)
            select count(*) from a where d < '{last}' and d >= (select min(d) from b)""").fetchone()[0]
        return (n or (last or "") < expected), cols
    return None


def _span(c, src, cols, date):
    """这几列里有数的第一天和最后一天；一个数都没有返回 (None, None)。"""
    have = " or ".join(f'"{f["f"]}" is not null' for f in cols)
    return c.execute(f'select min("{date}")::varchar, max("{date}")::varchar from {src} where {have}').fetchone()


def carry(c, norm, apps, tables, checks, details, said, look, src, full, formal):
    """返回 ({表: [一条提醒…]}, [没带的，写明为什么])。
    norm、apps 是结构；tables 是 {表: 目录的一行}；said 是 finder.usable()；src(表) 给出读这张表的 SQL；full 是有全部历史的来源表，formal 是有全部历史的规范表。"""
    from . import site
    out, left = {}, []

    def told(api, item):
        return said.get((api, item["kind"])) or (said.get(("*", item["kind"])) if item["level"] == "WARN" else None) or {}

    def take(entries, first, last, end):
        """留下时间对得上的，照原因归类；另带每一类有哪几天（往应用表带的时候要用）。"""
        keep = [e for e in entries if e.get("level") in ("WARN", "FAIL") and _inside(e.get("period"), first, last)]
        items = site._issues(keep, [], end)
        for i in items:
            i["at"] = sorted({str(e.get("period") or "") for e in keep if site._issues([e], [], end)[0]["kind"] == i["kind"]})
        return items

    for name, t in norm.items():
        mine, keys = tables[name], {a for f in t["fields"] if f["k"] for a in f["api"] or []}
        first, last = mine["first_date"], mine["last_date"]
        if not mine["rows"]:
            continue
        for api in t["src"]:
            check, theirs = checks.get(api) or {}, tables.get(api)
            if theirs is None or check.get("level") in (None, "OK", "未下载"):
                continue
            main, history = api in keys if keys else api == t["src"][0], api in full
            if history and not (first and last) and name not in formal:
                continue        # 名单类的试算表没有起止日，说不出和早年的问题有没有关系
            for i in take(site._entries(check, details.get(api)), *((first, last) if history else (None, None)), theirs["last_date"]):
                kind, word = i["kind"], told(api, i)
                if word.get("can") == "ok" or (api, kind) in HANDLED:
                    continue
                cols = _columns(t["fields"], api, i["fields"])
                if kind == "没到最后一天" and not main or not cols and (i["fields"] or not main):
                    left.append(f"{name} ← {api}（{kind}）：" + ("只拿它当参照，停在早几天的是别的代码" if kind == "没到最后一天" else ("出问题的那几列没有直接搬进来，或者结构表没登记哪一列用到它" if i["fields"] else "结构表没登记是哪几列用到它")))
                    continue
                if not main and history and name not in formal and look[name]["date"]:
                    a, b = _span(c, src(name), cols, look[name]["date"])
                    if not a or not any(_inside(p, a, b) for p in i["at"]):
                        continue
                now = _still(c, src(name), kind, cols, look[name], last, max(i["at"]))
                if now is not None:
                    if not now[0]:
                        continue
                    cols = now[1]
                    i.update(n=int(now[0]), k=1)
                which = "、".join(f["n"] or f["f"] for f in cols)
                note = f"只影响这几列：{which}。" if not main else f"这张表里还有的是这几列：{which}。" if i["fields"] else ""
                out.setdefault(name, []).append(dict(kind=kind, level="WARN", fields=[f["f"] for f in cols] if note else [], n=i["n"], k=i["k"], days=i["days"], at=i["at"], **{"from": api},
                    can=word.get("can") or "ask", say=f"来源表 {api}（{theirs['name']}）：{word.get('say') or f'有提醒（{kind}），还没逐条核对。'}{note}", fix=word.get("fix") or "", **({"only": word["only"]} if word.get("only") else {})))
    for name, t in apps.items():
        mine = tables[name]
        for n, one in enumerate(t["src"]):
            check, theirs = checks.get(one) or {}, tables[one]
            own = [dict(i, say=f"用到的 {one}（{theirs['name']}）：{w['say']}", can=w["can"], fix=w["fix"], **{"from": one})
                   for i in take(check.get("issues") or [], None, None, theirs["last_date"]) if (w := told(one, i) or dict(can="ask", say=f"有提醒（{i['kind']}），还没逐条核对。", fix="")) and w["can"] != "ok"]
            for i in [*own, *(dict(x, say=f"用到的 {one}（{theirs['name']}），{x['say']}") for x in out.get(one, []))]:
                if any(_inside(p, mine["first_date"], mine["last_date"]) for p in i["at"] or [""]):
                    extra = "" if n == 0 else "这里只拿它配名字、核名单。"
                    out.setdefault(name, []).append(dict(i, level="WARN", fields=[], say=i["say"] + extra))
    return {k: [{a: b for a, b in i.items() if a != "at"} for i in v] for k, v in out.items()}, left
