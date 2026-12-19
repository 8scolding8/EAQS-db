"""Query one parsed SELECT against a private, file-blind DuckDB database."""
from contextlib import contextmanager
from datetime import date, time as clock_time
from decimal import Decimal
import json
import math
import re
import sys
from tempfile import TemporaryDirectory
import threading
import time
from pathlib import Path
from uuid import uuid4

import duckdb
import pyarrow.dataset as ds

from ._core import QueryError, identifier, number, public, root, service_reply
from ._query import Query, limit_arg

_FUNCTIONS = frozenset("""
    + - * / // % ^ ~~ !~~ ~~* !~~* count count_star countif count_if
    sum avg min max median stddev stddev_samp stddev_pop var_samp var_pop
    variance corr covar_samp covar_pop arg_max arg_min first last bool_or bool_and
    round floor ceil ceiling abs sign sqrt pow power exp log log10 ln greatest least
    isfinite isnan coalesce nullif if ifnull upper lower length substr substring
    left right trim ltrim rtrim starts_with ends_with contains
    date_part date_trunc date_diff datediff year month day strftime strptime try_strptime
    row_number rank dense_rank percent_rank cume_dist lag lead first_value last_value
""".split())
_CLASSES = frozenset("""
    CONSTANT COLUMN_REF STAR FUNCTION WINDOW COMPARISON CONJUNCTION OPERATOR CAST TYPE
    CASE BETWEEN SUBQUERY POSITIONAL_REFERENCE
""".split())
_TYPES = frozenset("""
    integer bigint smallint tinyint hugeint double float real varchar decimal numeric
    boolean date time timestamp int int32 int64 text string
""".split())
_DENIED = ("仅允许单条 SELECT 或 WITH … SELECT，限已登记有文件的表（tushare 的写 tushare.接口名；其他来源写 来源.名称，"
           "如 eastmoney.cn_bond_10y、user.demo_index）和受支持的表达式")
_SCHEMA = re.compile(r"[a-z][a-z0-9]*")
_TIMEOUT = "SQL 查询超时，已中断"


def startup_check(directory):
    """Behavioral check on a real, disposable file outside the data root."""
    if duckdb.__version__ != "2.0.1":
        print("DUCKDB_VERSION_UNVERIFIED", file=sys.stderr, flush=True)
    with TemporaryDirectory(dir=directory) as tmp:
        probe = Path(tmp) / "local-test.txt"
        probe.write_text("probe\n", encoding="utf8")
        with _locked_connection() as con:
            try:
                con.execute("SELECT content FROM read_text(?)", [probe.as_posix()]).fetchall()
            except duckdb.PermissionException:
                return
            except duckdb.Error:
                raise QueryError("SQL 隔离自检未能确认访问被拒绝") from None
            raise QueryError("SQL 隔离自检失败，拒绝启动")


@contextmanager
def _locked_connection():
    # DuckDB can add its own temp/WAL paths even for an in-memory database.
    # Clear both exception lists before disabling external access, then seal them.
    threads = number("EAQS_DB_SQL_THREADS", 2, 1, 16)
    memory = number("EAQS_DB_SQL_MEMORY_MB", 512, 16, 4096)
    with duckdb.connect(":memory:", config={
        "threads": str(threads), "memory_limit": f"{memory}MB",
        "temp_directory": "", "max_temp_directory_size": "0B",
        "max_expression_depth": "128", "python_enable_replacements": "false",
        "autoinstall_known_extensions": "false", "autoload_known_extensions": "false",
        "allow_persistent_secrets": "false", "allow_community_extensions": "false",
        "allow_unsigned_extensions": "false",
    }) as con:
        con.execute("SET enable_progress_bar = false")
        con.execute("SET allowed_paths = []")
        con.execute("SET allowed_directories = []")
        con.execute("SET disabled_filesystems = 'LocalFileSystem'")
        con.execute("SET enable_external_access = false")
        con.execute("SET lock_configuration = true")
        actual = con.execute("""
            SELECT current_setting('enable_external_access'), current_setting('allowed_paths'),
                   current_setting('allowed_directories'), current_setting('lock_configuration'),
                   current_setting('allowed_configs'), current_setting('python_enable_replacements'),
                   current_setting('autoinstall_known_extensions'), current_setting('autoload_known_extensions'),
                   current_setting('allow_persistent_secrets'), current_setting('temp_directory')
        """).fetchall()[0]
        if actual != (False, [], [], True, [], False, False, False, False, ""):
            raise QueryError("SQL 隔离校验失败，拒绝查询")
        yield con


def _validate(tree):
    """Walk DuckDB's parsed tree, including nested SELECTs, CTEs and subexpressions."""
    tables = set()

    def visit(obj, scope, ref=False):
        if isinstance(obj, list):
            for child in obj:
                visit(child, scope)
            return
        if not isinstance(obj, dict):
            return
        kind = obj.get("type")
        cls = obj.get("class")
        if ref and kind not in {"BASE_TABLE", "JOIN", "SUBQUERY", "EMPTY"}:
            raise QueryError(_DENIED)
        if kind in {"TABLE_FUNCTION", "SHOW_REF", "PIVOT", "EXPRESSION_LIST", "RECURSIVE_CTE_NODE"}:
            raise QueryError(_DENIED)
        if cls is not None and cls not in _CLASSES:
            raise QueryError(_DENIED)
        if "cte_map" in obj:
            if kind not in {"SELECT_NODE", "SET_OPERATION_NODE"}:
                raise QueryError(_DENIED)
            scope = set(scope)
            for entry in obj["cte_map"].get("map", []):
                name = identifier(entry["key"]).lower()
                node = entry["value"].get("query_node", {})
                if node.get("type") not in {"SELECT_NODE", "SET_OPERATION_NODE"}:
                    raise QueryError(_DENIED)
                visit(node, scope)
                scope.add(name)
        if kind == "BASE_TABLE":
            name = identifier(obj["table_name"]).lower()
            path = [p.lower() for p in obj["qualified_name"]["path"]]
            # 每个来源一个 schema：tushare.daily → daily；eastmoney.cn_bond_10y → eastmoney.cn_bond_10y
            if len(path) == 2 and path[1] == name and path[0] == "tushare":
                tables.add(name)
            elif len(path) == 2 and path[1] == name and _SCHEMA.fullmatch(path[0]):
                tables.add(path[0] + "." + name)
            elif path != [name] or name not in scope:
                raise QueryError(_DENIED)
        if cls in {"FUNCTION", "WINDOW", "TYPE"} or "function_name" in obj:
            raw_name = obj.get("function_name", obj.get("type_name"))
            if not isinstance(raw_name, str):
                raise QueryError(_DENIED)
            name = raw_name.lower()
            allowed = _TYPES if cls == "TYPE" else _FUNCTIONS
            path = obj.get("qualified_name", {}).get("path", [])
            if name not in allowed or [p.lower() for p in path] != [name]:
                raise QueryError(_DENIED)
        if cls == "COLUMN_REF" and len(obj.get("column_names", [])) == 1:
            if obj["column_names"][0].lower() in {
                "current_user", "user", "session_user", "current_catalog", "current_schema",
                "current_date", "current_time", "current_timestamp", "localtime", "localtimestamp",
            }:
                raise QueryError(_DENIED)
        for key, child in obj.items():
            if key != "cte_map":
                visit(child, scope, key == "from_table" or (kind == "JOIN" and key in ("left", "right")))

    if tree.get("type") not in {"SELECT_NODE", "SET_OPERATION_NODE"}:
        raise QueryError(_DENIED)
    visit(tree, set())
    return sorted(tables)


def _parse(con, sql):
    if not isinstance(sql, str) or not sql or len(sql) > 32768 or "\x00" in sql:
        raise QueryError("sql 必须是 1 到 32768 字符的单条查询")
    statements = con.extract_statements(sql)
    if len(statements) != 1 or statements[0].type != duckdb.StatementType.SELECT:
        raise QueryError(_DENIED)
    # SHOW, DESCRIBE and FROM-first also parse as SELECT. Check the first token
    # in addition to the AST. Token locations are UTF-8 byte offsets.
    first = next(((pos, tok) for pos, tok in duckdb.tokenize(sql) if tok.name != "comment"), None)
    if (not first or first[1].name != "keyword"
            or not re.match(rb"(select|with)\b", sql.encode()[first[0]:], re.I)):
        raise QueryError(_DENIED)
    parsed = json.loads(con.execute("""
        SELECT json_serialize_sql(?, skip_default:=true, skip_null:=true, skip_empty:=true)
    """, [sql]).fetchall()[0][0])
    if parsed["error"] or len(parsed["statements"]) != 1:
        raise QueryError(_DENIED)
    return statements[0], _validate(parsed["statements"][0]["node"])


def _load(con, tables, check):
    base = root()
    schemas = set()
    updated = {}
    notices = {}
    for table in tables:
        check()
        schema, name = table.split(".") if "." in table else ("tushare", table)
        if not _SCHEMA.fullmatch(schema):
            raise QueryError(_DENIED)
        data = Query(base, table)
        if not data.paths:
            raise QueryError("只允许清单中有独立数据文件的表")
        updated[table] = data.spec["updated_utc"]
        if data.notice:
            notices[table] = data.notice
        if schema not in schemas:
            con.execute(f'CREATE SCHEMA "{schema}"')
            schemas.add(schema)
        # A re-scannable Scanner over the exact manifest list limits Arrow
        # prefetch and hides technical fields. DuckDB's filesystem stays off.
        # 换源期间按接缝日和来源标记取两段（同 get_data），并带出 _src。
        source = data.dataset(data.paths)
        scanner = source.scanner(columns=data.fields, filter=data.source_filter(), batch_size=32768,
                                 batch_readahead=1, fragment_readahead=1, use_threads=False)
        columns = ", ".join(f'"{f}"' if f == "_src" else f'"{identifier(f)}"' for f in data.fields)
        private = "_arrow_" + uuid4().hex
        con.register(private, scanner)
        con.execute(f'CREATE VIEW "{schema}"."{identifier(name)}" AS SELECT {columns} FROM "{private}"')
    return updated, notices


def _value(value):
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, (date, clock_time)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if value is None or isinstance(value, (str, bool, float, int)):
        return value
    raise QueryError("SQL 结果含复杂类型，请投影为普通列")


def _read_prefix(cursor, columns, limit, check):
    """For MCP, stop decoding wide rows even before the final wire-size check."""
    reply = service_reply.get()
    rows: list[dict[str, object]] = []
    used = 0
    while True:
        check()
        batch = cursor.fetchmany(min(128, limit + 1 - len(rows)))
        if not batch:
            return rows, None
        for values in batch:
            if len(rows) == limit:
                return [], "行数"
            row = dict(zip(columns, map(_value, values)))
            if reply is not None:
                used += len(json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode())
                if used > reply.cap:
                    return [], "字节"
            rows.append(row)


def _execute(con, sql, limit, check):
    statement, tables = _parse(con, sql)
    updated, notices = _load(con, tables, check)
    check()
    # Execute only the parsed statement. Relation methods can embed the original
    # SQL inside a second statement, changing how a trailing comment is parsed.
    cursor = con.execute(statement)
    columns = [field[0] for field in cursor.description]
    if len(set(columns)) != len(columns):
        raise QueryError("结果列名重复，请为同名列指定唯一别名")
    rows, exceeded = _read_prefix(cursor, columns, limit, check)
    check()
    count = len(rows)
    if exceeded:
        # Cancel the unfinished scan. Count from the same parsed SELECT (including
        # its own LIMIT/OFFSET), without concatenating SQL or fetching the tail.
        cursor.abort()
        check()
        con.register("_count_input", con.sql(statement))
        count = con.execute("SELECT count(*) FROM _count_input").fetchall()[0][0]
        if exceeded == "行数" and count <= limit:
            raise QueryError("读取期间行数发生变化，请重新查询")
    result = dict(tables=tables, updated_utc=updated, columns=columns, rows=rows,
                  total_rows=count, truncated=bool(exceeded), limit=limit)
    if notices:
        result["notice"] = "；".join(f"{k}：{v}" for k, v in sorted(notices.items()))
    if exceeded:
        result["message"] = f"结果超出{exceeded}上限，未返回任何行。请缩小范围或减少字段。"
    check()
    return result


@public
def query(sql, limit=None):
    """Execute one read-only analytical query, with no filesystem access in DuckDB."""
    limit = limit_arg(limit)
    timeout = number("EAQS_DB_SQL_TIMEOUT_SECONDS", 60, 0.001, 3600, float)
    deadline = time.monotonic() + timeout
    stop = threading.Event()

    def check():
        if time.monotonic() >= deadline:
            raise QueryError(_TIMEOUT)

    with _locked_connection() as con:
        def watchdog():
            # Repeat to cover a deadline that falls between DuckDB operations.
            if not stop.wait(max(0, deadline - time.monotonic())):
                while True:
                    con.interrupt()
                    if stop.wait(0.01):
                        return

        timer = threading.Thread(target=watchdog, name="eaqs-sql-timeout", daemon=True)
        timer.start()
        try:
            check()
            return _execute(con, sql, limit, check)
        except QueryError:
            raise
        except Exception as exc:
            check()
            if isinstance(exc, duckdb.OutOfMemoryException):
                raise QueryError("SQL 查询超出内存上限") from None
            raise QueryError("SQL 解析或执行失败，请检查语法、表名、字段和资源限制") from None
        finally:
            stop.set()
            timer.join()
