"""站点数据（第二版计划 4.2～4.5）：eaqs site build 从数据目录、清单、状态、校验结果、运行记录生成 _site/。

看板网页只读 _site/ 和数据文件（Parquet），不依赖后台服务；放 GitHub、本机、工作站都一样。

生成三类文件（全部写相对路径；同样的输入逐字节相同：时间取自状态和运行记录，不取当前时间）：
- _site/index.json：总览（数据截止日、最近更新、最近检查、校验汇总、来源纯度、换源提示）、分类树
  （照 tushare 文档目录，顺序同数据目录）、每张表一行（列表和筛选用）、每张表的字段名和含义（搜索用）。
- _site/tables/<编号>.json：详情页的元数据：概览、来源、历史区间、更新频率、最近一次更新和检查、字段、
  文件（路径、大小、行数、起止日、SHA-256）、形态和控件、修订和换源。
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

TECH = ("_src", "_fetched_utc")  # 每行都带的两列：来源标记、采集时间（入库约定）
CODE_COLUMNS = ("ts_code", "index_code", "con_code", "symbol", "code", "o_code", "exchange_id", "exchange",
                "bank", "category", "curr_type", "market", "name")
OHLC = ("open", "high", "low", "close")
SAMPLE_ROWS = 10
MAX_SAFE = 2 ** 53 - 1  # 超过它的整数写成文字，浏览器里的数才不会被改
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


def shape_of(table, fields):
    """返回形态和控件配置。table 是数据目录的一行（dict），fields 是这张表的字段（按顺序的 dict 列表）。"""
    names = [f["field"] for f in fields]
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
    table = pa.concat_tables([pq.read_table(root / f["path"]) for f in chosen], promote_options="default")
    if shape["date"]:
        keys = [(shape["date"], "descending")] + [(k, "ascending") for k in shape["key"]
                                                     if k != shape["date"] and k in table.column_names]
        table = table.take(pc.sort_indices(table, sort_keys=keys, null_placement="at_end"))
    table = table.slice(0, SAMPLE_ROWS)
    columns = table.column_names
    rows = [[_json_value(r[c]) for c in columns] for r in table.to_pylist()]
    return {"columns": columns, "rows": rows, "files": [f["path"] for f in chosen],
            "order": "按日期从新到旧" if shape["date"] else "文件里的前 10 行"}


def _standby(root, manifest, failover):
    """登记的备用源：平时不进数据目录（计划 3.1），「来源一览」页从这里列出待命还是换源中、备用库里有哪段。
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
    t = pq.read_table(path, columns=["api", "utc", "kind"]).to_pylist()
    for r in t:
        item = out.setdefault(r["api"], {"total": 0, "kinds": Counter(), "last_utc": None})
        item["total"] += 1
        item["kinds"][r["kind"] or ""] += 1
        if r["utc"] and (item["last_utc"] is None or r["utc"] > item["last_utc"]):
            item["last_utc"] = r["utc"]
    return {k: {"total": v["total"], "kinds": dict(sorted(v["kinds"].items())), "last_utc": v["last_utc"]}
            for k, v in out.items()}


def ready(root):
    """生成站点数据要的输入都在（数据目录、清单、状态）。"""
    return all((root / p).is_file() for p in ("catalog/tables.parquet", "catalog/fields.parquet",
                                              "_manifest/manifest.parquet", "_status/status.json"))


def build(root, out=None):
    """生成 root/_site/（out 可另指，测试用）；返回摘要。只读数据根里的生成物和数据文件，只写 _site/。"""
    import pyarrow.parquet as pq
    from .files import load, save
    tables = pq.read_table(root / "catalog/tables.parquet").to_pylist()
    fields = pq.read_table(root / "catalog/fields.parquet").to_pylist()
    manifest = pq.read_table(root / "_manifest/manifest.parquet").to_pylist()
    status = load(root / "_status/status.json", {}) or {}
    checks = load(root / "_log/checks.json", {}) or {}
    receipts = _receipts(root)
    revisions = _revisions(root)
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
                 sha256=m["sha256"]))

    out = root / "_site" if out is None else out
    entries, search, written = [], {}, set()
    levels = Counter()
    for t in tables:
        api = t["api"]
        meta = {k: _text(v) for k, v in t.items()}
        mine = field_map.get(api, [])
        shape = shape_of(meta, mine)
        files = file_map.get(api, [])
        check = checks.get(api) or {}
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
            fields=len(mine), failover=bool(failover.get(api)))
        if level not in ("OK", "未下载") and reason:
            entry["why"] = reason  # 提醒、失败的原因原文（目录和「更新与质量」页直接显示，不用再读详情）
        if meta.get("backup") and meta["backup"] != "无":
            entry["backup"] = meta["backup"]  # 登记的备用源（待命，平时不用；「来源一览」页列出）
        entries.append(entry)
        search[api] = [[f["field"], f.get("meaning") or ""] for f in mine]
        detail = dict(
            version=VERSION, id=api, entry=entry, catalog=meta, shape=shape, fields=mine, files=files,
            doc=DOC_URL.format(docs[api]) if meta.get("source_id") == "tushare" and api in docs else None,
            check=dict(level=level, reason=reason,
                       issues=check.get("issues") or [], expected_last=check.get("expected_last"),
                       empty_units=check.get("empty_units"), checked_utc=meta.get("checked_utc")),
            update=receipts.get(api), backfill=st.get("backfill"), revisions=revisions.get(api),
            revised_cells_30d=st.get("revised_cells_30d"), failover=failover.get(api))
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
            data_end=last_update.get("end") or (status.get("last_check") or {}).get("end"),
            last_update=dict(utc=last_update.get("utc"), end=last_update.get("end"), ok=last_update.get("ok"),
                             calls=last_update.get("calls"), secs=last_update.get("secs"),
                             revised_cells=last_update.get("revised_cells"), fails=last_update.get("fails")),
            last_check=status.get("last_check"), purity=status.get("purity"),
            roles=dict(sorted(Counter(e["role"] or "" for e in entries).items())),
            failover=[f.get("notice") for f in failover.values() if f.get("notice")],
            standby=_standby(root, manifest, failover),
            bytes=status.get("data_root_bytes")),
        runs=(status.get("runs") or [])[-30:],
        tree=_tree(tables), tables=entries, fields=search)
    save(out / "index.json", index)
    written.add("index.json")
    stale = [p for p in out.rglob("*") if p.is_file() and p.relative_to(out).as_posix() not in written]
    for p in stale:  # 已经不在数据目录里的表，旧的站点文件删掉
        p.unlink()
    return dict(tables=len(entries), samples=sum(1 for w in written if w.startswith("samples/")),
                removed=len(stale), bytes=sum(p.stat().st_size for p in out.rglob("*") if p.is_file()))


def main(root):
    """eaqs site build。返回退出码，最后一行按约定（ops/protocol.py）。"""
    import time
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
        out = build(root)
    except Exception as exc:  # 重建失败（E500 找人）：网页照旧读上一次生成的站点数据；最后一行仍按约定，不是一屏报错
        print(f"EAQS HUMAN: E500 站点数据生成失败（{type(exc).__name__}：{str(exc)[:160]}），看板还是上一次生成的",
              flush=True)
        return 4
    finally:
        lock.__exit__(None, None, None)
    print(f"EAQS OK site 站点数据已生成：{out['tables']} 张表，样例 {out['samples']} 张，"
          f"共 {out['bytes'] / 1e6:.1f} MB，用时 {time.monotonic() - began:.1f} 秒"
          + (f"，删掉旧文件 {out['removed']} 个" if out["removed"] else ""), flush=True)
    return 0
