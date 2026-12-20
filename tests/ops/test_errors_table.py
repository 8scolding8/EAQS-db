"""故障码表（ops/errors.toml）的核对：每一项写全；程序里用到的码都在表里；每个码至少有一个故障注入测试
（测试名以 test_E<码> 开头，可以连写几个码）；「怎么查」「怎么解决」里写的 eaqs 命令都真有。"""
import re
import unittest

from eaqs_db import paths
from ops import faults

FIELDS = ("title", "auto", "check", "fix", "escalate", "first")
CODE = re.compile(r"(?<![A-Za-z0-9])E\d{3}(?![0-9])")
PROGRAM = ("eaqs_db", "eaqs_api", "ops", "sources")


def program_files():
    yield paths.HOME / "eaqs.py"
    for folder in PROGRAM:
        yield from sorted((paths.HOME / folder).rglob("*.py"))
    for pattern in ("*.js", "*.html"):
        yield from sorted((paths.HOME / "site").rglob(pattern))


class ErrorsTable(unittest.TestCase):
    def test_every_entry_complete(self):
        table = faults.table()
        self.assertGreaterEqual(len(table), 30)
        for code, entry in table.items():
            with self.subTest(code=code):
                self.assertRegex(code, r"^E\d{3}$")
                self.assertEqual(sorted(entry), sorted(FIELDS))
                for key in FIELDS:
                    self.assertTrue(str(entry[key]).strip(), key)
                self.assertIn(entry["first"], faults.RANK)

    def test_codes_in_program_are_in_table(self):
        table, missing = faults.table(), {}
        for f in program_files():
            if "vendor" in f.parts:
                continue
            for n, text in enumerate(f.read_text("utf-8").splitlines(), 1):
                text = text.split("# noqa")[0]
                for code in CODE.findall(text):
                    if code not in table:
                        missing.setdefault(code, f"{f.relative_to(paths.HOME).as_posix()}:{n}")
        self.assertEqual(missing, {})

    def test_every_code_has_an_injection_test(self):
        tested = set()
        for f in (paths.HOME / "tests").rglob("test_*.py"):
            for name in re.findall(r"def (test_(?:E\d{3}_)+)", f.read_text("utf-8")):
                tested.update(re.findall(r"E\d{3}", name))
        self.assertEqual(sorted(set(faults.table()) - tested), [])

    def test_commands_named_in_table_exist(self):
        import eaqs
        known = set(eaqs.OPS) | set(eaqs.ENGINE) | {"mcp", "serve"}
        for code, entry in faults.table().items():
            for key in ("check", "fix", "auto"):
                for command in re.findall(r"eaqs ([a-z][a-z-]*)", entry[key]):
                    with self.subTest(code=code, field=key):
                        self.assertIn(command, known)

    def test_escalation_levels_match_faults_module(self):
        """faults.py 里会升级的码，表里第一次出现时不是找人（否则没有升级可言）。"""
        table = faults.table()
        for code in ("E110", "E111", "E120", "E121", "E131", "E140", "E520"):
            self.assertNotEqual(table[code]["first"], "human", code)
        for code in faults.TRANSIENT:
            self.assertIn(code, table)


if __name__ == "__main__":
    unittest.main()
