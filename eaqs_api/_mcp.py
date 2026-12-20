"""Official MCP Python SDK 2.3 adapter with one admission queue per service."""
from functools import partial
from hmac import compare_digest
import inspect
import json
import os
import time
from typing import Any, Literal

from anyio import CapacityLimiter, WouldBlock, fail_after, to_thread
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import CallToolResult, TextContent
from pydantic import StrictBool, StrictInt, ValidationError

import eaqs_api as api
from ._access import ALL, Viewer, viewer
from ._core import (_audit, _open_log, audit_warning, external, number, root,
                    service_reply, utc, write_event)
from ._sql import startup_check

Strings = str | list[str] | None
Result = dict[str, Any]
_TOOLS: dict[str, Any] = {}


class _Reply:
    """Bound the actual SDK result, including its text and structured copies."""
    def __init__(self, cap):
        self.cap = cap
        self.packet: CallToolResult | None = None

    @staticmethod
    def _packet(data):
        text = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        return CallToolResult(content=[TextContent(type="text", text=text)], structured_content=data)

    def prepare(self, data):
        packet = self._packet(data)
        if len(packet.model_dump_json(by_alias=True, exclude_none=True).encode("utf8")) > self.cap:
            data = dict(truncated=True, rows=[], total_rows=data.get("total_rows", 1),
                        message="返回超出字节上限，请缩小范围或减少字段。")
            packet = self._packet(data)
        self.packet = packet
        return data


class MarketServer(MCPServer):
    def __init__(self):
        super().__init__("eaqs-db", version="EAQS-db-1", log_level="CRITICAL")
        mode = os.environ.get("EAQS_DB_QUERY_ONLY", "0")
        if mode not in ("0", "1"):
            raise api.QueryError("EAQS_DB_QUERY_ONLY 只允许 0 或 1")
        self.query_only = mode == "1"
        self.capacity = CapacityLimiter(number("EAQS_DB_MAX_CONCURRENCY", 2, 1, 32))
        self.max_queue = number("EAQS_DB_MAX_QUEUE", 8, 0, 1024)
        self.max_wait = number("EAQS_DB_QUEUE_TIMEOUT_SECONDS", 5, 0.001, 600, float)
        self.max_bytes = number("EAQS_DB_MAX_RESPONSE_BYTES", 16*1024*1024, 512, 128*1024*1024)
        if not self.query_only:
            number("EAQS_DB_EXPORT_MAX_ROWS", 5_000_000, 1, 100_000_000)
        self.parameters = {}
        for name, fn in _TOOLS.items():
            if self.query_only and name == "export":
                continue
            self.parameters[name] = set(inspect.signature(fn).parameters)
            self.tool(structured_output=True)(fn)

    def _reject(self, name, arguments, started, reason):
        safe_name = name if name in self.parameters else "unknown"
        params = {"sql": arguments.get("sql")} if name == "query" else {}
        try:
            with _open_log() as log:
                _audit(log, safe_name, params, None, time.perf_counter() - started, set())
        except Exception:
            audit_warning()
        raise ToolError(reason) from None

    async def call_tool(self, name, arguments, context=None):
        # 第十二节：是谁、从哪个入口来。经网址来的请求由外层（eaqs serve 或带令牌的 HTTP）认过人，
        # 结果放在请求的 scope 里；stdio 和进程内调用是本机。
        identity = viewer.set(_caller(context))
        try:
            return await self._call_tool(name, arguments, context)
        finally:
            viewer.reset(identity)

    async def _call_tool(self, name, arguments, context):
        started = time.perf_counter()
        invalid = "工具名或参数不符合约定，请检查工具说明"
        if name not in self.parameters or not arguments.keys() <= self.parameters[name]:
            self._reject(name, arguments, started, invalid)
        try:
            self.capacity.acquire_nowait()
        except WouldBlock:
            if self.capacity.statistics().tasks_waiting >= self.max_queue:
                self._reject(name, arguments, started, "服务排队已满，请稍后重试")
            try:
                with fail_after(self.max_wait):
                    await self.capacity.acquire()
            except TimeoutError:
                self._reject(name, arguments, started, "服务排队超时，请稍后重试")
        token = service_reply.set(_Reply(self.max_bytes))
        try:
            try:
                return await super().call_tool(name, arguments, context)
            except ToolError as exc:
                if not isinstance(exc.__cause__, ValidationError):
                    raise
                self._reject(name, arguments, started, invalid)
        finally:
            service_reply.reset(token)
            self.capacity.release()


def _caller(context):
    request = None
    if context is not None:
        try:
            request = getattr(context.request_context, "request", None)
        except ValueError:
            request = None
    scope = getattr(request, "scope", None)
    if isinstance(scope, dict) and isinstance(scope.get("eaqs.viewer"), Viewer):
        return scope["eaqs.viewer"]
    return Viewer("本机", ALL, "mcp-http" if scope is not None else "mcp-stdio")


def tool(fn):
    _TOOLS[fn.__name__] = fn
    return fn


async def _call(fn, **params):
    reply = service_reply.get()
    if reply is None:
        raise ToolError("工具请求缺少服务限额")
    try:
        await to_thread.run_sync(partial(fn, **params))
        return reply.packet
    except api.QueryError as exc:
        raise ToolError(str(exc)) from None


@tool
async def list_tables(group: str | None = None, keyword: str | None = None,
                      with_data: StrictBool | None = None) -> Result:
    """按分类 group、名称子串 keyword、有无数据 with_data 筛选，返回表行（含来源角色 role 和来源 source）、总数、覆盖和校验状态。上限为登记表总数，无行情行数限制。"""
    return await _call(api.list_tables, **locals())


@tool
async def describe_table(table: str) -> Result:
    """table 为目录中的数据集编号：tushare 的表写接口名，如 daily；其他来源写成 来源.名称，如 eastmoney.cn_bond_10y。返回主键、日期、字段定义、来源（角色、出处、为什么不用 tushare）和校验问题，换源期间带 notice。每次上限一张表，字段完整返回。"""
    return await _call(api.describe_table, **locals())


@tool
async def get_data(table: str, codes: Strings = None, start: str | None = None,
                   end: str | None = None, fields: Strings = None, limit: StrictInt | None = None,
                   code_field: str | None = None) -> Result:
    """按 table 表（tushare 写接口名，其他来源写 来源.名称）、codes 代码、code_field 代码列、start/end 八位日期闭区间、fields 字段取原表。按主键排序，返回列、行、总数；换源期间每行带 _src 来源标记并附 notice。limit 默认 2000，上限 20000，超限返回总数和空行集。"""
    return await _call(api.get_data, **locals())


@tool
async def get_prices(codes: Strings, start: str | None = None, end: str | None = None,
                     adjust: Literal["none", "hfq", "qfq"] = "none",
                     asset: Literal["stock", "fund"] = "stock", asof: str | None = None,
                     fields: Strings = None, limit: StrictInt | None = None) -> Result:
    """按 codes（null 为全市场）、asset 股票 stock 或基金 fund、start/end 八位日期闭区间和 fields 取日线。复权取数时现算，adjust 为 none 不复权、hfq 后复权、qfq 前复权。前复权锚定日为各代码最新有效正因子日，传 asof 时取当日或之前最近的有效日。返回行、因子、锚点、缺失计数和总数。limit 默认 2000，上限 20000，超限不返回数据行。"""
    return await _call(api.get_prices, **locals())


@tool
async def data_status() -> Result:
    """无参数。返回更新时间、校验时间（取自校验运行记录）、状态汇总、问题列表、来源纯度（tushare 数据集混入其他来源的行数）和换源提示。上限为登记表数，完整返回。"""
    return await _call(api.data_status)


@tool
async def export(table: str, codes: Strings = None, start: str | None = None,
                 end: str | None = None, fields: Strings = None,
                 fmt: Literal["parquet", "csv"] = "parquet", code_field: str | None = None) -> Result:
    """按 table（写法同 get_data）、codes、code_field、start/end 八位日期闭区间和 fields 导出原表，fmt 为 parquet 或 csv。默认上限 500 万行，超限拒绝。仅写服务端外部导出目录，返回随机文件名、行数和字节数，换源期间附 notice。"""
    return await _call(api.export, **locals())


@tool
async def query(sql: str, limit: StrictInt | None = None) -> Result:
    """sql 为单条只读 SELECT 或 WITH … SELECT。表名按来源分 schema：tushare 的表写 tushare.daily，其他来源写 来源.名称，如 eastmoney.cn_bond_10y、user.demo_index；禁止路径、表函数和写入。返回列、行、表名及总数，换源期间附 notice。limit 默认 2000，上限 20000，超限仅报总数不返回数据行。"""
    return await _call(api.query, **locals())


server = MarketServer()


def _count_rejection(reason):
    # One additive unit per rejection. No request data or peer identifiers.
    try:
        with _open_log(counters=True) as stream:
            write_event(stream, dict(utc=utc(), reason=reason, count=1))
    except Exception:
        audit_warning()


def _authenticated(app, key):
    expected = b"Bearer " + key.encode("ascii")

    async def protected(scope, receive, send):
        if scope["type"] == "http":
            values = [v for k, v in scope["headers"] if k.lower() == b"authorization"]
            if len(values) != 1 or not compare_digest(values[0], expected):
                _count_rejection("auth_failed")
                await send({"type": "http.response.start", "status": 401,
                            "headers": [(b"www-authenticate", b"Bearer"), (b"cache-control", b"no-store")]})
                await send({"type": "http.response.body", "body": b"Unauthorized"})
                return
        elif scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        async def observed(message):
            if message["type"] == "http.response.start" and message["status"] == 413:
                _count_rejection("request_too_large")
            await send(message)

        # 单独起的 HTTP 服务只有一个共用令牌（EAQS_MCP_TOKEN），留痕时记作「服务令牌」
        await app(dict(scope, **{"eaqs.viewer": Viewer("服务令牌", ALL, "mcp-http")}), receive, observed)

    return protected


def prepare():
    """起服务前的检查（stdio、单独的 HTTP、eaqs serve 里的 /mcp 都一样）：数据根、导出和日志目录、SQL 隔离自检。"""
    root()
    if not server.query_only:
        external("EAQS_DB_EXPORT_DIR", create=False)
    logs = external("EAQS_DB_API_LOG_DIR")
    with _open_log():
        pass
    startup_check(logs)


def http_app(hosts, origins):
    """给 eaqs serve 挂在 /mcp 的应用（无状态、直接回 JSON、请求体最多 1 MiB）。
    hosts、origins 是允许的 Host 和 Origin（防 DNS 重绑定，MCP 规范要求校验 Origin）。只能建一次。"""
    from mcp.server.transport_security import TransportSecuritySettings
    security = TransportSecuritySettings(enable_dns_rebinding_protection=True,
                                         allowed_hosts=list(hosts), allowed_origins=list(origins))
    return server.streamable_http_app(stateless_http=True, json_response=True, max_request_body_size=1024 * 1024,
                                      transport_security=security)


def run(host, port, key):
    prepare()
    if host is None:
        server.run(transport="stdio")
        return
    if (host not in {"127.0.0.1", "::1"} or not key or len(key) < 32
            or not key.isascii() or not key.isprintable() or " " in key):
        raise ValueError("HTTP 需要显式回环地址和访问令牌")
    import uvicorn
    app = server.streamable_http_app(host=host, stateless_http=True, json_response=True,
                                     max_request_body_size=1024 * 1024)
    uvicorn.run(_authenticated(app, key), host=host, port=port, workers=1,
                access_log=False, log_config=None, proxy_headers=False, ws="none")
