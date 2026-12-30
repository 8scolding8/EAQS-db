"""隐私扫描（第二版计划 6.2 第 3 条）：eaqs publish 发布前扫 data/ 的暂存，eaqs scan 扫整个包。

规则都在运行时现算，代码里不写任何本机的名字：
- 盘符路径、家目录或挂载路径、常见本机目录（anaconda3、AppData、Desktop\\）；
- 本机用户目录名（取家目录的最后一段）、包根和数据根的绝对路径；
- 令牌原文（读进内存比对，只报个数，不显示）；
- 邮箱：程序、文档、日志这类文本里算命中；数据文件里（例如上市公司公开的联系邮箱）只计数；
- IPv4 地址（文本里）；
- 调用方另给的词，例如不公开数据集的编号、名称和原文件名（publish 用它保证这些名字不进 data/）。

文本按 UTF-8 读；Parquet 读出全部文本列的不同取值来扫；读不了的文件算命中（不认识的东西不放行）。

来源数据（raw/、standby/、files/ 下的 Parquet，内容是 tushare 等来源给的；还有站点数据里的样例
_site/samples/*.json，它是从这些 Parquet 摘的最新 10 行）只扫本机才有的东西：
令牌、用户目录名、本机绝对路径、不公开数据集的英文编号；邮箱只计数。通用的路径样式（例如网址里的 /home/）
和中文名称在来源数据里会误报，不扫；我们自己写的文件（目录、清单、日志、状态、看板、文档）全部规则都扫。
"""
from collections import Counter
from pathlib import Path
import re

DRIVE = re.compile(r"(?<![A-Za-z\\])[A-Za-z]:[\\/]+[A-Za-z0-9_一-鿿]")
HOMES = re.compile(r"/home/[A-Za-z]|/c/Users|/Users/[A-Za-z]")
LOCAL_DIRS = re.compile(r"anaconda3|AppData|Desktop[\\/]", re.I)
MAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
MAIL_OK = re.compile(r"^noreply@anthropic\.com$|@example\.(invalid|com|org)$")
IPV4 = re.compile(r"(?<![\d.])(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![\d.])")
IPV4_OK = {"127.0.0.1", "0.0.0.0"}  # 本机回环和「所有地址」是通用写法，不指向任何机器
SKIP_BINARY = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".woff", ".woff2"}
SOURCE_AREAS = ("raw", "standby", "files")  # 数据根里放来源数据的三处（第二版计划 3.1）
SOURCE_TEXT = ("_site/samples/",)  # 站点数据里的样例：来源数据的摘录（eaqs_db/site.py），按来源数据扫
ASCII_ID = re.compile(r"[A-Za-z0-9_.]+")


def local_rules(*roots):
    """本机才知道的规则：用户目录名、给定目录的绝对路径（两种斜杠，以及 JSON 里转义后的写法）。"""
    rules = {}
    name = Path.home().name
    if len(name) >= 4:
        rules["用户目录名"] = re.compile(rf"(?<![A-Za-z]){re.escape(name)}(?![A-Za-z])|(?i:[\\/]{re.escape(name)}(?![a-z]))")
    literals = set()
    for root in (Path.home(), *roots):
        text = str(Path(root).resolve())
        literals.update({text, text.replace("\\", "/"), text.replace("\\", "\\\\")})
    literals = sorted(x for x in literals if len(x) > 3)
    if literals:
        rules["本机绝对路径"] = re.compile("|".join(re.escape(x) for x in literals), re.I)
    return rules


class Scanner:
    """scan_text / scan_file 逐个喂，hits 是命中（只带位置和规则名，令牌和不公开的词不回显原文）。"""

    def __init__(self, *, roots=(), token=None, words=(), allow=None):
        self.local = local_rules(*roots)
        self.rules = {"盘符路径": DRIVE, "家目录或挂载路径": HOMES, "常见本机目录": LOCAL_DIRS, **self.local}
        self.token = token
        self.words = sorted({w for w in words if w and len(w) >= 4}, key=len, reverse=True)
        self.word_re = self._words(self.words)
        self.id_re = self._words([w for w in self.words if ASCII_ID.fullmatch(w)])
        self.allow = allow or {}
        self.hits = []
        self.data_mail = Counter()
        self.files = Counter()

    @staticmethod
    def _words(words):
        return re.compile("|".join(re.escape(w) for w in words), re.I) if words else None

    def _hit(self, where, rule, sample=None):
        if sample is not None and self.token:
            sample = sample.replace(self.token, "[令牌]")
        self.hits.append(dict(where=where, rule=rule, **({"text": sample} if sample is not None else {})))

    def scan_text(self, where, text, *, data=False, source=False):
        """data：数据文件里的取值（邮箱只计数，不查 IPv4）；source：来源数据（只查本机才有的东西，见模块说明）。"""
        for literal in self.allow.get(where.split(":")[0], ()):
            text = text.replace(literal, "")
        if self.token and self.token in text:
            self._hit(where, "令牌原文")  # 不回显；先换掉，后面各条规则显示的上下文里就不会带出令牌的片段
            text = text.replace(self.token, "[令牌]")
        for rule, pattern in (self.local if source else self.rules).items():
            for m in pattern.finditer(text):
                self._hit(where, rule, text[max(0, m.start() - 30): m.end() + 30].replace("\n", " "))
        words = self.id_re if source else self.word_re
        if words is not None:
            for m in words.finditer(text):
                self._hit(where, "不公开的数据集名字", m.group())  # 只在本机屏幕上显示，不写进 data/
        for m in MAIL.finditer(text):
            if MAIL_OK.search(m.group()):
                continue
            if data or source:
                self.data_mail[where.split(":")[0]] += 1
            else:
                self._hit(where, "邮箱", m.group())
        if not data and not source:
            for m in IPV4.finditer(text):
                if m.group() not in IPV4_OK:
                    self._hit(where, "IPv4 地址", m.group())

    def scan_file(self, path, where, *, source=None):
        """source 不给时按位置判断（where 是数据根里的相对路径）：raw/、standby/、files/ 下的 Parquet
        和 _site/samples/ 下的样例算来源数据（is_source）。"""
        suffix = path.suffix.lower()
        if source is None:
            source = is_source(where)
        if suffix == ".parquet":
            import pyarrow as pa
            import pyarrow.compute as pc
            import pyarrow.parquet as pq
            try:
                table = pq.read_table(path)
            except Exception as exc:  # 读不了就不放行
                self._hit(where, "读不了的数据文件", type(exc).__name__)
                return
            self.files["parquet"] += 1
            self.scan_text(where, "\n".join(table.column_names), source=source)
            for name in table.column_names:
                kind = table.schema.field(name).type
                if pa.types.is_string(kind) or pa.types.is_large_string(kind):
                    values = pc.unique(table.column(name)).to_pylist()
                    self.scan_text(f"{where}:{name}", "\n".join(v for v in values if v), data=True, source=source)
            return
        if suffix in SKIP_BINARY:
            self.files["binary"] += 1
            return
        raw = path.read_bytes()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            if self.token and self.token.encode() in raw:
                self._hit(where, "令牌原文")
            self._hit(where, "无法按 UTF-8 读的文件")
            return
        self.files["text"] += 1
        self.scan_text(where, text, source=source)

    def scan_tree(self, root, *, skip=()):
        root = Path(root)
        for path in sorted(root.rglob("*")):
            rel = path.relative_to(root)
            if not path.is_file() or set(rel.parts) & set(skip):
                continue
            self.scan_file(path, rel.as_posix())
        return self.hits

    def summary(self):
        return dict(hits=len(self.hits), by_rule=dict(Counter(h["rule"] for h in self.hits)),
                    files=dict(self.files), data_mail=sum(self.data_mail.values()))


def is_source(rel):
    """数据根里的相对路径 rel 是不是来源数据（见模块说明）。"""
    rel = rel.replace("\\", "/")
    if rel.lower().endswith(".parquet"):
        return rel.split("/")[0] in SOURCE_AREAS
    return rel.startswith(SOURCE_TEXT) and rel.lower().endswith(".json")


def token_in_memory():
    """tushare 令牌（只在内存里），拿不到返回 None。与 doctor 同一个读法。"""
    try:
        from .doctor import _token
        return _token()[0]
    except (OSError, ValueError):
        return None


# eaqs scan：测试里故意写的假路径、假地址（不指向任何机器），扫的时候去掉再判断。只认这里逐个写明的原文，
# 同一个文件里别的路径、地址照样算命中
ALLOW = {
    "tests/api/test_api.py": ("C:\\tmp\\daily",),
    "tests/api/test_security.py": ("C:/guard-denied.csv",),
    # S6 访问权限的测试：私域网地址、网段、公网地址的示例（编的）
    "tests/api/test_access.py": ("192.168.1.20", "10.0.0.0/8", "10.0.0.2", "10.0.0.5", "10.0.0.8", "10.0.0.9", "8.8.8.8"),
    "tests/ops/test_access_cli.py": ("192.168.1.9",),
    "tests/site/test_access_web.py": ("10.0.0.2", "10.1.2.3", "192.168.1.5"),
    # S6 MCP 写法的测试：各种电脑上的示例路径（编的，「某人」「u」不是谁的目录名；文件里是转义后的写法）
    "tests/site/test_guide.py": (r"C:\\Users\\某人\\anaconda3\\python.exe", r"C:\\Users\\某人\\Desktop\\EAQS-db\\eaqs.py",
                                 r"C:\\Program Files\\Python313\\python.exe", r"D:\\数据 库\\EAQS-db (2)\\eaqs.py",
                                 r"C:\\x\\y.py", "/home/u/EAQS-db/.venv/bin/python", "/home/u/EAQS-db/eaqs.py"),
    # S7 定时器的测试：Windows 写法的包位置写不进 systemd 单元文件（编的）
    "tests/ops/test_timers.py": ("C:/eaqs",),
}
# 不扫的：本文件（规则本身就写着这些字样）和它的测试（每条规则各有一个假样例，全是编的）；
# 本机才有、不进仓库的目录
SELF = {"ops/privacy.py", "tests/ops/test_publish.py"}
SKIP = {".git", ".venv", "runtime", "secrets", "db", "__pycache__"}


def package_files(home):
    """要进仓库的文件（相对路径）：有 git 就用 git 的清单（已跟踪的 + 没被忽略的新文件），否则按目录走。"""
    import subprocess
    try:
        r = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=home,
                           capture_output=True, timeout=120)
        if r.returncode == 0:
            names = sorted({x for x in r.stdout.decode("utf-8").split("\0") if x})
            return [n for n in names if (home / n).is_file()]
    except (OSError, subprocess.SubprocessError):
        pass
    out = []
    for path in sorted(home.rglob("*")):
        rel = path.relative_to(home)
        if path.is_file() and not set(rel.parts) & SKIP:
            out.append(rel.as_posix())
    return out


def main(argv):
    """eaqs scan：发布、提交前扫整个包（要进仓库的文件，含 data/）。全部为 0 才算通过。"""
    import argparse
    from eaqs_db import paths
    from .protocol import human, line, ok
    p = argparse.ArgumentParser(prog="eaqs scan", description="隐私扫描：要进仓库的文件里不许有本机路径、用户目录名、令牌、邮箱等")
    p.parse_args(argv)
    token = token_in_memory()
    scanner = Scanner(roots=(paths.HOME,), token=token, allow=ALLOW)
    names = [n for n in package_files(paths.HOME) if n not in SELF]
    for name in names:
        # 自带一周库 data/ 里的来源数据（和站点样例）按来源数据扫（见模块说明）
        # norm/data/ 里规范层、应用层的 Parquet 是从来源数据转来的，也照来源数据扫
        rel = next((name[len(d):] for d in ("data/", "norm/data/") if name.startswith(d)), None)
        source = rel is not None and (is_source(rel) or name.startswith(("norm/data/norm/", "norm/data/app/", "norm/data/by_code/")) and rel.endswith(".parquet"))
        scanner.scan_file(paths.HOME / name, name, source=source)
    s = scanner.summary()
    line("通过" if not s["hits"] else "失败",
         f"扫了 {len(names)} 个文件（文本 {s['files'].get('text', 0)}，Parquet {s['files'].get('parquet', 0)}），"
         f"命中 {s['hits']} 处 {s['by_rule'] or ''}；数据里的邮箱 {s['data_mail']} 个（只计数）"
         + ("" if token else "；没找到令牌，令牌原文这一项没扫"))
    for h in scanner.hits[:40]:
        line("命中", f"{h['where']} [{h['rule']}] {h.get('text', '')}")
    if s["hits"]:
        return human("E600", f"隐私扫描命中 {s['hits']} 处（见上），改掉之前不提交、不推送")
    return ok(f"scan 隐私扫描通过：{len(names)} 个文件，命中 0 处")
