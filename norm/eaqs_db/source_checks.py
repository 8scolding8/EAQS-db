"""S2 来源规则的校验（第二版计划 3.2 第 4、5 条；故障码 E205）。

来源纯度：
- tushare 目录 raw/tushare/<接口>/ 里每一行的 _src 必须是「tushare/<接口>」。混入任何别的来源的行，
  这张表判失败，看板「tushare 数据集混入其他来源的行数」不为 0；
- 其他来源 raw/<来源>/<名称>/、备用源 standby/<来源>/<名称>/ 同理，必须是「<来源>/<名称>」；
- 没登记的目录、不在三层目录结构里的数据文件也不合规：记在 check-run.json 的 purity 里，eaqs doctor 报 E205。
先看 Parquet 自带的统计（每个行组 _src 的最小值、最大值都等于应有的值且没有空值），统计不全才读这一列。

非 tushare 数据集（替代源、用户上传）入库了的才校验：列与登记一致、主键不重复（含跨分区）、日期格式、
分区日期、来源标记、行数与入库回执一致、原文件留档的 SHA-256、登记改过没重做入库；替代源目前没有
自动更新模块，末日落后只提醒；用户上传的写明数据到哪天、不自动更新。

换源期间（eaqs failover open 经人批准）在该 tushare 表的校验结果里加一条提醒。
tushare 表的条目只在混入其他来源或换源时才改，平时与 S1 逐字相同。
"""
import re
from collections import Counter

import pandas as pd
pd.set_option("compute.use_numexpr", False)
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from .catalog import SPECS
from .files import load, sha
from .layout import archive, data_files, folder, src_tag, stray_files

KIND = {"str": pa.string(), "float": pa.float64(), "int": pa.int64()}
PATTERN = {"date8": (r"\d{8}", "%Y%m%d"), "month6": (r"\d{6}", "%Y%m"), "quarter": (r"\d{4}Q[1-4]", None)}
ORDER = {"FAIL": 3, "WARN": 2, "OK": 1}


def foreign_rows(f, expected):
    """文件里 _src 不是 expected 的行数（空值也算）。没有 _src 列或类型不对，整份都算。"""
    pf = pq.ParquetFile(f)
    names = pf.schema_arrow.names
    if "_src" not in names:
        return pf.metadata.num_rows
    i = names.index("_src")
    clean = True
    for r in range(pf.num_row_groups):
        group = pf.metadata.row_group(r)
        if not group.num_rows:
            continue
        st = group.column(i).statistics
        if not (st is not None and st.has_min_max and st.has_null_count and st.null_count == 0
                and st.min == expected and st.max == expected):
            clean = False
            break
    if clean:
        return 0
    values = pf.read(columns=["_src"])["_src"]
    try:
        values = values.cast(pa.string())
    except (pa.ArrowInvalid, pa.ArrowNotImplementedError):
        return len(values)
    same = pc.sum(pc.equal(values, expected)).as_py() or 0
    return len(values) - same


def purity(root, reg, cache=None):
    """来源纯度摘要：tushare 目录混入的行数（按接口）、其他目录混入的行数（按目录）、没登记的目录、散放的文件。"""
    active, standby = set(reg.active()), set(reg.standby())
    tushare, other = Counter(), Counter()
    tables, unregistered = set(), set()
    files = 0
    for f, ident, is_standby in data_files(root):
        source, name = f.parent.parent.name, f.parent.name
        home = f.parent.relative_to(root).as_posix()
        if is_standby:
            known = ident in standby
        elif source == "tushare":
            known = ident in SPECS
        else:
            known = ident in active
        if not known:
            unregistered.add(home)
            continue
        rel = f.relative_to(root).as_posix()
        bad = None
        if cache is not None:
            try:
                bad = cache.get(rel, "purity")
            except KeyError:
                bad = None
        if bad is None:
            bad = foreign_rows(f, f"{source}/{name}")
            if cache is not None:
                try:
                    cache.put(rel, "purity", bad)
                except KeyError:
                    pass
        if source == "tushare" and not is_standby:
            tables.add(name)
            files += 1
            if bad:
                tushare[name] += bad
        elif bad:
            other[home] += bad
    stray = [f.relative_to(root).as_posix() for f in stray_files(root)]
    return dict(tushare_tables=len(tables), tushare_files=files,
                tushare_foreign_rows=sum(tushare.values()), foreign_rows=sum(other.values()),
                tushare=dict(sorted(tushare.items())), other=dict(sorted(other.items())),
                unregistered=sorted(unregistered), stray=stray)


def clean(summary):
    """纯度摘要全为 0：没有混入、没有没登记的目录、没有散放的文件。"""
    return bool(summary) and not (summary["tushare_foreign_rows"] or summary["foreign_rows"]
                                  or summary["unregistered"] or summary["stray"])


def merge(result, issue):
    """在一条校验结果里加一项：级别只升不降，原因写在最前面。"""
    level = result.get("level")
    if ORDER.get(issue["level"], 0) > ORDER.get(level, 0):
        level = issue["level"]
    old = result.get("reason") or ""
    reason = old
    if issue["level"] != "OK":
        reason = issue["reason"] + ("，" + old if old and result.get("level") in ("WARN", "FAIL") else "")
    return dict(result, level=level, issues=[*result.get("issues", []), issue], reason=reason)


def inspect_dataset(root, item, receipt, files, end, cal):
    """一个入库了的非 tushare 数据集的校验结果，格式与 tushare 表相同。"""
    ident = item["id"]
    tag = src_tag(ident)
    reference = end or ""
    events = []

    def emit(level, rule, period, reason, field="", n=None):
        events.append(dict(level=level, rule=rule, period=str(period or reference), reason=reason,
                           field=field, n=n))

    names = [f["name"] for f in item["fields"]] + ["_src", "_fetched_utc"]
    kinds = {**{f["name"]: KIND[f["type"]] for f in item["fields"]},
             "_src": pa.string(), "_fetched_utc": pa.string()}
    converts = {f["name"]: f["convert"] for f in item["fields"] if f.get("convert")}
    date, part = item["date"], item["part"]
    total = 0
    first = last = None
    keys = []
    schema_ok = True
    if receipt is None:
        emit("FAIL", "入库回执", reference, f"有数据文件但没有入库回执 _log/ingest/{ident}.json，不是 eaqs ingest 写入的")
    elif not files:
        emit("FAIL", "列与登记一致", reference, "有入库回执，但没有数据文件")
    for f in files:
        pf = pq.ParquetFile(f)
        schema = pf.schema_arrow
        if schema.names != names or any(schema.field(k).type != kinds[k] for k in names):
            cols = [k for k in names if k not in schema.names or schema.field(k).type != kinds[k]]
            cols += [k for k in schema.names if k not in names]
            emit("FAIL", "列与登记一致", reference, f.name + " 列或类型不符 " + (",".join(cols) or "列序"),
                 field=",".join(cols))
            schema_ok = False
            continue
        df = pf.read().to_pandas()
        total += len(df)
        if date:
            label = f.stem[len(part) + 1:] if f.stem.startswith(part + "_") else ""
            inside = df[date].astype("string").str.startswith(label).fillna(False).all() if label else False
            if not re.fullmatch(r"\d{4}", label) or not inside:
                emit("FAIL", "分区日期", reference, f"{f.name} 分区日期不符（按年分区，文件名 {part}_YYYY.parquet）")
            if len(df):
                lo, hi = df[date].min(), df[date].max()
                if not pd.isna(lo):
                    first = min(first or lo, lo)
                    last = max(last or hi, hi)
        elif f.stem != part:
            emit("FAIL", "分区日期", reference, f"{f.name}：没有日期列的数据集只有一个文件 {part}.parquet")
        for col, conv in converts.items():
            values = df[col].dropna().astype(str)
            pattern, fmt = PATTERN[conv]
            bad = ~values.str.fullmatch(pattern)
            if fmt:
                bad |= pd.to_datetime(values.where(~bad), format=fmt, errors="coerce").isna()
            if bad.any():
                emit("FAIL", "日期格式", reference,
                     f"{f.name} 的 {col} 有 {int(bad.sum())} 个值不是 {conv} 格式，样例 {values[bad].iloc[0]}",
                     field=col, n=int(bad.sum()))
        wrong = int((~df["_src"].eq(tag).fillna(False)).sum())
        if wrong:
            emit("FAIL", "来源纯度", reference, f"{f.name} 有 {wrong} 行的来源标记不是 {tag}（E205）",
                 field="_src", n=wrong)
        empty = int(df["_fetched_utc"].isna().sum())
        if empty:
            emit("WARN", "采集时间", reference, f"{f.name} 有 {empty} 行没有采集时间", field="_fetched_utc", n=empty)
        keys.append(df[item["key"]])
    if keys:
        table = pd.concat(keys, ignore_index=True)
        label = "+".join(item["key"])
        nulls = int(table.isna().any(axis=1).sum())
        if nulls:
            emit("FAIL", "主键不重复", reference, f"主键 {label} 为空 {nulls} 行", n=nulls)
        dupes = int(table.duplicated().sum())
        if dupes:
            emit("FAIL", "主键不重复", reference, f"主键 {label} 重复 {dupes} 行（含跨分区）", n=dupes)
    if receipt is not None:
        if schema_ok and receipt.get("rows") != total:
            emit("FAIL", "行数与入库回执一致", reference, f"数据文件共 {total} 行，入库回执记 {receipt.get('rows')} 行")
        home = archive(root, ident)
        for entry in receipt.get("files", []):
            p = home / entry["name"]
            if not p.is_file():
                emit("FAIL", "原文件留档", reference, f"留档缺原文件 {entry['name']}")
            elif sha(p) != entry["sha256"]:
                emit("FAIL", "原文件留档", reference, f"留档的 {entry['name']} 与入库回执的 SHA-256 不符")
        if receipt.get("spec_sha256") != item["spec_sha256"]:
            emit("WARN", "登记与入库一致", reference,
                 f"登记改过，现有数据是按旧登记入库的；执行 eaqs ingest {ident} 用留档的原文件重做")
    due = None
    if item["role"] == "替代源" and item.get("period") == "date8" and cal and reference:
        due = max((d for d in cal if d <= reference), default=None)
        if due and (last is None or last < due):
            emit("WARN", "最新日期不落后", due,
                 f"末日 {last or '无'} 早于期望 {due}。替代源目前没有自动更新模块，要人工重新入库")
    if item["role"] == "用户上传":
        emit("OK", "用户上传", last or reference,
             f"用户提供的文件，数据到 {last or '原文件末尾（无日期列）'}，不自动更新")
    bad = [e for e in events if e["level"] != "OK"]
    if not bad:
        emit("OK", "综合校验", last or reference, "所适用的校验均通过")
    level = "FAIL" if any(e["level"] == "FAIL" for e in bad) else "WARN" if bad else "OK"
    reason = "，".join(dict.fromkeys(e["reason"] for e in bad))
    if len(reason) > 750:
        reason = reason[:750] + f"… 共 {len(bad)} 条，见 checks.json"
    return dict(level=level, reason=reason, issues=events, availability="有数据" if total else "未入库",
                expected_last=due or last, empty_units=0)


def ingested(root, reg, logs=None):
    """入库了的非 tushare 数据集：[(编号, 登记, 回执, 数据文件)]。有回执或有数据文件就算。"""
    log_root = logs or root
    out = []
    for ident in reg.active():
        receipt = load(log_root / "_log/ingest" / (ident + ".json"))
        files = sorted(folder(root, ident).glob("*.parquet"))
        if receipt is not None or files:
            out.append((ident, reg.get(ident), receipt, files))
    return out


def finish(root, results, end, cal, *, logs=None, cache=None, reg=None, datasets=None):
    """tushare 各表校验完之后调用：来源纯度、非 tushare 数据集、换源提醒。就地改 results，返回纯度摘要。"""
    from sources import load as registry
    reg = reg or registry(root=root)
    log_root = logs or root
    pure = purity(root, reg, cache)
    for api, n in pure["tushare"].items():
        if api in results:
            results[api] = merge(results[api], dict(
                level="FAIL", rule="来源纯度", period=end,
                reason=f"tushare 目录混入其他来源的行 {n} 行（E205），这张表停止对外发布", field="_src", n=n))
    for ident, item, receipt, files in (ingested(root, reg, log_root) if datasets is None else datasets):
        results[ident] = inspect_dataset(root, item, receipt, files, end, cal)
    switches = load(log_root / "_log/failover.json", {})
    for api, switch in sorted(switches.items()):
        if api in results:
            results[api] = merge(results[api], dict(level="WARN", rule="换源中", period=switch["from"],
                                                    reason=switch["notice"], field="", n=None))
    return pure
