"""和上次生成的比：有数的个数少太多就停下（board.py refresh 里，换上之前）。

每张规范表、应用表，和指标用到的贴源表，记下最近 12 期里每一期有几行、每一列有几个数（tail），还有每个文件几行。
记在 _log/norm-counts.json，和网页数据一起换上：没换上的那次不算「上次」。

门槛（12-30 数据工程师定；主对话的要求是整列空了、股票少一大半要停，新表和本来就稀疏的表不误报）：
- 同一期和同一期比：上次有的那一期，这次少了一成以上（SAME）。财报、公告、名单都能比，不受「今天本来就少」影响。
  不到 20 个数的（FEW）看 12 期加起来，少了一半以上才算。那一期整个没了（日期退回去了）算 0 个。
- 新的一期没有「同一期」可比：只看一行一个代码一天的表（panel），和上次那 12 期里最少的一期比，少两成以上（NEW）算；
  那 12 期自己就忽多忽少的（最少的一期不到平常的八成，像涨停名单），少一半以上（WILD）才算。财报和公告新的一期刚开始时本来就只有几家，不比。
- 每个文件（一年一个）的行数：文件没了，或者少了一成以上。
- 上次没有这张表、这一列的，不比，只记下。
查不出的：一天只有一个数的（宏观、利率）新的一期是空的，分不清是来源晚到还是坏了；一次少不到一成的。

确实该少的，跑 board.py refresh --accept 表名 放行，一次放一张，记在 _log/accepted.jsonl。缺指标要的列不能放行。
"""
from collections import defaultdict

LAST, SAME, NEW, WILD, FEW = 12, .9, .8, .5, 20
LOG = "_log/norm-counts.json"


def tail(c, src, have, date, rows, skip=()):
    """src 是能放进 from 的一段 SQL。{"cols": [...], "by": {期: [几行, 每列几个]}, "files": {文件: 几行}}。"""
    cols = [x for x in have if x not in skip]
    want = ", ".join(["count(*)", *(f'count("{x}")' for x in cols)])
    if date and date in have:
        got = c.execute(f"""with t as (select * from {src} where "{date}" is not null)
            select "{date}"::varchar, {want} from t where "{date}" in (select distinct "{date}" from t order by 1 desc limit {LAST}) group by 1 order by 1""").fetchall()
        by = {r[0]: list(r[1:]) for r in got}
    else:
        by = {"": list(c.execute(f"select {want} from {src}").fetchone())}
    return dict(cols=cols, by=by, files=rows)


def short(old, new, panel):
    """这张表比上次少在哪：[(哪一列（「行数」是整行）, 哪一期, 上次几个, 这次几个)]；没少是空的。"""
    out = []
    for name, n in old["files"].items():
        now = new["files"].get(name, 0)
        if now < n * SAME and n >= FEW:
            out.append(("行数", f"文件 {name.rsplit('/', 1)[-1]}", n, now))
    a, b = ({p: dict(zip(["行数", *t["cols"]], v)) for p, v in t["by"].items()} for t in (old, new))
    full, least = len(b) >= LAST, min(b, default="")
    same = [p for p in a if not (full and p < least)]       # 比这次 12 期还早的，是正常往前翻过去了
    fresh = [p for p in b if p > max(a, default="")]
    for col in ["行数", *old["cols"]]:
        was, now = [a[p][col] for p in same], [b.get(p, {}).get(col, 0) for p in same]
        bad = [(p, x, y) for p, x, y in zip(same, was, now) if x >= FEW and y < x * SAME]
        if bad:
            out.append((col, *bad[-1]))
            continue
        if sum(was) >= 5 and sum(now) * 2 < sum(was):
            out.append((col, f"最近 {len(same)} 期合计" if len(same) > 1 else same[0], sum(was), sum(now)))
            continue
        low = min((v[col] for v in a.values()), default=0)
        wild = low < sorted(v[col] for v in a.values())[len(a) // 2] * NEW if a else False     # 本来就忽多忽少：少一半才算
        if panel and len(a) >= 5 and fresh:
            bad = [(p, low, b[p].get(col, 0)) for p in fresh if low >= FEW and b[p].get(col, 0) < low * (WILD if wild else NEW) or low >= 5 and not b[p].get(col, 0)]
            if bad:
                out.append((col, *bad[-1]))
    return out


def tell(table, name, lost, called):
    """一张表一段话：先说行数，再说哪几列；一起少的不逐列念。"""
    day = lambda p: f"{p[:4]}-{p[4:6]}-{p[6:]}" if len(p) == 8 and p.isdigit() else p or "整张表"
    say = lambda x: f"{'行数' if x[0] == '行数' else called.get(x[0]) and f'{called[x[0]]}（{x[0]}）' or x[0]} {day(x[1])} 上次 {x[2]:,}，这次 {x[3]:,}"
    rows, cols = [x for x in lost if x[0] == "行数"], [x for x in lost if x[0] != "行数"]
    cols.sort(key=lambda x: x[3] / max(x[2], 1))
    some = rows[-3:] + cols[:4 if rows else 12]
    more = len(lost) - len(some)
    return f"{table}（{name}）：" + "；".join(map(say, some)) + (f"；另有 {more} 处也少了" if more else "")


def compare(before, now, panels, names, called, accept, say=print, told=()):
    """before、now：{表: tail}。返回要停下的 [(表, 一段话)] 和放行了的。told 是已经说过「没有这一列」的 (表, 列)，不说两遍。"""
    if not before:
        say("没有上次的记录可比（头一次用这一版生成）：这次只记下每张表有几个数，下次开始比")
        return [], []
    bad, passed = [], []
    for table, old in before.items():
        if table not in now:
            continue            # 整张表没了，前面已经停下
        if lost := [x for x in short(old, now[table], table in panels) if (table, x[0]) not in told]:
            line = tell(table, names.get(table, table), lost, called(table))
            (passed if table in accept else bad).append((table, line))
    fresh = [t for t in now if t not in before]
    if fresh:
        say(f"新的表，没有上次可比，只记下：{'、'.join(fresh)}")
    return bad, passed


def lacking(wanted, now):
    """指标和页面要的列，文件里没有的：{(表, 列): 一句话}。wanted 是 [(谁要的, 表, 列)]。没有数据的表不在这里说。"""
    out = defaultdict(list)
    for who, table, col in wanted:
        if table in now and now[table]["files"] and col not in now[table]["cols"]:
            out[table, col].append(who)
    return {(t, c): f"{t} 的文件里没有 {c} 这一列，用它的有：{'、'.join(dict.fromkeys(w))}" for (t, c), w in out.items()}
