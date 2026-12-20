"""eaqs access：访问名单（第二版计划第十二节「是谁」「能看什么」）。名单默认在 secrets/access.toml，不进仓库。

  eaqs access add <名字> [--scopes public,internal]   新建一个人并打印他的令牌（只打印这一次，名单里只存哈希）
  eaqs access add <名字> --no-token                   proxy 模式用：只登记名字和可见范围
  eaqs access remove <名字>                           删掉一个人（他的令牌随即失效，要重启 eaqs serve）
  eaqs access list                                    列出名字、可见范围、有没有令牌（不显示哈希）
  eaqs access check                                   检查 [access] 设置和名单，有不安全的组合就报 E401
"""
import argparse

from ops.protocol import human, line, ok


def main(argv=None):
    from eaqs_api import _access as access
    from eaqs_db import paths
    p = argparse.ArgumentParser(prog="eaqs access", allow_abbrev=False, description="访问名单")
    sub = p.add_subparsers(dest="cmd", required=True)
    add = sub.add_parser("add", help="新建一个人")
    add.add_argument("name")
    add.add_argument("--scopes", default="public", help="能看的可见范围，逗号分隔：public、internal、restricted")
    add.add_argument("--no-token", action="store_true", help="不发令牌（proxy 模式由统一登录传入身份）")
    rm = sub.add_parser("remove", help="删掉一个人")
    rm.add_argument("name")
    sub.add_parser("list", help="列出名单")
    sub.add_parser("check", help="检查设置和名单")
    a = p.parse_args(argv)
    conf = access.settings()
    try:
        where = access.users_path(conf)
        users = access.load_users(where)
    except Exception as exc:  # noqa: BLE001 - 名单写坏了要让人看到原因
        return human("E401", f"名单读不了：{exc}")
    if a.cmd == "list":
        for name in sorted(users):
            u = users[name]
            line(name, f"可见范围 {'、'.join(s for s in access.SCOPES if s in u['scopes'])}；"
                       f"{'有令牌' if u['token_sha256'] else '没有令牌'}")
        return ok(f"access list：{len(users)} 人（名单 {paths.relative(where)}，模式 {conf.get('mode')}）")
    if a.cmd == "check":
        try:
            root = paths.data_root()
        except ValueError as exc:
            return human("E401", str(exc))
        found = access.problems(conf, root)
        for item in found:
            line("不安全", item)
        if found:
            return human("E401", f"访问设置有 {len(found)} 处不安全，eaqs serve 不会启动：{found[0]}")
        return ok(f"access check：模式 {conf.get('mode')}，名单 {len(users)} 人，监听 {conf.get('listen')}")
    name = a.name.strip()
    if not name or any(c in name for c in "\r\n\t") or len(name) > 64:
        return human("E401", "名字不能为空、不能有换行，最多 64 个字")
    if a.cmd == "remove":
        if name not in users:
            return human("E401", f"名单里没有 {name}")
        del users[name]
        access.save_users(where, users)
        return ok(f"access remove {name}：已删掉；正在运行的 eaqs serve 要重启才生效")
    scopes = [s.strip() for s in a.scopes.split(",") if s.strip()]
    if not scopes or not set(scopes) <= access.ALL:
        return human("E401", f"--scopes 只能取 {'、'.join(access.SCOPES)}")
    if name in users:
        return human("E401", f"名单里已经有 {name}：要换令牌先 remove 再 add")
    token = None if a.no_token else access.new_token()
    users[name] = dict(token_sha256=access.token_hash(token) if token else None, scopes=frozenset(scopes))
    access.save_users(where, users)
    if token:
        line("令牌", token)
        line("注意", "令牌只显示这一次，名单里只存它的哈希。交给本人，不要写进聊天记录、代码仓库或文件")
    return ok(f"access add {name}：可见范围 {'、'.join(scopes)}；正在运行的 eaqs serve 要重启才生效")
