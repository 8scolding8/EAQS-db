"""来源登记表的读取和闸门（第二版计划 3.2 第 1～3 条）。

两份登记表，写法相同，合并后一起核对：
- sources/registry.toml（进代码仓库）：各来源，以及可见范围为 public 的数据集（如东方财富 10 年国债）。
- 数据根里的 registry.local.toml（本机登记表，跟着数据走，不进代码仓库）：可见范围为 internal、restricted 的
  数据集，如用户给的文件。这份只许放这两种，公开的数据集写在这里会被拒（E206）；没有这份文件就只读仓库里那份。
  仓库里那份要能单独通过核对（全新机器上没有本机登记表）。

只用标准库：合同（eaqs_db/contracts.json）直接按 JSON 读，不导入采集包，
所以自检、测试、取数包和采集包都能用它，装依赖之前也能跑。

规则（不合规就抛 RegistryError，调用方报错停下）：
1. 一个数据集只有一个在用来源。tushare 的表就是合同里的接口，在用来源固定是 tushare，不在登记表里写；
   其他来源的数据集编号写成「来源.名称」，名称相同算同一个数据集，在用的只能有一个。
2. tushare 能取的数据不许登记别的在用来源：每个非 tushare 数据集都要写 tushare_api（tushare 里对应的接口，
   没有写「无」）；它在权限表里是「能取」或「能调通，0 行」就拒绝。名称和 tushare 接口同名的只能是备用源。
3. 替代源必须写齐 why_not_tushare、evidence、decided_by、review_on。
"""
import csv
import datetime as dt
import hashlib
import json
from pathlib import Path
import re
import tomllib

HOME = Path(__file__).resolve().parent.parent
REGISTRY = HOME / "sources" / "registry.toml"
LOCAL = "registry.local.toml"  # 本机登记表的文件名，放在数据根里
PERMISSIONS = HOME / "sources" / "tushare" / "permissions.csv"
CONTRACTS = HOME / "eaqs_db" / "contracts.json"

MAIN = "主源"
SUBSTITUTE, UPLOAD, STANDBY = "替代源", "用户上传", "备用源"
ACTIVE_ROLES = (SUBSTITUTE, UPLOAD)
ROLES = (SUBSTITUTE, UPLOAD, STANDBY)
VISIBILITY = ("public", "internal", "restricted")
# 12-15 权限总表「实测原文」开头的结论里算作「tushare 能取」的两种（247 + 2 = 249 个接口）
AVAILABLE = ("能取", "能调通，0 行")
TYPES = ("str", "float", "int")
CONVERTS = ("date8", "month6", "quarter")
FORMATS = ("parquet", "csv", "xlsx")
NAME = re.compile(r"[a-z][a-z0-9_]*")
SOURCE = re.compile(r"[a-z][a-z0-9]*")
DATASET = re.compile(r"([a-z][a-z0-9]*)\.([a-z][a-z0-9_]*)")
TOP = {"version", "sources", "datasets"}
SOURCE_KEYS = {"name", "role", "docs", "note"}
DATASET_KEYS = {"name", "role", "visibility", "group", "freq", "tushare_api", "tushare_note", "why_not_tushare",
                "evidence", "decided_by", "review_on", "origin", "description", "note", "key", "date",
                "fetched", "file", "fields", "backs"}
FIELD_KEYS = {"name", "from", "type", "convert", "meaning", "unit"}
FILE_KEYS = {"paths", "docs", "format", "encoding", "sheet", "sheets", "skip_sheets", "drop_null"}


class RegistryError(ValueError):
    """登记表不合规。problems 是逐条的中文说明。"""

    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__("；".join(self.problems))


def contracts(path=CONTRACTS):
    """合同里的 tushare 接口名（入库的 190 张表）。"""
    return frozenset(json.loads(Path(path).read_text("utf-8")))


def contract_specs(path=CONTRACTS):
    """合同全文：{接口名: {types, key, date, mode, ...}}。备用源的字段要对得上它备的 tushare 表。"""
    return json.loads(Path(path).read_text("utf-8"))


def partition_column(spec):
    """tushare 表的分区日期列（快照表没有），与 eaqs_db.store.partition_date 相同。"""
    return None if spec.get("mode") == "snapshot" else spec.get("date")


def permissions(path=PERMISSIONS):
    """12-15 权限总表的实测结论：{接口名: {name, result, tested_utc}}。"""
    with Path(path).open(encoding="utf-8", newline="") as h:
        rows = list(csv.DictReader(h))
    table = {r["api"]: r for r in rows}
    if len(table) != len(rows) or not rows or set(rows[0]) != {"api", "name", "result", "tested_utc"}:
        raise RegistryError(["sources/tushare/permissions.csv 格式不对或接口名重复"])
    return table


def available(path=PERMISSIONS):
    """tushare 能取的接口（12-15 实测「能取」「能调通，0 行」）。"""
    return frozenset(k for k, v in permissions(path).items() if v["result"] in AVAILABLE)


def split(dataset):
    """数据集编号 → (来源, 名称)。tushare 的表就是接口名，来源记为 tushare。"""
    m = DATASET.fullmatch(dataset) if isinstance(dataset, str) else None
    if m:
        return m.group(1), m.group(2)
    if isinstance(dataset, str) and NAME.fullmatch(dataset):
        return "tushare", dataset
    raise ValueError(f"数据集编号不合法：{dataset!r}（tushare 用接口名，其他来源写成「来源.名称」）")


def dataset_id(source, name):
    return name if source == "tushare" else f"{source}.{name}"


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _date(value):
    if isinstance(value, dt.date) and not isinstance(value, dt.datetime):
        return value.isoformat()
    if isinstance(value, str):
        try:
            return dt.date.fromisoformat(value).isoformat()
        except ValueError:
            return None
    return None


class Registry:
    """校验过的登记表。datasets 只有非 tushare 的数据集；tushare 的表在 self.tushare；
    self.local 是登记在本机登记表里的那些（内部、受限）。"""

    def __init__(self, sources, datasets, tushare, perms, local=frozenset()):
        self.sources = sources
        self.datasets = datasets
        self.tushare = tushare
        self.permissions = perms
        self.local = frozenset(local)

    def get(self, dataset):
        return self.datasets.get(dataset)

    def role(self, dataset):
        if dataset in self.tushare:
            return MAIN
        item = self.datasets.get(dataset)
        return item["role"] if item else None

    def active(self):
        """在用的非 tushare 数据集（替代源、用户上传），按编号排序。"""
        return [k for k, v in sorted(self.datasets.items()) if v["role"] in ACTIVE_ROLES]

    def standby(self, backs=None):
        return [k for k, v in sorted(self.datasets.items())
                if v["role"] == STANDBY and (backs is None or v["backs"] == backs)]

    def source_name(self, source):
        return self.sources.get(source, {}).get("name", source)

    def summary(self):
        roles = [v["role"] for v in self.datasets.values()]
        return dict(tushare=len(self.tushare), substitute=roles.count(SUBSTITUTE),
                    upload=roles.count(UPLOAD), standby=roles.count(STANDBY))


def spec_hash(item):
    """登记内容的摘要：登记改了，入库就要重做。"""
    text = json.dumps(item, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _fields(ident, raw, problems):
    out = []
    if not isinstance(raw, list) or not raw:
        problems.append(f"{ident}：fields 要写成非空列表")
        return out
    for n, f in enumerate(raw, 1):
        where = f"{ident} 第 {n} 个字段"
        if not isinstance(f, dict):
            problems.append(f"{where}：要写成 {{ name = …, from = …, type = … }}")
            continue
        extra = set(f) - FIELD_KEYS
        if extra:
            problems.append(f"{where}：不认识的项 {sorted(extra)}")
        name, kind, convert = f.get("name"), f.get("type"), f.get("convert")
        if not isinstance(name, str) or not NAME.fullmatch(name):
            problems.append(f"{where}：name 要用小写英文标识符（字母开头，不以 _ 开头）")
        if not _text(f.get("from")):
            problems.append(f"{where}：from 要写原文件里的列名（第 1 列写 \"#0\"，页名写 \"#sheet\"）")
        if kind not in TYPES:
            problems.append(f"{where}：type 只能是 {'、'.join(TYPES)}")
        if convert is not None and (convert not in CONVERTS or kind != "str"):
            problems.append(f"{where}：convert 只能是 {'、'.join(CONVERTS)}，且只用于 str 字段")
        for key in ("meaning", "unit"):
            if not _text(f.get(key)):
                problems.append(f"{where}：要写 {key}")
        out.append({k: f[k] for k in ("name", "from", "type", "convert", "meaning", "unit") if k in f})
    names = [f.get("name") for f in out]
    if len(set(names)) != len(names):
        problems.append(f"{ident}：字段名重复")
    return out


def _file(ident, raw, problems):
    if not isinstance(raw, dict):
        problems.append(f"{ident}：要写 file（原文件）")
        return {}
    extra = set(raw) - FILE_KEYS
    if extra:
        problems.append(f"{ident}：file 里不认识的项 {sorted(extra)}")
    paths = raw.get("paths")
    if not isinstance(paths, list) or not paths or not all(_text(p) for p in paths):
        problems.append(f"{ident}：file.paths 要写成非空列表")
        paths = []
    for p in [*paths, *raw.get("docs", [])]:
        if not isinstance(p, str) or p.startswith(("/", "\\")) or ":" in p or ".." in Path(p).parts:
            problems.append(f"{ident}：原文件路径 {p!r} 要写成导入目录里的相对路径")
    names = [Path(p).name for p in [*paths, *raw.get("docs", [])] if isinstance(p, str)]
    if len(set(names)) != len(names):
        problems.append(f"{ident}：原文件的文件名重复（留档按文件名存）")
    if raw.get("format") not in FORMATS:
        problems.append(f"{ident}：file.format 只能是 {'、'.join(FORMATS)}")
    if raw.get("format") == "xlsx" and not (_text(raw.get("sheet")) or raw.get("sheets") == "*"):
        problems.append(f"{ident}：xlsx 要写 sheet（页名）或 sheets = \"*\"（全部页）")
    return dict(raw, paths=list(paths), docs=list(raw.get("docs", [])))


def _dataset(ident, raw, sources, tushare, perms, ok_apis, problems):
    item = {"id": ident}
    try:
        source, name = split(ident)
    except ValueError as exc:
        problems.append(str(exc))
        return None
    if source == "tushare":
        problems.append(f"{ident}：tushare 的表不用登记（合同里的接口在用来源固定是 tushare）")
        return None
    if source not in sources:
        problems.append(f"{ident}：来源 {source} 没有在 [sources.{source}] 登记")
    if not isinstance(raw, dict):
        problems.append(f"{ident}：要写成一节 [datasets.\"{ident}\"]")
        return None
    extra = set(raw) - DATASET_KEYS
    if extra:
        problems.append(f"{ident}：不认识的项 {sorted(extra)}")
    role = raw.get("role")
    if role not in ROLES:
        problems.append(f"{ident}：role 只能是 {'、'.join(ROLES)}（主源只有 tushare）")
    item.update(source=source, part=name, role=role)
    for key in ("name", "group", "freq", "origin"):
        if not _text(raw.get(key)):
            problems.append(f"{ident}：要写 {key}")
    tapi = raw.get("tushare_api")
    if not _text(tapi):
        problems.append(f"{ident}：要写 tushare_api（tushare 里对应的接口名，没有就写「无」）")
    elif tapi != "无" and tapi not in perms:
        problems.append(f"{ident}：tushare_api = {tapi!r} 不在 12-15 权限表里（sources/tushare/permissions.csv）")
    if role == STANDBY:
        backs = raw.get("backs")
        if backs not in tushare:
            problems.append(f"{ident}：备用源要写 backs = 它备的 tushare 接口（合同里的表）")
        if name != backs:
            problems.append(f"{ident}：备用源的名称要和它备的 tushare 接口同名（写成 {source}.{backs}）")
        if tapi not in (None, backs):
            problems.append(f"{ident}：备用源的 tushare_api 就是 backs")
        if raw.get("visibility", "internal") not in VISIBILITY:
            problems.append(f"{ident}：visibility 只能是 {'、'.join(VISIBILITY)}")
    elif role in ACTIVE_ROLES:
        if tapi in ok_apis:
            row = perms[tapi]
            problems.append(f"{ident}：tushare 能取 {tapi}（{row['tested_utc'][:10]} 实测「{row['result']}」），"
                            "在用来源只能是 tushare，不许登记别的来源")
        if name in tushare:
            problems.append(f"{ident}：名称 {name} 是 tushare 接口，只能登记为备用源")
        if raw.get("visibility") not in VISIBILITY:
            problems.append(f"{ident}：要写 visibility，只能是 {'、'.join(VISIBILITY)}")
        if role == SUBSTITUTE:
            for key in ("why_not_tushare", "evidence", "decided_by"):
                if not _text(raw.get(key)):
                    problems.append(f"{ident}：替代源必须写 {key}")
            if _date(raw.get("review_on")) is None:
                problems.append(f"{ident}：替代源必须写 review_on（下次复核日期，YYYY-MM-DD）")
    fields = _fields(ident, raw.get("fields"), problems)
    names = [f["name"] for f in fields]
    key = raw.get("key")
    if not isinstance(key, list) or not key or not all(isinstance(k, str) for k in key):
        problems.append(f"{ident}：key 要写成主键字段的列表")
        key = []
    elif not set(key) <= set(names) or len(set(key)) != len(key):
        problems.append(f"{ident}：key 里的字段要在 fields 里且不重复")
    date = raw.get("date", "")
    period = None
    if date:
        spec = next((f for f in fields if f["name"] == date), None)
        if spec is None or spec.get("convert") not in CONVERTS:
            problems.append(f"{ident}：date 要是 fields 里写了 convert（date8、month6、quarter）的字段")
        else:
            period = spec["convert"]
    if role == STANDBY and isinstance(tushare, dict) and raw.get("backs") in tushare:
        # 备用源顶上时与 tushare 的行按接缝日拼成一张表：字段名和类型、主键、日期列都要与它备的表一致
        spec = tushare[raw["backs"]]
        for f in fields:
            want = spec["types"].get(f["name"])
            if want is None:
                problems.append(f"{ident}：字段 {f['name']} 不是 tushare {raw['backs']} 的字段")
            elif want != f["type"]:
                problems.append(f"{ident}：字段 {f['name']} 的类型要与 tushare 相同（{want}）")
        if list(key) != list(spec["key"]):
            problems.append(f"{ident}：key 要与 tushare {raw['backs']} 相同（{spec['key']}）")
        if (date or None) != partition_column(spec):
            problems.append(f"{ident}：date 要是 tushare {raw['backs']} 的分区日期列（{partition_column(spec) or '无'}）")
    fetched = raw.get("fetched", "ingest")
    if fetched != "ingest" and not (isinstance(fetched, str) and fetched.startswith("column:") and fetched[7:]):
        problems.append(f"{ident}：fetched 只能是 \"ingest\"（首次入库时间）或 \"column:<原文件列名>\"")
    item.update({k: raw[k] for k in ("name", "group", "freq", "origin", "description", "note", "tushare_note",
                                     "why_not_tushare", "evidence", "decided_by") if k in raw})
    item.update(visibility=raw.get("visibility", "internal"), tushare_api=tapi, key=list(key),
                date=date or None, period=period, fetched=fetched, fields=fields,
                file=_file(ident, raw.get("file"), problems), backs=raw.get("backs"),
                review_on=_date(raw.get("review_on")))
    return item


def _read(path, label):
    """读一份登记表。出错时只说是哪一份、什么错，不带绝对路径。"""
    try:
        with Path(path).open("rb") as h:
            return tomllib.load(h)
    except OSError as exc:
        raise RegistryError([f"{label}读不了：{type(exc).__name__} {exc.strerror or ''}".rstrip()]) from None
    except tomllib.TOMLDecodeError as exc:
        raise RegistryError([f"{label}读不了：{type(exc).__name__} {exc}"]) from None


def _sources(table, where, problems):
    """一份登记表里的 [sources.*]，逐个核对（不合规的记进 problems）。"""
    sources = table.get("sources", {})
    if not isinstance(sources, dict):
        problems.append(f"{where}sources 要写成 [sources.来源] 的若干节")
        return {}
    for key, value in sources.items():
        if not SOURCE.fullmatch(key) or not isinstance(value, dict) or not _text(value.get("name")):
            problems.append(f"{where}来源 {key!r}：编号用小写字母和数字，且要写 name")
            continue
        if set(value) - SOURCE_KEYS:
            problems.append(f"{where}来源 {key}：不认识的项 {sorted(set(value) - SOURCE_KEYS)}")
        if key != "tushare" and value.get("role") == MAIN:
            problems.append(f"{where}来源 {key}：主源只有 tushare")
    return sources


def load(path=REGISTRY, *, root=None, contract_path=CONTRACTS, permission_path=PERMISSIONS):
    """读登记表并逐条核对；不合规抛 RegistryError（列出全部问题）。

    root 是数据根：给了就把数据根里的本机登记表 registry.local.toml（有的话）合并进来；
    不给只读仓库里的 sources/registry.toml。"""
    problems = []
    raw = _read(path, "来源登记表")
    local_path = None if root is None else Path(root) / LOCAL
    local_raw = _read(local_path, f"本机登记表 {LOCAL} ") if local_path is not None and local_path.is_file() else None
    tushare = contract_specs(contract_path)
    perms = permissions(permission_path)
    ok_apis = frozenset(k for k, v in perms.items() if v["result"] in AVAILABLE)
    missing = sorted(set(tushare) - ok_apis)
    if missing:
        problems.append(f"合同里有 tushare 不能取的接口：{missing[:5]}")
    extra = set(raw) - TOP
    if extra:
        problems.append(f"登记表顶层不认识的项 {sorted(extra)}")
    if raw.get("version") != 1:
        problems.append("登记表要写 version = 1")
    sources = _sources(raw, "", problems)
    if not isinstance(sources.get("tushare"), dict) or sources["tushare"].get("role") != MAIN:
        problems.append("要有 [sources.tushare]，role = \"主源\"")
    datasets, local_ids = {}, set()

    def add(table, where, is_local):
        raw_sets = table.get("datasets", {})
        if not isinstance(raw_sets, dict):
            problems.append(f"{where}datasets 要写成 [datasets.\"来源.名称\"] 的若干节")
            return
        for ident, value in raw_sets.items():
            if ident in datasets:
                problems.append(f"{where}{ident} 已在 sources/registry.toml 登记，一个数据集只登记一次")
                continue
            before = len(problems)
            item = _dataset(ident, value, sources, tushare, perms, ok_apis, problems)
            problems[before:] = [where + p for p in problems[before:]]
            if item is None:
                continue
            if is_local and item["visibility"] == "public":
                problems.append(f"{where}{ident} 的 visibility 是 public：公开的数据集要登记在 sources/registry.toml，"
                                "本机登记表只放 internal、restricted 的")
            datasets[ident] = item
            if is_local:
                local_ids.add(ident)

    # 仓库里那份只认它自己登记的来源（全新机器上没有本机登记表，它要能单独通过核对）
    add(raw, "", False)
    if local_raw is not None:
        where = f"本机登记表 {LOCAL}："
        extra = set(local_raw) - TOP
        if extra:
            problems.append(f"{where}顶层不认识的项 {sorted(extra)}")
        if local_raw.get("version") != 1:
            problems.append(f"{where}要写 version = 1")
        for key, value in _sources(local_raw, where, problems).items():
            if key in sources:
                problems.append(f"{where}来源 {key} 已在 sources/registry.toml 登记，不再登记")
            else:
                sources[key] = value
        add(local_raw, where, True)
    # 规则 1：同一名称（同一个数据集）在用的来源只能有一个（两份登记表合起来算）
    seen = {}
    for ident, item in sorted(datasets.items()):
        if item["role"] in ACTIVE_ROLES:
            other = seen.setdefault(item["part"], ident)
            if other != ident:
                problems.append(f"{ident} 和 {other} 是同一个数据集（名称都是 {item['part']}），在用来源只能有一个")
    if problems:
        raise RegistryError(problems)
    for item in datasets.values():
        item["spec_sha256"] = spec_hash({k: v for k, v in item.items() if k != "spec_sha256"})
    return Registry(sources, datasets, frozenset(tushare), perms, local=local_ids)


def check(path=REGISTRY, *, root=None):
    """闸门：自检、测试、update、backfill、ingest、failover 开头调用。合规返回 Registry。
    root 是数据根（合并其中的本机登记表）；不给只核对仓库里那份。"""
    return load(path, root=root)
