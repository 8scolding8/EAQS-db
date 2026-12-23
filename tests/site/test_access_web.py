"""第十二节在看板服务（eaqs serve）上的验收：没有令牌 401；看不全的人只拿到能看的数据集（站点总览按人裁，
别的数据集的详情、样例、原始文件和整库文件一律 404）；留痕；/_eaqs/info.json；不安全的启动组合拒绝启动；
公开构建里没有「内部」数据集；仓库里的默认设置只监听本机。

用 Starlette 的测试客户端，不真的起服务。数据根是临时目录里搭的小样：从数据根复制站点总览和两张表的文件，
把个股日线（daily）改标为「内部」——公开的一周库里全是「公开」，没有现成的数据集可以拿来试「读不到」。
"""
import base64
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import tempfile
import tomllib
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
HOME = HERE.parents[1]
DATA = Path(os.environ.get("EAQS_DB_DIR") or HOME / "data")

from eaqs_api import _access as access, _guide as guide  # noqa: E402
from eaqs_api._access import ALL, Gate  # noqa: E402
from eaqs_api.web import app, cut_index, info_maker, main  # noqa: E402
import pyarrow.parquet as pq  # noqa: E402

HIDDEN, SHOWN = "daily", "trade_cal"
BASE = "http://127.0.0.1:8765"


def basic(token):
    return {"Authorization": "Basic " + base64.b64encode(("随便:" + token).encode("utf-8")).decode("ascii")}


def walk(nodes):
    for node in nodes:
        yield node
        yield from walk(node.get("children", []))


class Fixture:
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = cls.root = Path(cls.tmp.name) / "db"
        index = json.loads((DATA / "_site/index.json").read_bytes())
        for table in index["tables"]:
            if table["id"] == HIDDEN:
                table["visibility"] = "internal"
        cls.index = index
        (root / "_site").mkdir(parents=True)
        (root / "_site/index.json").write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
        (root / "_site/stocks").mkdir()
        for name in ("finder.json", "words.json", "stocks/19.json"):
            shutil.copyfile(DATA / "_site" / name, root / "_site" / name)
        (root / "_site/later.json").write_text("{}", encoding="utf-8")  # 以后新加、还没说清是哪张表的站点文件
        cls.files = {}
        for ident in (HIDDEN, SHOWN):
            for kind in ("tables", "samples"):
                src = DATA / "_site" / kind / f"{ident}.json"
                (root / "_site" / kind).mkdir(exist_ok=True)
                shutil.copyfile(src, root / "_site" / kind / f"{ident}.json")
            raw = sorted((DATA / "raw/tushare" / ident).glob("*.parquet"))[0]
            rel = raw.relative_to(DATA).as_posix()
            (root / rel).parent.mkdir(parents=True)
            shutil.copyfile(raw, root / rel)
            cls.files[ident] = rel
        for rel in ("catalog/tables.parquet", "_status/status.json"):
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(DATA / rel, root / rel)
        cls.tokens = {name: access.new_token() for name in ("读者", "内部员", "全看")}
        scopes = {"读者": {"public"}, "内部员": {"internal"}, "全看": set(ALL)}
        cls.users = {name: dict(token_sha256=access.token_hash(t), scopes=frozenset(scopes[name]))
                     for name, t in cls.tokens.items()}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def client(self, gate, logs=None):
        from starlette.testclient import TestClient
        site = app(HOME / "site", self.root, gate=gate, logs=logs, info=info_maker(gate, mcp=False))
        return TestClient(site, base_url=BASE)

    def token_client(self, logs=None):
        return self.client(Gate(dict(mode="token"), self.users), logs)


class TokenMode(Fixture, unittest.TestCase):
    def test_token_required(self):
        web = self.token_client()
        for path in ("/", "/js/app.js", "/data/_site/index.json", "/_eaqs/info.json"):
            r = web.get(path)
            self.assertEqual(r.status_code, 401, path)
            self.assertEqual(r.headers["www-authenticate"], 'Basic realm="EAQS-db", charset="UTF-8"', path)
            self.assertEqual(r.headers["cache-control"], "no-store")
        r = web.post("/mcp", json={})
        self.assertEqual((r.status_code, r.headers["www-authenticate"]), (401, "Bearer"))
        for headers in ({"Authorization": "Bearer " + "x" * 43}, basic("wrong"), {"Authorization": "Token x"}):
            self.assertEqual(web.get("/", headers=headers).status_code, 401)
        self.assertEqual(web.get("/", headers=basic(self.tokens["读者"])).status_code, 200)
        self.assertEqual(web.get("/", headers={"Authorization": "Bearer " + self.tokens["读者"]}).status_code, 200)
        # 认过人才轮到 /mcp；这个应用没挂 MCP
        self.assertEqual(web.post("/mcp", json={}, headers=basic(self.tokens["读者"])).status_code, 404)

    def test_index_is_cut_per_viewer(self):
        web = self.token_client()
        everyone = [t["id"] for t in self.index["tables"]]
        for name, expect in (("读者", [x for x in everyone if x != HIDDEN]), ("内部员", [HIDDEN])):
            with self.subTest(name):
                doc = web.get("/data/_site/index.json", headers=basic(self.tokens[name])).json()
                kept = [t["id"] for t in doc["tables"]]
                self.assertEqual(kept, expect)
                summary = doc["summary"]
                self.assertEqual(summary["tables"], len(kept))
                self.assertEqual(summary["bytes"], sum(t.get("bytes") or 0 for t in doc["tables"]))
                self.assertEqual(summary["rows"], sum(t.get("rows") or 0 for t in doc["tables"]))
                self.assertEqual(set(doc["fields"]), set(kept) & set(self.index["fields"]))
                listed = {x for node in walk(doc["tree"]) for x in node.get("tables", [])}
                self.assertEqual(listed, set(kept))
                self.assertEqual(sum(node["count"] for node in doc["tree"]), len(kept))
                self.assertEqual(summary["purity"]["unregistered"], [])
        r = web.get("/data/_site/index.json", headers=basic(self.tokens["全看"]))
        self.assertEqual(r.content, (self.root / "_site/index.json").read_bytes())

    def test_cut_drops_hidden_names(self):
        doc = json.loads(json.dumps(self.index))
        doc["summary"]["last_update"] = dict(doc["summary"].get("last_update") or {},
                                             fails=[HIDDEN, {"api": SHOWN, "why": "x"}, {"what": 1}])
        doc["summary"]["failover"] = ["tushare 自 X 日起不可用"]
        doc["summary"]["purity"] = dict(doc["summary"].get("purity") or {}, unregistered=["user.secret"])
        doc["summary"]["standby"] = [dict(id="tencent.x", backs=SHOWN, visibility="internal"),
                                     dict(id="tencent.y", backs=HIDDEN, visibility="public"),
                                     dict(id="tencent.z", backs=SHOWN, visibility="public")]
        for table in doc["tables"]:
            if table["id"] == HIDDEN:
                table["failover"] = {"to": "腾讯"}
        cut = cut_index(doc, access.Viewer("读者", frozenset({"public"}), "web"))
        self.assertEqual(cut["summary"]["last_update"]["fails"], [{"api": SHOWN, "why": "x"}])
        self.assertEqual(cut["summary"]["failover"], [])
        self.assertEqual(cut["summary"]["purity"]["unregistered"], [])
        self.assertEqual([b["id"] for b in cut["summary"]["standby"]], ["tencent.z"])  # 看不到的备用源、它顶的表看不到的都不留
        self.assertNotIn(HIDDEN, [t["id"] for t in cut["tables"]])

    def test_hidden_files_are_404(self):
        web = self.token_client()
        reader, inner, boss = (basic(self.tokens[n]) for n in ("读者", "内部员", "全看"))
        hidden = [f"/data/_site/tables/{HIDDEN}.json", f"/data/_site/samples/{HIDDEN}.json", "/data/" + self.files[HIDDEN]]
        shown = [f"/data/_site/tables/{SHOWN}.json", f"/data/_site/samples/{SHOWN}.json", "/data/" + self.files[SHOWN]]
        whole = ["/data/catalog/tables.parquet", "/data/_status/status.json"]
        for path in hidden + whole:
            self.assertEqual(web.get(path, headers=reader).status_code, 404, path)
        for path in shown:
            r = web.get(path, headers=reader)
            self.assertEqual(r.status_code, 200, path)
            self.assertEqual(r.content, (self.root / path[len("/data/"):]).read_bytes())
        r = web.get("/data/" + self.files[SHOWN], headers={**reader, "Range": "bytes=0-3"})
        self.assertEqual((r.status_code, r.content), (206, b"PAR1"))
        for path in shown + whole:
            self.assertEqual(web.get(path, headers=inner).status_code, 404, path)
        self.assertEqual(web.get(hidden[2], headers=inner).status_code, 200)
        for path in hidden + shown + whole:
            self.assertEqual(web.get(path, headers=boss).status_code, 200, path)

    def test_finder_is_cut(self):
        """常用指标和每只股票的小份里有好几张表的数：看不到的表一项都不能漏出去；全看的人拿到的和文件逐字节相同。"""
        web = self.token_client()
        reader, inner, boss = (basic(self.tokens[n]) for n in ("读者", "内部员", "全看"))
        whole = json.loads((self.root / "_site/finder.json").read_bytes())["items"]
        for who, sees in ((reader, lambda t: t != HIDDEN), (inner, lambda t: t == HIDDEN)):
            items = web.get("/data/_site/finder.json", headers=who).json()["items"]
            self.assertEqual(items, [i for i in whole if sees(i["table"])])
            sheet = web.get("/data/_site/stocks/19.json", headers=who).json()
            self.assertTrue(sheet["keys"] and all(sees(k.rsplit(".", 1)[0]) for k in sheet["keys"]))
            self.assertTrue(all(sees(t) for t in sheet["dates"]))
            self.assertTrue(all(len(v) == len(sheet["keys"]) for v in sheet["stocks"].values()))
        full = json.loads((self.root / "_site/stocks/19.json").read_bytes())
        cut = web.get("/data/_site/stocks/19.json", headers=inner).json()
        n = full["keys"].index("daily.close")
        self.assertEqual(cut["stocks"]["600519.SH"][cut["keys"].index("daily.close")], full["stocks"]["600519.SH"][n])
        self.assertEqual([web.get("/data/_site/words.json", headers=w).status_code for w in (reader, inner, boss)], [200, 404, 200])
        self.assertEqual([web.get("/data/_site/later.json", headers=w).status_code for w in (reader, inner, boss)], [404, 404, 200])
        for name in ("finder.json", "stocks/19.json"):
            self.assertEqual(web.get("/data/_site/" + name, headers=boss).content, (self.root / "_site" / name).read_bytes())

    def test_journal(self):
        logs = Path(self.enterContext(tempfile.TemporaryDirectory()))
        web = self.token_client(logs)
        reader = basic(self.tokens["读者"])
        web.get("/data/_site/index.json")  # 没令牌
        web.get("/", headers=basic("wrong"))
        web.get("/data/" + self.files[SHOWN], headers=reader)
        web.head("/data/" + self.files[SHOWN], headers=reader)
        web.get("/data/" + self.files[HIDDEN], headers=reader)
        web.get("/", headers=reader)  # 网页本身不记
        reads = [json.loads(x) for x in (logs / "eaqs_web.jsonl").read_text("utf-8").splitlines()]
        size = (self.root / self.files[SHOWN]).stat().st_size
        self.assertEqual([(r["who"], r["entry"], r["kind"], r["dataset"], r["status"]) for r in reads],
                         [("读者", "web", "raw", SHOWN, 200), ("读者", "web", "raw", SHOWN, 200),
                          ("读者", "web", "raw", HIDDEN, 404)])
        self.assertEqual([r["bytes"] for r in reads[:2]], [size, 0])
        self.assertTrue(all(set(r) == {"utc", "who", "entry", "kind", "dataset", "status", "bytes"} for r in reads))
        refused = [json.loads(x) for x in (logs / "eaqs_rejections.jsonl").read_text("utf-8").splitlines()]
        self.assertEqual([(r["reason"], r["count"]) for r in refused], [("auth_missing", 1), ("auth_failed", 1)])
        self.assertTrue(all(set(r) == {"utc", "reason", "count"} for r in refused))
        for name in ("eaqs_web.jsonl", "eaqs_rejections.jsonl"):
            text = (logs / name).read_text("utf-8")
            for token in self.tokens.values():
                self.assertNotIn(token, text)

    def test_info(self):
        web = self.token_client()
        info = web.get("/_eaqs/info.json", headers=basic(self.tokens["读者"])).json()
        self.assertEqual({k: info[k] for k in ("serve", "mode", "who", "scopes", "full", "mcp")},
                         dict(serve=True, mode="token", who="读者", scopes=["public"], full=False, mcp=None))
        self.assertNotIn("local", info)
        self.assertEqual(info["remote"]["snippets"], guide.snippets(None, BASE + "/mcp"))
        self.assertIn(guide.TOKEN, info["remote"]["snippets"]["claude-code-http"])
        local = self.client(Gate()).get("/_eaqs/info.json").json()
        self.assertEqual((local["mode"], local["who"], local["full"]), ("none", "本机", True))
        self.assertEqual(local["local"]["command"], guide.stdio_command())
        self.assertEqual(local["local"]["snippets"], guide.snippets(guide.stdio_command(), BASE + "/mcp", token=None))
        self.assertNotIn("remote", local)


class ProxyMode(Fixture, unittest.TestCase):
    def test_proxy(self):
        users = dict(self.users, 李四=dict(token_sha256=None, scopes=frozenset({"public"})))
        # 测试客户端的对端地址写作 testclient；真服务里 proxy_from 只许写 IP（_access.problems 管）
        gate = Gate(dict(mode="proxy", proxy_from=["testclient"], proxy_header="X-Forwarded-User"), users)
        web = self.client(gate)
        self.assertEqual(web.get("/").status_code, 401)
        self.assertEqual(web.get("/", headers={"X-Forwarded-User": "王五".encode("utf-8")}).status_code, 403)
        who = {"X-Forwarded-User": "李四".encode("utf-8")}
        self.assertEqual(web.get("/", headers=who).status_code, 200)
        doc = web.get("/data/_site/index.json", headers=who).json()
        self.assertNotIn(HIDDEN, [t["id"] for t in doc["tables"]])
        untrusted = self.client(Gate(dict(mode="proxy", proxy_from=["10.0.0.2"], proxy_header="X-Forwarded-User"), users))
        self.assertEqual(untrusted.get("/", headers=who).status_code, 403)


class Startup(unittest.TestCase):
    """不安全的启动组合：命令行和配置里的都拒绝，最后一行写明原因。"""

    def run_main(self, argv, conf):
        out = io.StringIO()
        with mock.patch.object(access, "settings", return_value=conf), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()):
            try:
                code = main(argv)
            except SystemExit as exc:
                code = ("exit", exc.code)
        return code, out.getvalue()

    def test_refused(self):
        users = Path(self.enterContext(tempfile.TemporaryDirectory())) / "access.toml"
        none = dict(access.DEFAULTS, users_file=str(users))
        for argv in (["--host", "0.0.0.0"], ["--host", "::"], ["--host", "192.168.1.5"]):
            code, _ = self.run_main([*argv, "--data", str(DATA)], none)
            self.assertEqual(code, ("exit", 2), argv)
        code, _ = self.run_main(["--data", str(DATA)], dict(none, listen="10.1.2.3"))
        self.assertEqual(code, ("exit", 2))
        token = dict(none, mode="token")
        code, out = self.run_main(["--host", "192.168.1.5", "--data", str(DATA)], token)
        self.assertEqual(code, 4)
        self.assertTrue(out.strip().splitlines()[-1].startswith("EAQS HUMAN: E401 访问设置不安全"), out)
        self.assertIn("hosts", out)
        code, out = self.run_main(["--data", str(DATA)], dict(none, mode="proxy"))
        self.assertEqual(code, 4)
        self.assertIn("proxy_from", out)

    def test_shipped_settings_listen_on_loopback_only(self):
        with (HOME / "config/eaqs.toml").open("rb") as h:
            shipped = tomllib.load(h)["access"]
        self.assertEqual((shipped["mode"], shipped["listen"]), ("none", "127.0.0.1"))
        self.assertEqual(access.problems(dict(access.DEFAULTS, **shipped), DATA), [])


class PublicBuild(unittest.TestCase):
    def test_no_internal_datasets_in_public_build(self):
        """仓库自带的 data/ 由 eaqs publish 生成，只有「公开」的数据集（不公开的连名字都不进仓库，
        导出时的检查见 tests/ops/test_publish.py）。"""
        public = HOME / "data"
        rows = pq.read_table(public / "catalog/tables.parquet").to_pylist()
        self.assertEqual({r["visibility"] for r in rows}, {"public"})
        index = json.loads((public / "_site/index.json").read_bytes())
        self.assertEqual({t["visibility"] for t in index["tables"]}, {"public"})
        self.assertEqual({t["id"] for t in index["tables"]}, {r["api"] for r in rows})
        self.assertFalse((public / "raw/user").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
