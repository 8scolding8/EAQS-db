"""第十二节「访问权限」：不安全的启动组合、认人的三种模式、名单、按可见范围过滤、留痕。

只读数据根；名单写在临时目录。看得到哪些表的预期答案直接从数据目录（catalog/tables.parquet）算，
不写死：公开的一周库里 191 张全是「公开」，本机工作库里还有「内部」的用户文件。
"""
import base64
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent))  # 包根：eaqs_api、eaqs_db
import eaqs_api as api  # noqa: E402
from eaqs_api import _access as access  # noqa: E402
from eaqs_api._access import ALL, Gate, Viewer, viewer  # noqa: E402
import pyarrow.parquet as pq  # noqa: E402

DATA = Path(os.environ["EAQS_DB_DIR"])
DAYS = dict(start="20261216", end="20261217")


def visible(scopes):
    """这组可见范围能看到的数据集（没登记可见范围的按「内部」算，同 Viewer.sees）。"""
    rows = pq.read_table(DATA / "catalog/tables.parquet").to_pylist()
    return sorted(r["api"] for r in rows if (r.get("visibility") or "internal") in scopes)


class As:
    """在这段代码里以某个身份调用取数函数（同 MCP 和看板服务认出人以后的做法）。"""

    def __init__(self, scopes, who="测试员", entry="python"):
        self.who = Viewer(who, frozenset(scopes), entry)

    def __enter__(self):
        self.token = viewer.set(self.who)
        return self.who

    def __exit__(self, *exc):
        viewer.reset(self.token)


class Problems(unittest.TestCase):
    """不安全或写错的组合：eaqs serve 和 eaqs access check 都用它，有一条就不启动。"""

    def setUp(self):
        self.users = Path(self.enterContext(TemporaryDirectory())) / "access.toml"

    def conf(self, **extra):
        return {**access.DEFAULTS, "users_file": str(self.users), **extra}

    def add(self, name, token=None, scopes=("public",)):
        users = access.load_users(self.users)
        users[name] = dict(token_sha256=access.token_hash(token) if token else None, scopes=frozenset(scopes))
        access.save_users(self.users, users)

    def assertFound(self, found, words):
        self.assertTrue(any(words in item for item in found), found)

    def test_default_is_loopback_without_auth(self):
        self.assertEqual(access.DEFAULTS["mode"], "none")
        self.assertEqual(access.DEFAULTS["listen"], "127.0.0.1")
        self.assertEqual(access.problems(self.conf(), DATA), [])
        self.assertEqual(access.problems(self.conf(), DATA, listen="::1"), [])

    def test_all_interfaces_refused_in_every_mode(self):
        self.add("张三", token=access.new_token())
        for mode in access.MODES:
            for host in ("0.0.0.0", "::"):
                self.assertFound(access.problems(self.conf(mode=mode, hosts=["x:1"]), DATA, listen=host), "所有网卡")

    def test_no_auth_means_loopback_only(self):
        self.assertFound(access.problems(self.conf(), DATA, listen="192.168.1.20"), "mode = none")
        self.assertFound(access.problems(self.conf(listen="10.0.0.8"), DATA), "mode = none")

    def test_private_network_needs_users_and_hosts(self):
        conf = self.conf(mode="token", listen="192.168.1.20")
        found = access.problems(conf, DATA)
        self.assertFound(found, "hosts")
        self.assertFound(found, "access add")
        self.add("张三", token=access.new_token())
        self.assertEqual(access.problems(dict(conf, hosts=["eaqs.internal:8765"]), DATA), [])
        self.assertFound(access.problems(dict(conf, listen="8.8.8.8", hosts=["x:1"]), DATA), "不是私域网地址")

    def test_wrong_values(self):
        self.assertFound(access.problems(self.conf(mode="open"), DATA), "mode 只能是")
        self.assertFound(access.problems(self.conf(), DATA, listen="localhost"), "要写成 IP")

    def test_users_file_outside_published_places(self):
        for place in (DATA / "access.toml", access.paths.HOME / "site" / "access.toml",
                      access.paths.HOME / "data" / "access.toml"):
            self.assertFound(access.problems(self.conf(users_file=str(place)), DATA), "名单不能放在")

    def test_proxy(self):
        conf = self.conf(mode="proxy", listen="10.0.0.5", hosts=["eaqs.corp:8765"])
        found = access.problems(conf, DATA)
        self.assertFound(found, "名单是空的")
        self.assertFound(found, "proxy_from")
        self.add("李四")
        self.assertEqual(access.problems(dict(conf, proxy_from=["10.0.0.2"]), DATA), [])
        for bad in (dict(proxy_from=["0.0.0.0"]), dict(proxy_from=["10.0.0.0/8"]),
                    dict(proxy_from=["10.0.0.2"], proxy_header="Authorization"),
                    dict(proxy_from=["10.0.0.2"], proxy_header="X User")):
            self.assertTrue(access.problems(dict(conf, **bad), DATA), bad)


class Gates(unittest.TestCase):
    """认人：none 不认人；token 认 Bearer 或浏览器的 Basic（密码是令牌）；proxy 只信网关转来的身份。"""

    def setUp(self):
        self.token = access.new_token()
        self.users = {"张三": dict(token_sha256=access.token_hash(self.token), scopes=frozenset({"public"})),
                      "李四": dict(token_sha256=None, scopes=ALL)}

    def test_none(self):
        who, refused = Gate().identify([], ("127.0.0.1", 50000), "web")
        self.assertIsNone(refused)
        self.assertEqual((who.who, who.scopes, who.entry, who.full), ("本机", ALL, "web", True))

    def test_token(self):
        gate = Gate(dict(mode="token"), self.users)

        def ask(*values):
            return gate.identify([(b"authorization", v.encode("latin-1")) for v in values], ("127.0.0.1", 1), "mcp-http")

        self.assertEqual(ask()[1], (401, "auth_missing"))
        self.assertEqual(ask("Bearer " + self.token, "Bearer x")[1], (401, "auth_missing"))
        self.assertEqual(ask("Token " + self.token)[1], (401, "auth_scheme"))
        self.assertEqual(ask("Bearer wrong")[1], (401, "auth_failed"))
        self.assertEqual(ask("Bearer ")[1], (401, "auth_failed"))
        self.assertEqual(ask("Basic !!!")[1], (401, "auth_malformed"))
        who, refused = ask("Bearer " + self.token)
        self.assertIsNone(refused)
        self.assertEqual((who.who, who.scopes, who.entry, who.full), ("张三", frozenset({"public"}), "mcp-http", False))
        basic = base64.b64encode(("随便:" + self.token).encode("utf-8")).decode("ascii")
        self.assertEqual(ask("Basic " + basic)[0].who, "张三")
        basic = base64.b64encode("随便:wrong".encode("utf-8")).decode("ascii")
        self.assertEqual(ask("Basic " + basic)[1], (401, "auth_failed"))

    def test_proxy(self):
        gate = Gate(dict(mode="proxy", proxy_from=["10.0.0.2"], proxy_header="X-Forwarded-User"), self.users)

        def head(name):
            return [(b"x-forwarded-user", name.encode("utf-8"))]

        self.assertEqual(gate.identify(head("李四"), ("10.0.0.9", 1), "web")[1], (403, "proxy_untrusted"))
        self.assertEqual(gate.identify(head("李四"), None, "web")[1], (403, "proxy_untrusted"))
        self.assertEqual(gate.identify([], ("10.0.0.2", 1), "web")[1], (401, "proxy_missing"))
        self.assertEqual(gate.identify([(b"x-forwarded-user", b"\xff")], ("10.0.0.2", 1), "web")[1],
                         (401, "proxy_malformed"))
        self.assertEqual(gate.identify(head("王五"), ("10.0.0.2", 1), "web")[1], (403, "proxy_unknown"))
        who, refused = gate.identify(head("李四"), ("10.0.0.2", 1), "web")
        self.assertIsNone(refused)
        self.assertEqual((who.who, who.full, who.entry), ("李四", True, "web"))


class Users(unittest.TestCase):
    def test_round_trip_keeps_only_hashes(self):
        folder = Path(self.enterContext(TemporaryDirectory())) / "secrets"
        path = folder / "access.toml"
        token = access.new_token()
        users = {"张三": dict(token_sha256=access.token_hash(token), scopes=frozenset({"public", "internal"})),
                 'Ops "Team"': dict(token_sha256=None, scopes=ALL)}
        access.save_users(path, users)
        self.assertEqual(access.load_users(path), users)
        self.assertNotIn(token, path.read_text("utf-8"))
        self.assertEqual(list(folder.iterdir()), [path])  # 原子替换，不留临时文件
        self.assertEqual(access.load_users(folder / "missing.toml"), {})

    def test_bad_files(self):
        path = Path(self.enterContext(TemporaryDirectory())) / "access.toml"
        same = "0" * 64
        for bad in ('[users."a"]\nscopes = ["secret"]\n', '[users."a"]\nscopes = []\n',
                    '[users."a"]\ntoken_sha256 = "abc"\n',
                    f'[users."a"]\ntoken_sha256 = "{same}"\n[users."b"]\ntoken_sha256 = "{same}"\n',
                    "users = 3\n"):
            path.write_text(bad, encoding="utf-8")
            with self.assertRaises(ValueError, msg=bad):
                access.load_users(path)

    def test_unregistered_visibility_counts_as_internal(self):
        reader = Viewer("测试员", frozenset({"public"}), "python")
        self.assertTrue(reader.sees("public"))
        self.assertFalse(reader.sees(None))
        self.assertFalse(reader.sees(""))
        self.assertTrue(Viewer("测试员", frozenset({"internal"}), "python").sees(None))


class Filtering(unittest.TestCase):
    """能看什么：取数函数（MCP 用的就是它们）按调用者的可见范围过滤，看不到的数据集当作没登记。"""

    def test_list_tables_and_status_by_scope(self):
        self.assertEqual(sorted(r["api"] for r in api.list_tables()["rows"]), visible(ALL))
        for scopes in ({"public"}, {"internal"}, {"restricted"}, {"public", "internal"}):
            with self.subTest(scopes=sorted(scopes)), As(scopes):
                got = sorted(r["api"] for r in api.list_tables()["rows"])
                status = api.data_status()
                self.assertEqual(got, visible(scopes))
                self.assertEqual(status["summary"]["tables"], len(got))
                self.assertTrue({p["api"] for p in status["problems"]} <= set(got))
                self.assertTrue({f["dataset"] for f in status["failover"]} <= set(got))
                self.assertEqual(status["purity"]["unregistered"], [])

    def test_hidden_tables_cannot_be_read(self):
        self.assertIn("daily", visible({"public"}))
        self.assertNotIn("daily", visible({"internal"}))
        calls = {
            "describe_table": lambda: api.describe_table("daily"),
            "get_data": lambda: api.get_data("daily", codes=["000001.SZ"], **DAYS),
            "get_prices": lambda: api.get_prices(["000001.SZ"], **DAYS),
            "query": lambda: api.query("SELECT count(*) AS n FROM tushare.daily"),
            "export": lambda: api.export("daily", codes=["000001.SZ"], **DAYS),
        }
        exports = Path(os.environ["EAQS_DB_EXPORT_DIR"])
        before = set(exports.iterdir()) if exports.is_dir() else set()
        with As({"internal"}):
            for name, call in calls.items():
                with self.subTest(name), self.assertRaises(api.QueryError) as caught:
                    call()
                self.assertIn("未登记", str(caught.exception), name)
        self.assertEqual(set(exports.iterdir()) if exports.is_dir() else set(), before)
        with As({"public"}):  # 同一张表，能看的人照常取到
            self.assertEqual(api.describe_table("daily")["api"], "daily")
            self.assertGreater(api.get_data("daily", codes=["000001.SZ"], **DAYS)["total_rows"], 0)

    def test_audit_records_who_and_entry(self):
        log = Path(os.environ["EAQS_DB_API_LOG_DIR"]) / "eaqs_api.jsonl"
        with As({"public"}, who="测试员", entry="mcp-http"):
            api.list_tables(keyword="日线")
        api.data_status()
        rows = [json.loads(x) for x in log.read_text("utf-8").splitlines()]
        pick = [{k: r[k] for k in ("tool", "who", "entry")} for r in rows[-2:]]
        self.assertEqual(pick, [dict(tool="list_tables", who="测试员", entry="mcp-http"),
                                dict(tool="data_status", who="本机", entry="python")])
        self.assertEqual(rows[-2]["params"]["provided"], ["keyword"])
        self.assertNotIn("日线", log.read_text("utf-8"))  # 查询的具体值不记


if __name__ == "__main__":
    unittest.main(verbosity=2)
