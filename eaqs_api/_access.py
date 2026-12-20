"""访问权限（第二版计划第十二节）：谁能连上、是谁、能看什么。纯标准库。留痕写在 _core 的审计日志里。

config 的 [access] 一节（本机改写在 config/local.toml）：

  mode        none：不认人，只许本机（监听地址必须是回环地址），身份记作「本机」，三种可见范围都能看。
              token：每人一个令牌，名单里只存令牌的 SHA-256。程序带 Authorization: Bearer <令牌>；
                     浏览器用自带的登录框（HTTP Basic：用户名随便填，密码填令牌）。
              proxy：前置的统一登录（企业微信、飞书、钉钉等的网关）在请求头里写身份；
                     只信 proxy_from 里的地址转来的请求，身份要在名单里。
  listen      监听地址。不是回环地址时 mode 不能是 none，并且只许私域网地址、要写 hosts。
  hosts       监听本机以外的地址时，访问用的主机名（防 DNS 重绑定），例如 ["eaqs.internal:8765"]。
  users_file  名单，默认 secrets/access.toml（不进仓库）。名单的格式：
                [users."张三"]
                token_sha256 = "…"            # token 模式才有；由 eaqs access add 写，不要手填
                scopes = ["public", "internal"]
  proxy_header  proxy 模式下网关写身份的请求头，默认 X-Forwarded-User。
  proxy_from    proxy 模式下只信这些地址转来的请求（写具体 IP，不许写网段或 0.0.0.0）。

可见范围（数据集登记的 visibility）：public 公开、internal 内部、restricted 受限。名单的 scopes 写这个人能看哪几种。
"""
import base64
from contextvars import ContextVar
from dataclasses import dataclass
import hashlib
import hmac
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import tomllib

from eaqs_db import paths

SCOPES = ("public", "internal", "restricted")
ALL = frozenset(SCOPES)
MODES = ("none", "token", "proxy")
DEFAULTS = dict(mode="none", listen="127.0.0.1", hosts=[], users_file="secrets/access.toml",
                proxy_header="X-Forwarded-User", proxy_from=[])
LOOPBACK_NAMES = {"127.0.0.1", "::1"}
_HEX64 = re.compile(r"[0-9a-f]{64}")
_HEADER = re.compile(r"[A-Za-z0-9-]{1,64}")


@dataclass(frozen=True)
class Viewer:
    """一次访问是谁、能看哪些可见范围、从哪个入口进来（python、mcp-stdio、mcp-http、web）。"""
    who: str
    scopes: frozenset
    entry: str

    @property
    def full(self):
        return self.scopes >= ALL

    def sees(self, visibility):
        # 没登记可见范围的按「内部」算（sources/base.py 的默认值），宁严勿松
        return (visibility or "internal") in self.scopes


LOCAL = Viewer("本机", ALL, "python")
viewer: ContextVar[Viewer | None] = ContextVar("eaqs_viewer", default=None)


def current():
    return viewer.get() or LOCAL


def token_hash(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_token():
    return secrets.token_urlsafe(32)


def is_loopback(address):
    try:
        return ipaddress.ip_address(address.strip("[]")).is_loopback
    except ValueError:
        return False


def settings():
    """合并后的 [access] 设置（默认值 ← eaqs.toml ← local.toml）。"""
    raw = paths.config().get("access", {})
    out = dict(DEFAULTS, **raw)
    for key in ("hosts", "proxy_from"):
        if isinstance(out[key], str):
            out[key] = [out[key]]
    return out


def users_path(conf):
    return paths.resolve(conf["users_file"])


def load_users(path):
    """名单 → {名字: {"token_sha256": … 或 None, "scopes": frozenset}}。格式不对抛 ValueError。"""
    if not path.is_file():
        return {}
    with path.open("rb") as h:
        data = tomllib.load(h)
    users = data.get("users", {})
    if not isinstance(users, dict):
        raise ValueError("名单的 users 应写成 [users.\"名字\"] 一节一节")
    out = {}
    for name, item in users.items():
        if not isinstance(item, dict):
            raise ValueError(f"名单里 {name} 的写法不对")
        scopes = item.get("scopes", ["public"])
        if not isinstance(scopes, list) or not scopes or not set(scopes) <= ALL:
            raise ValueError(f"名单里 {name} 的 scopes 只能取 {'、'.join(SCOPES)}")
        digest = item.get("token_sha256")
        if digest is not None and (not isinstance(digest, str) or not _HEX64.fullmatch(digest)):
            raise ValueError(f"名单里 {name} 的 token_sha256 不是 64 位十六进制")
        out[name] = dict(token_sha256=digest, scopes=frozenset(scopes))
    hashes = [u["token_sha256"] for u in out.values() if u["token_sha256"]]
    if len(hashes) != len(set(hashes)):
        raise ValueError("名单里有两个人的令牌相同")
    return out


def save_users(path, users):
    """写名单（原子替换）。只写名字、哈希、可见范围。"""
    lines = ["# EAQS-db 访问名单：由 eaqs access add / remove 维护。只存令牌的 SHA-256，令牌本身不存。", ""]
    for name in sorted(users):
        item = users[name]
        lines.append(f"[users.{json.dumps(name, ensure_ascii=False)}]")
        if item.get("token_sha256"):
            lines.append(f'token_sha256 = "{item["token_sha256"]}"')
        lines.append("scopes = [" + ", ".join(f'"{s}"' for s in SCOPES if s in item["scopes"]) + "]")
        lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name("." + path.name + "." + secrets.token_hex(8) + ".tmp")
    try:
        temp.write_text("\n".join(lines), encoding="utf-8")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def problems(conf, data_root, listen=None):
    """不安全或写错的组合 → 问题列表（空表示可以启动）。listen 是命令行给的监听地址（优先于配置）。"""
    out = []
    mode = conf.get("mode")
    if mode not in MODES:
        return [f"[access] mode 只能是 {'、'.join(MODES)}，现在是 {mode!r}"]
    address = listen or conf.get("listen") or "127.0.0.1"
    try:
        ip = ipaddress.ip_address(str(address).strip("[]"))
    except ValueError:
        return [f"监听地址要写成 IP（例如 127.0.0.1），现在是 {address!r}"]
    if ip.is_unspecified:
        out.append("不许监听所有网卡（0.0.0.0、::）：只许本机地址，或者一张私域网网卡的地址")
    elif not ip.is_loopback:
        if mode == "none":
            out.append("没开鉴权（mode = none）时只许监听本机地址（127.0.0.1 或 ::1）")
        if not ip.is_private:
            out.append(f"{address} 不是私域网地址：只许本机或私域网（10.x、172.16–31.x、192.168.x 等）")
        if not conf.get("hosts"):
            out.append("监听本机以外的地址时要在 [access] hosts 写访问用的主机名（防 DNS 重绑定）")
    try:
        where = users_path(conf)
    except ValueError as exc:
        return out + [f"[access] users_file：{exc}"]
    root = Path(data_root).resolve() if data_root else None
    exposed = [paths.HOME / "site", paths.HOME / "data"] + ([root] if root else [])
    if any(where.resolve().is_relative_to(p.resolve()) for p in exposed):
        out.append("名单不能放在数据根、data/ 或 site/ 里（那里的文件会被发布或被网页读到）")
    if mode in ("token", "proxy"):
        try:
            users = load_users(where)
        except (ValueError, tomllib.TOMLDecodeError) as exc:
            return out + [f"名单读不了：{exc}"]
        if mode == "token" and not any(u["token_sha256"] for u in users.values()):
            out.append("token 模式要先用 eaqs access add <名字> 建至少一个人")
        if mode == "proxy":
            if not users:
                out.append("proxy 模式的名单是空的：用 eaqs access add <名字> --no-token 建")
            header = conf.get("proxy_header") or ""
            if not _HEADER.fullmatch(header) or header.lower() in ("authorization", "cookie", "host"):
                out.append("proxy_header 要写一个专用的请求头名（字母、数字、连字符），不能是 Authorization、Cookie、Host")
            trusted = conf.get("proxy_from") or []
            if not trusted:
                out.append("proxy 模式要写 proxy_from：只信这些地址转来的请求")
            for item in trusted:
                try:
                    ok = not ipaddress.ip_address(str(item)).is_unspecified
                except ValueError:
                    ok = False
                if not ok:
                    out.append(f"proxy_from 只能写具体的 IP，{item!r} 不行")
    return out


class Gate:
    """服务启动时定下的身份规则：按请求头和对端地址认出是谁。"""

    def __init__(self, conf=None, users=None):
        self.conf = dict(DEFAULTS, **(conf or {}))
        self.mode = self.conf["mode"]
        self.users = users if users is not None else (
            load_users(users_path(self.conf)) if self.mode != "none" else {})
        self._by_hash = {u["token_sha256"]: name for name, u in self.users.items() if u["token_sha256"]}
        self.trusted = {str(x) for x in self.conf.get("proxy_from") or []}
        self.header = (self.conf.get("proxy_header") or "").lower().encode("latin-1")

    def _token_user(self, token):
        digest = token_hash(token)
        for known, name in self._by_hash.items():
            if hmac.compare_digest(known, digest):
                return name
        return None

    def identify(self, headers, client, entry):
        """headers 是 ASGI 的 [(名, 值)]（字节），client 是对端 (地址, 端口) 或 None。
        返回 (Viewer, None)，或 (None, (状态码, 原因))。"""
        if self.mode == "none":
            return Viewer("本机", ALL, entry), None
        if self.mode == "token":
            values = [v for k, v in headers if k.lower() == b"authorization"]
            if len(values) != 1:
                return None, (401, "auth_missing")
            try:
                scheme, _, credential = values[0].decode("latin-1").partition(" ")
                if scheme.lower() == "bearer":
                    token = credential.strip()
                elif scheme.lower() == "basic":
                    token = base64.b64decode(credential.strip(), validate=True).decode("utf-8").partition(":")[2]
                else:
                    return None, (401, "auth_scheme")
            except (ValueError, UnicodeDecodeError):
                return None, (401, "auth_malformed")
            name = self._token_user(token) if token else None
            if name is None:
                return None, (401, "auth_failed")
            return Viewer(name, self.users[name]["scopes"], entry), None
        # proxy
        peer = client[0] if client else None
        if peer not in self.trusted:
            return None, (403, "proxy_untrusted")
        values = [v for k, v in headers if k.lower() == self.header]
        if len(values) != 1:
            return None, (401, "proxy_missing")
        try:
            name = values[0].decode("utf-8").strip()
        except UnicodeDecodeError:
            return None, (401, "proxy_malformed")
        if name not in self.users:
            return None, (403, "proxy_unknown")
        return Viewer(name, self.users[name]["scopes"], entry), None
