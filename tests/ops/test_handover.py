"""交接材料的测试（第二版计划第九节；S8）。只用 Python 标准库，不碰数据。

- Rules：零智能代理（tools/zero_agent.py）的 5 条规则，照剧本给输出；命令行版本真的执行几条 eaqs 命令。
- Documents：SKILL.md、HANDOVER.md 里的步骤读得出来，命令都真有；技能在一屏以内、禁止清单在最前面；
  文档里写到的 eaqs 命令都真有；自动验证和 ci-local 执行的就是 HANDOVER.md 里那一段。
- Handbook：由故障码表生成的故障手册和技能里的故障码参考，与表一致（eaqs docs check）。
零智能代理在全部注入故障下的表现见 test_zero_agent.py。
"""
import contextlib
import importlib.util
import io
import os
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest import mock

from eaqs_db import paths
from ops import faults, handbook

HOME = paths.HOME
SKILL = HOME / "skills" / "eaqs-db-ops" / "SKILL.md"
HANDOVER = HOME / "docs" / "HANDOVER.md"


def load_agent():
    """按文件加载 tools/zero_agent.py（tools 不是包，避免和别处同名的模块混）。"""
    name = "eaqs_zero_agent"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, HOME / "tools" / "zero_agent.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


za = load_agent()
STUCK = object()


class Script:
    """照剧本给输出：{命令: [第 1 次的输出, 第 2 次的输出, …]}，不够时重复最后一个；STUCK 表示卡住。"""

    def __init__(self, plays):
        self.plays = {k: list(v) for k, v in plays.items()}
        self.ran = []

    def __call__(self, command):
        self.ran.append(command)
        outs = self.plays[command]
        out = outs.pop(0) if len(outs) > 1 else outs[0]
        return ("跑了一半的输出\n", True) if out is STUCK else (out, False)


def steps(*pairs):
    return [za.Step(command, expect, command) for command, expect in pairs]


class Rules(unittest.TestCase):
    def follow(self, plays, *pairs, launcher="./eaqs"):
        run = Script(plays)
        return za.follow(steps(*pairs), run, launcher=launcher), run.ran

    def test_ok_goes_to_next_step(self):
        r, ran = self.follow({"./eaqs a": ["一些输出\nEAQS OK a 好"], "./eaqs b": ["EAQS OK b 好（提醒 1 条：E140）\n\n"]},
                             ("./eaqs a", "EAQS OK a"), ("./eaqs b", "EAQS OK b"))
        self.assertEqual((r.outcome, r.rule, r.sent), ("done", "done", "EAQS OK b 好（提醒 1 条：E140）"))
        self.assertEqual(ran, ["./eaqs a", "./eaqs b"])
        self.assertEqual(r.mismatches, [])

    def test_next_runs_the_command_verbatim_then_redoes_the_step(self):
        r, ran = self.follow({"./eaqs health": ["EAQS NEXT: ./eaqs site build", "EAQS OK health 正常"],
                              "./eaqs site build": ["随便什么输出，不看"]},
                             ("./eaqs health", "EAQS OK health 正常"))
        self.assertEqual(r.outcome, "done")
        self.assertEqual(ran, ["./eaqs health", "./eaqs site build", "./eaqs health"])

    def test_three_rounds_then_hand_off_the_last_line(self):
        r, ran = self.follow({"./eaqs doctor": ["EAQS NEXT: ./eaqs check"], "./eaqs check": ["EAQS OK 也不管"]},
                             ("./eaqs doctor", "EAQS OK doctor"), ("./eaqs health", "EAQS OK health"))
        self.assertEqual((r.outcome, r.rule, r.sent), ("handoff", "4", "EAQS NEXT: ./eaqs check"))
        self.assertEqual(ran, ["./eaqs doctor", "./eaqs check"] * 2 + ["./eaqs doctor"])

    def test_human_stops_at_once(self):
        line = "EAQS HUMAN: E102 shibor：抱歉，您没有访问该接口的权限"
        r, ran = self.follow({"./eaqs a": ["前面的输出\n" + line]}, ("./eaqs a", "EAQS OK"), ("./eaqs b", "EAQS OK"))
        self.assertEqual((r.outcome, r.rule, r.sent), ("handoff", "1", line))
        self.assertEqual(ran, ["./eaqs a"])

    def test_human_from_the_next_command_stops_too(self):
        line = "EAQS HUMAN: E206 来源登记表不合规（见上），改好之前不更新、不入库、不换源"
        r, ran = self.follow({"./eaqs health": ["EAQS NEXT: ./eaqs update"], "./eaqs update": ["来源登记表不合规\n" + line]},
                             ("./eaqs health", "EAQS OK health"))
        self.assertEqual((r.rule, r.sent), ("1", line))
        self.assertEqual(ran, ["./eaqs health", "./eaqs update"])

    def test_not_a_protocol_line_sends_the_last_20_lines(self):
        out = "\n".join(f"Traceback 第 {i} 行" for i in range(1, 31))
        r, _ = self.follow({"./eaqs a": [out]}, ("./eaqs a", "EAQS OK"))
        self.assertEqual((r.outcome, r.rule), ("handoff", "5"))
        self.assertEqual(r.sent.splitlines(), [f"Traceback 第 {i} 行" for i in range(11, 31)])

    def test_no_output_and_stuck_are_rule_5(self):
        r, _ = self.follow({"./eaqs a": [""]}, ("./eaqs a", "EAQS OK"))
        self.assertEqual((r.rule, r.sent), ("5", ""))
        r, _ = self.follow({"./eaqs a": [STUCK]}, ("./eaqs a", "EAQS OK"))
        self.assertEqual(r.rule, "5")
        self.assertTrue(r.sent.endswith(za.STUCK), r.sent)
        r, ran = self.follow({"./eaqs a": ["EAQS NEXT: ./eaqs b"], "./eaqs b": [STUCK]}, ("./eaqs a", "EAQS OK"))
        self.assertEqual((r.rule, ran), ("5", ["./eaqs a", "./eaqs b"]))

    def test_refuses_next_commands_that_are_not_eaqs(self):
        for bad in ("rm -rf data", "./eaqsx update", "python eaqs.py update", "eaqs.cmd update"):
            with self.subTest(bad=bad):
                r, ran = self.follow({"./eaqs a": [f"EAQS NEXT: {bad}"]}, ("./eaqs a", "EAQS OK"))
                self.assertEqual((r.outcome, r.rule, r.sent), ("handoff", "refused", f"EAQS NEXT: {bad}"))
                self.assertEqual(ran, ["./eaqs a"])

    def test_report_step_sends_everything(self):
        out = "[E102 找人] shibor：没有权限\n[E141 记下] 2 张表来源为空\nEAQS HUMAN: E102 shibor：没有权限"
        r, _ = self.follow({"./eaqs diagnose": [out]}, ("./eaqs diagnose", None))
        self.assertEqual((r.outcome, r.rule, r.sent), ("handoff", "report", out))

    def test_expectation_mismatch_is_recorded_not_handed_off(self):
        r, _ = self.follow({"./eaqs a": ["EAQS OK a 跟文档写的不一样"]}, ("./eaqs a", "EAQS OK a 好"))
        self.assertEqual(r.outcome, "done")
        self.assertEqual(r.mismatches, [("./eaqs a", "EAQS OK a 好", "EAQS OK a 跟文档写的不一样")])

    def test_windows_launcher(self):
        self.assertEqual(za.local("./eaqs doctor --online", "eaqs.cmd"), "eaqs.cmd doctor --online")
        self.assertEqual(za.local("./eaqs", "eaqs.cmd"), "eaqs.cmd")
        r, ran = self.follow({"eaqs.cmd health": ["EAQS NEXT: eaqs.cmd site build", "EAQS OK health 正常"],
                              "eaqs.cmd site build": [""]},
                             ("./eaqs health", "EAQS OK health"), launcher="eaqs.cmd")
        self.assertEqual((r.outcome, ran), ("done", ["eaqs.cmd health", "eaqs.cmd site build", "eaqs.cmd health"]))

    def test_launcher_and_numbers_match_the_program_and_the_skill(self):
        from ops.protocol import launcher
        self.assertEqual(za.LAUNCHER, launcher())
        self.assertEqual((za.ROUNDS, za.TAIL), (3, 20))
        from ops import job
        self.assertEqual(job.ROUNDS, za.ROUNDS)  # 作业的跑前检查也是最多 3 轮


@unittest.skipUnless(os.name == "nt" or os.access(HOME / "eaqs", os.X_OK),
                     "这里的 ./eaqs 没有执行权限（例如 Windows 的共享目录挂到 Linux 上）；克隆下来的仓库里有")
class CommandLine(unittest.TestCase):
    """命令行版本：真的在包根执行 eaqs 命令（docs check 只读几个文件，几秒钟）。"""

    def run_block(self, text, block):
        with tempfile.TemporaryDirectory() as tmp:
            doc = Path(tmp) / "steps.md"
            doc.write_text(text, encoding="utf-8")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = za.main([str(doc), "--block", block, "--timeout", "600"])
        return code, buf.getvalue()

    def test_done_mismatch_and_report(self):
        text = ("<!-- eaqs-steps: ok -->\n1. `./eaqs docs check` → `EAQS OK docs check`\n<!-- /eaqs-steps -->\n"
                "<!-- eaqs-steps: wrong -->\n1. `./eaqs docs check` → `EAQS OK docs 别的`\n<!-- /eaqs-steps -->\n"
                "<!-- eaqs-steps: report -->\n1. `./eaqs docs check` → 把全部输出发给负责人。\n<!-- /eaqs-steps -->\n")
        code, out = self.run_block(text, "ok")
        self.assertEqual(code, 0, out)
        self.assertTrue(out.strip().splitlines()[-1].startswith("ZERO-AGENT DONE: 1 步都是 EAQS OK"), out)
        self.assertIn(f"$ {za.LAUNCHER} docs check", out)
        code, out = self.run_block(text, "wrong")
        self.assertEqual(code, 2, out)
        self.assertTrue(out.strip().splitlines()[-1].startswith("ZERO-AGENT MISMATCH"), out)
        code, out = self.run_block(text, "report")
        self.assertEqual(code, 1, out)
        self.assertIn("==== 交给负责人的内容\n", out)
        self.assertTrue(out.strip().splitlines()[-1].startswith("ZERO-AGENT HANDOFF: 按报告型的步骤"), out)

    def test_missing_block(self):
        code, out = self.run_block("没有步骤\n", "fresh")
        self.assertEqual(code, 1)
        self.assertIn("没有 <!-- eaqs-steps: fresh --> 这一段", out)


def eaqs_commands():
    import eaqs
    return set(eaqs.OPS) | set(eaqs.ENGINE) | {"mcp", "serve"}


class Documents(unittest.TestCase):
    def test_skill_front_matter(self):
        text = SKILL.read_text("utf-8")
        m = re.match(r"---\nname: (.+)\ndescription: (.+)\n---\n", text)
        self.assertTrue(m, "SKILL.md 开头要有 name、description 两项")
        name, description = m.groups()
        self.assertEqual(name, SKILL.parent.name)
        self.assertRegex(name, r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
        self.assertLessEqual(len(name), 64)
        self.assertLessEqual(len(description), 1024)

    def test_skill_fits_one_screen_and_prohibitions_come_first(self):
        lines = SKILL.read_text("utf-8").splitlines()
        self.assertLessEqual(len(lines), 60, "技能正文不超过一屏")
        heads = [x for x in lines if x.startswith("## ")]
        self.assertTrue(heads[0].startswith("## 禁止"), heads)
        start = lines.index("## 规则")
        end = next(i for i, x in enumerate(lines) if i > start and x.startswith("## "))
        rules = [x for x in lines[start:end] if re.match(r"^\d\. ", x)]
        self.assertEqual(len(rules), 5, rules)

    def test_skill_rules_are_the_agents_rules(self):
        text = SKILL.read_text("utf-8")
        for words in ("`EAQS HUMAN:`", "`EAQS NEXT: <命令>`", "`EAQS OK …`", "3 次", "最后 20 行", "`./eaqs`", "`eaqs.cmd`"):
            self.assertIn(words, text)

    def test_scenarios_parse_and_their_commands_exist(self):
        known = eaqs_commands()
        for doc, block, count in ((SKILL, "daily", 1), (SKILL, "takeover", 5), (SKILL, "incident", 1),
                                  (HANDOVER, "fresh", 5)):
            with self.subTest(block=block):
                found = za.read_steps(doc, block)
                self.assertEqual(len(found), count)
                for s in found:
                    self.assertIn(s.command.split()[1], known)
                    if block == "incident":
                        self.assertIsNone(s.expect)
                    else:
                        self.assertTrue(s.expect.startswith("EAQS OK "), s.text)
        fresh = [s.command for s in za.read_steps(HANDOVER, "fresh")]
        self.assertEqual(fresh, ["./eaqs setup", "./eaqs doctor", "./eaqs test", "./eaqs recheck", "./eaqs health"])

    def test_ci_and_ci_local_run_the_handover_block(self):
        workflow = (HOME / ".github" / "workflows" / "verify.yml").read_text("utf-8")
        self.assertIn("tools/zero_agent.py docs/HANDOVER.md --block fresh", workflow)
        from ops import cilocal
        self.assertEqual([args[-4:] for _, args in cilocal.STEPS][-1],
                         [str(HOME / "tools" / "zero_agent.py"), "docs/HANDOVER.md", "--block", "fresh"])

    def test_every_eaqs_command_in_the_docs_exists(self):
        known = eaqs_commands()
        files = [SKILL, *sorted((SKILL.parent / "references").glob("*.md")), *sorted((HOME / "docs").glob("*.md")),
                 HOME / "README.md"]
        pattern = re.compile(r"(?<![\w./-])(?:\./eaqs|eaqs\.cmd|eaqs)[ \t]+([a-z][a-z-]*)(?![A-Za-z0-9_.-])")
        unknown = []
        for f in files:
            for n, text in enumerate(f.read_text("utf-8").splitlines(), 1):
                unknown += [f"{f.relative_to(HOME).as_posix()}:{n} {c}" for c in pattern.findall(text) if c not in known]
        self.assertEqual(unknown, [])

    def test_handover_prompt_has_the_five_rules(self):
        text = HANDOVER.read_text("utf-8")
        prompt = text.split("```text\n", 1)[1].split("```", 1)[0]
        for words in ("EAQS OK", "EAQS NEXT:", "EAQS HUMAN:", "最多做 3 次", "最后 20 行", "skills/eaqs-db-ops/SKILL.md",
                      "./eaqs doctor --online", "./eaqs health", "执行 eaqs 以外的命令"):
            self.assertIn(words, prompt)


class Handbook(unittest.TestCase):
    def test_generated_docs_match_the_errors_table(self):
        self.assertEqual(handbook.stale(), [], "改了 ops/errors.toml 以后要运行 eaqs docs build")
        runbook = (HOME / handbook.RUNBOOK).read_text("utf-8")
        agent = (HOME / handbook.AGENT).read_text("utf-8")
        for code in faults.table():
            self.assertIn(f"### {code}\n", runbook)
            self.assertIn(f"| {code} |", agent)
        self.assertIn(handbook.STAMP, runbook)

    def test_check_and_build(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(handbook.main(["check"]), 0)
        self.assertTrue(buf.getvalue().strip().endswith("份文档与故障码表一致"), buf.getvalue())
        fake = {handbook.RUNBOOK: "别的内容\n", handbook.AGENT: "别的内容\n"}
        with mock.patch.object(handbook, "render", return_value=fake), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(handbook.main(["check"]), 3)
        last = out.getvalue().strip().splitlines()[-1]
        self.assertEqual(last, f"EAQS NEXT: {za.LAUNCHER} docs build")
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(paths, "HOME", Path(tmp)), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(handbook.main(["build"]), 0)
            for rel, text in handbook.render().items():
                self.assertEqual((Path(tmp) / rel).read_bytes(), text.encode("utf-8"))  # 换行一律 LF


if __name__ == "__main__":
    unittest.main()
