import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import gate


class AdmissionGateTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.repo = Path(directory.name)
        self.skill = self.repo / "skills/engineering/sample"
        self.skill.mkdir(parents=True)
        (self.repo / "README.md").write_text("[sample](skills/engineering/sample/SKILL.md)", encoding="utf-8")
        self.write_skill()

    def write_skill(self, body="", description="Create the sample artifact when requested."):
        (self.skill / "SKILL.md").write_text(
            f"---\nname: sample\ndescription: {description}\n---\n\n## Boundary\n\nDo not use for deployment.\n\n"
            f"## Verification\n\nCheck that the sample artifact exists.\n\n{body}",
            encoding="utf-8",
        )

    def run_gate(self, *args, json_output=True):
        output = io.StringIO()
        options = ["gate.py", "--repo", str(self.repo), "--strict", *args]
        if json_output:
            options.append("--json")
        with patch.object(sys, "argv", options), contextlib.redirect_stdout(output):
            result = gate.main()
        return result, json.loads(output.getvalue()) if json_output else output.getvalue()

    def test_python_function_names_and_syntax(self):
        scripts = self.repo / "scripts"
        scripts.mkdir()
        for folder in (self.skill, scripts):
            with self.subTest(folder=folder):
                source = folder / "example.py"
                source.write_text("async def badName(): pass\n", encoding="utf-8")
                result, report = self.run_gate()
                self.assertEqual(result, 1)
                self.assertIn("snake_case", str(report))
                source.write_text("def broken(: pass\n", encoding="utf-8")
                self.assertIn("Python syntax error", str(self.run_gate()[1]))
                source.write_text("def _read_v2(): pass\nclass Example:\n    def setUp(self): pass\n", encoding="utf-8")
                self.assertEqual(self.run_gate()[0], 0)

    def test_sensitive_lines_do_not_reach_either_output(self):
        fake = "ghp_" + "Z" * 24
        self.write_skill(f"{fake} gpt-5.4")
        for json_output in (True, False):
            with self.subTest(json_output=json_output):
                result, report = self.run_gate(json_output=json_output)
                self.assertEqual(result, 1)
                self.assertIn("github_pat", str(report))
                self.assertNotIn(fake, str(report))

    def test_syntax_diagnostic_omits_sensitive_lines(self):
        fake = "ghp_" + "Z" * 24
        (self.skill / "script.mjs").write_text(fake, encoding="utf-8")
        failure = subprocess.CompletedProcess([], 1, "", f"{fake}\nSyntaxError: invalid token")
        with patch.object(gate.shutil, "which", return_value="node"), patch.object(gate.subprocess, "run", return_value=failure):
            result, report = self.run_gate()
        self.assertEqual(result, 1)
        self.assertNotIn(fake, str(report))
        self.assertIn("SyntaxError: invalid token", str(report))

    def test_invalid_yaml_and_unfilled_template(self):
        for description, body in (("Sample: another scalar value that should fail", ""), ("Valid sample description with clear conditions.", "<trigger condition>")):
            with self.subTest(description=description, body=body):
                self.write_skill(body, description)
                self.assertEqual(self.run_gate()[0], 1)

    def test_chinese_guidance_and_empty_headings(self):
        md = self.skill / "SKILL.md"
        front = md.read_text(encoding="utf-8").split("\n---\n", 1)[0] + "\n---\n"
        md.write_text(
            front + "\n## 适用边界\n\n不应用于生产部署。\n\n## 检查输出\n\n确认输出文件确实存在。\n",
            encoding="utf-8",
        )
        self.assertEqual(self.run_gate()[0], 0)
        md.write_text(front + "\n## Boundary\n\n## Verification\n", encoding="utf-8")
        self.assertEqual(self.run_gate()[0], 1)

    def test_description_limit_is_hard_failure(self):
        self.write_skill(description="A" * 601)
        with patch.object(sys, "argv", ["gate.py", "--repo", str(self.repo), "--json"]), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(gate.main(), 1)

    def test_broken_or_outside_resource(self):
        (self.skill.parent / "outside.md").touch()
        for link in ("[outside](../outside.md)", chr(96) + "references/missing.md" + chr(96)):
            with self.subTest(link=link):
                self.write_skill(link)
                self.assertEqual(self.run_gate()[0], 1)

    def test_zero_tests_fail_and_skip_is_reported(self):
        scripts = self.skill / "scripts"
        scripts.mkdir()
        (scripts / "test_empty.py").write_text("pass\n", encoding="utf-8")
        result, report = self.run_gate()
        self.assertEqual(result, 1)
        self.assertFalse(report["test_suites"][0]["passed"])
        result, report = self.run_gate("--skip-tests")
        self.assertEqual(result, 0)
        self.assertTrue(report["skipped"])

    def test_two_workers_keep_suite_order_counts_and_failures(self):
        for name, body in (("alpha", "self.assertEqual(1, 1)"),
                           ("beta", "self.fail('fixture failure')"),
                           ("gamma", "raise unittest.SkipTest('disabled')")):
            other = self.skill.parent / name
            tests = other / "tests"
            tests.mkdir(parents=True)
            template = (self.skill / "SKILL.md").read_text(encoding="utf-8")
            (other / "SKILL.md").write_text(template.replace("name: sample", f"name: {name}"), encoding="utf-8")
            with (self.repo / "README.md").open("a", encoding="utf-8") as catalog:
                catalog.write(f"\n[{name}](skills/engineering/{name}/SKILL.md)")
            (tests / "test_example.py").write_text(
                f"import unittest\nclass Example(unittest.TestCase):\n    def test_example(self): {body}\n",
                encoding="utf-8",
            )

        serial_rc, serial = self.run_gate()
        overlap = threading.Event()
        barrier = threading.Barrier(2, action=overlap.set, timeout=5)
        run = subprocess.run

        def rendezvous(command, **kwargs):
            if "discover" in command and Path(kwargs["cwd"]).name in {"alpha", "beta"}:
                barrier.wait()
            return run(command, **kwargs)

        timings = io.StringIO()
        with patch.object(gate.subprocess, "run", rendezvous), contextlib.redirect_stderr(timings):
            rc, parallel = self.run_gate("--jobs", "2", "--timings")
        self.assertTrue(overlap.is_set())
        self.assertEqual((serial_rc, rc), (1, 1))
        self.assertEqual(parallel["test_suites"], serial["test_suites"])
        self.assertEqual(parallel["tests_executed"], 2)
        self.assertEqual([s["passed"] for s in parallel["test_suites"]], [True, False, False])
        self.assertEqual(len(parallel["errors"]), 2)
        self.assertIn("fixture failure", parallel["errors"][0])
        self.assertIn("zero executed tests", parallel["errors"][1])
        self.assertEqual([line.split()[-1] for line in timings.getvalue().splitlines()],
                         [s["suite"] for s in serial["test_suites"]])
        self.assertTrue(self.run_gate("--jobs", "2", "--skip-tests")[1]["skipped"])
        self.assertEqual(self.run_gate("--jobs", "2", "--skip-tests", "--run-tests")[0], 1)

    def test_node_runs_real_tests_and_rejects_empty_or_all_skipped_files(self):
        self.assertIsNotNone(gate.shutil.which("node"), "requires Node.js")
        directory = self.skill / "tests"
        directory.mkdir()
        script = directory / "sample.test.mjs"
        cases = (
            ("test('正常', () => {}); test('skip', { skip: true }, () => {});", 0, 1),
            ("export {};", 1, 0),
            ("test('skip', { skip: true }, () => {}); test('todo', { todo: true }, () => {});", 1, 0),
            ("test('failure', () => { throw new Error('failure'); });", 1, 1),
        )
        for body, exit_code, count in cases:
            with self.subTest(body=body):
                script.write_text("import { test } from 'node:test';\n" + body, encoding="utf-8")
                result, report = self.run_gate()
                self.assertEqual(result, exit_code)
                self.assertEqual(report["tests_executed"], count)
        result, report = self.run_gate("--skip-tests")
        self.assertEqual(result, 0)
        self.assertEqual(report["tests_executed"], 0)
        self.assertTrue(report["skipped"])

    def test_python_stdout_summary_and_all_skipped_are_not_counted(self):
        directory = self.skill / "scripts"
        directory.mkdir()
        script = directory / "test_sample.py"
        for body in (
            "print('Ran 1 test in 0.001s')\n",
            "import unittest\nclass Sample(unittest.TestCase):\n"
            "    def test_skipped(self): raise unittest.SkipTest('disabled')\n"
            "unittest.main()\n",
        ):
            with self.subTest(body=body):
                script.write_text(body, encoding="utf-8")
                result, report = self.run_gate()
                self.assertEqual(result, 1)
                self.assertEqual(report["tests_executed"], 0)

    def test_required_tools_and_declared_cli_cannot_disappear(self):
        with patch.object(gate, "KEY_PYTHON_CLIS", (("skills/engineering/sample/scripts/sample.py", False),)):
            self.assertEqual(self.run_gate()[0], 1)
        (self.skill / "script.mjs").write_text("export {};\n", encoding="utf-8")
        with patch.object(gate.shutil, "which", return_value=None):
            self.assertEqual(self.run_gate()[0], 1)
