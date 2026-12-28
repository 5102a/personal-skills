import contextlib
from datetime import date, timedelta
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
import skill_contracts


class AdmissionGateTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.repo = Path(directory.name)
        self.skill = self.repo / "skills/engineering/sample"
        self.skill.mkdir(parents=True)
        self.write_indexes("sample")
        self.write_skill()

        # A miniature catalog has no distribution profiles. Keep contract parsing real.
        contract = (Path(__file__).resolve().parents[1] / ".harness/skills.json").read_bytes()
        (self.repo / ".harness").mkdir()
        (self.repo / ".harness/skills.json").write_bytes(contract)
        (self.repo / ".harness/shell-test-allowlist.json").write_text(
            json.dumps({"schema": 1, "entries": []}, indent=2) + "\n",
            encoding="utf-8",
        )
        (self.repo / "AGENTS.md").write_text("[guide](.harness/skills.json)", encoding="utf-8")
        (self.repo / "scripts").mkdir()
        (self.repo / "scripts/gate.py").write_text("# check", encoding="utf-8")
        self.versions = json.loads(contract)["skills"]
        source = patch.object(skill_contracts, "versions", return_value=self.versions)
        source.start()
        self.addCleanup(source.stop)

    def test_gate_requires_local_contract_and_matching_versions(self):
        self.assertEqual(self.run_gate()[0], 0)
        original = self.versions["skill-evaluator"]
        self.versions["skill-evaluator"] = "0" * 64
        self.assertEqual(self.run_gate()[0], 1)
        self.versions["skill-evaluator"] = original
        (self.repo / ".harness/skills.json").unlink()
        self.assertEqual(self.run_gate()[0], 1)

    def write_indexes(self, *names):
        for filename, switch in (("README.md", "**English** · [简体中文](README.zh-CN.md)"),
                                 ("README.zh-CN.md", "[English](README.md) · **简体中文**")):
            title, columns = (("Skill catalog", "Purpose | Resources") if filename == "README.md"
                              else ("技能清单", "用途 | 配套资源"))
            catalog = (f"# Sample\n\n{switch}\n\n## {title}\n\n### 1. `engineering/` — Example\n"
                       f"| Skill | {columns} |\n| --- | --- | --- |\n")
            for name in names:
                catalog += f"| [`{name}`](skills/engineering/{name}/SKILL.md) | Example | Files |\n"
            (self.repo / filename).write_text(catalog, encoding="utf-8")

    def test_both_catalogs_require_exact_visible_entries(self):
        for filename in ("README.md", "README.zh-CN.md"):
            path = self.repo / filename
            page = path.read_text(encoding="utf-8")
            entry = page.splitlines()[-1]
            for bad in ("", entry + "\n" + entry, entry.replace("sample/", "Sample/"),
                        entry.replace("`sample`", "`other`"), entry.replace("/SKILL.md", "/other.md"),
                        entry + "\n" + entry.replace("sample", "extra"),
                        entry + "\n" + entry.replace("`", ""),
                        entry + "\n" + entry.replace("/SKILL.md", "/wrong.md"),
                        "<pre>\n" + entry + "\n</pre>",
                        "<!--\n" + entry + "\n-->", "```md\n" + entry + "\n```",
                        "~~~~\n" + entry + "\n~~~~"):
                with self.subTest(file=filename, entry=bad):
                    path.write_text(page.replace(entry, bad), encoding="utf-8")
                    rc, report = self.run_gate()
                    self.assertEqual(rc, 1)
                    self.assertIn(filename, str(report["errors"]))
            path.unlink()
            self.assertEqual(self.run_gate()[0], 1)
            path.write_text(page, encoding="utf-8")
        self.assertEqual(self.run_gate()[0], 0)

    def test_catalog_boundary_and_header(self):
        for filename in ("README.md", "README.zh-CN.md"):
            path = self.repo / filename
            page = path.read_text(encoding="utf-8")
            entry = page.splitlines()[-1]
            outside = "\n## Platform\n\n| OS | Version |\n| --- | --- |\n"
            path.write_text(page + outside + "| [macOS](https://example.org/) | 1 |\n", encoding="utf-8")
            self.assertEqual(self.run_gate()[0], 0)
            for bad in (page.replace(entry, "") + outside + entry,
                        page.replace("| Skill |", "| Other |"),
                        page.replace("| --- |", "| N/A |"),
                        page.replace("engineering/`", "writing/`"),
                        page + "  " + entry, page + "**" + entry + "**", page + entry.replace("[", "**[").replace(") |", ")** |"),
                        page + entry.replace("Example |", "|")):
                with self.subTest(file=filename, malformed=bad):
                    path.write_text(bad, encoding="utf-8")
                    self.assertEqual(self.run_gate()[0], 1)
            path.write_text(page, encoding="utf-8")
            renamed = path.with_name(filename.lower())
            path.rename(renamed)
            self.assertEqual(self.run_gate()[0], 1)
            renamed.rename(path)

    def test_switch_must_be_visible_and_near_title(self):
        for filename in ("README.md", "README.zh-CN.md"):
            path = self.repo / filename
            page = path.read_text(encoding="utf-8")
            switch = page.splitlines()[2]
            path.write_text(page.replace(switch, switch + " <!-- nav -->"), encoding="utf-8")
            self.assertEqual(self.run_gate()[0], 0)
            current, other = ("English", "简体中文") if filename == "README.md" else ("简体中文", "English")
            for bad in ("Intro <!-- note -->\n" + switch, switch.replace(current, other),
                        "", switch.replace("README", "Readme"), switch.replace("](", "](https://example.org/"),
                        "<!-- " + switch + " -->", "`" + switch + "`", "~~~\n" + switch + "\n~~~",
                        "    " + switch, switch.replace("[", "!["),
                        "<!--\n" + switch + "\n-->", "Intro\n" * 20 + switch):
                with self.subTest(file=filename, switch=bad):
                    path.write_text(page.replace(switch, bad), encoding="utf-8")
                    rc, report = self.run_gate()
                    self.assertEqual(rc, 1)
                    self.assertIn(filename, str(report["errors"]))
            path.write_text(page, encoding="utf-8")
        self.assertEqual(self.run_gate()[0], 0)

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

    def write_model_contract(self):
        owner = self.skill.parent / "agent-dispatch-coordinator"
        self.write_indexes("sample", owner.name)
        doc = owner / "references/dispatch.md"
        cases = owner / "assets/examples/cases.json"
        doc.parent.mkdir(parents=True)
        cases.parent.mkdir(parents=True)
        entry = (self.skill / "SKILL.md").read_text(encoding="utf-8")
        (owner / "SKILL.md").write_text(entry.replace("name: sample", f"name: {owner.name}"), encoding="utf-8")
        ids = ["gemini-4-neon", "gemini-4-carbon", "gemini-4-hydrogen", "claude-opus-5-5"]
        doc.write_text("## 模型白名单与契约映射\n\n" + " / ".join(ids) + "\n", encoding="utf-8")
        cases.write_text(json.dumps({
            "purpose": "offline-model-contract",
            "invariants": {"execution_allowed": False, "dispatch": False},
            "preview": [{"model": model} for model in ids],
        }), encoding="utf-8")
        return owner, doc, cases

    def test_model_contract_accepts_only_registered_resources(self):
        owner, doc, cases = self.write_model_contract()
        rc, report = self.run_gate()
        self.assertEqual(rc, 0, report)
        self.assertEqual(report["warnings"], [])
        for path, source in (
            (self.skill / "references/dispatch.md", doc),
            (self.skill / "assets/examples/cases.json", cases),
            (owner / "references/route.md", doc),
            (owner / "assets/examples/other.json", cases),
        ):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(source.read_bytes())
        for skill in (owner, self.skill):
            with (skill / "SKILL.md").open("a", encoding="utf-8") as file:
                file.write(doc.read_text(encoding="utf-8"))
        rc, report = self.run_gate()
        self.assertEqual(rc, 1)
        self.assertEqual(report["errors"], [])
        self.assertEqual(len(report["warnings"]), 6)
        for path in ("sample/SKILL.md", "sample/references/dispatch.md", "sample/assets/examples/cases.json",
                     "agent-dispatch-coordinator/SKILL.md", "agent-dispatch-coordinator/references/route.md",
                     "agent-dispatch-coordinator/assets/examples/other.json"):
            self.assertTrue(any(f"/{path}:" in w and "hardcoded model version" in w for w in report["warnings"]))

    def test_model_contract_rejects_missing_and_invalid_paths(self):
        owner, doc, cases = self.write_model_contract()
        (owner / "tool.py").write_text('# gemini-4-neon\n', encoding="utf-8")
        for invalid in ("tool.py", "SKILL.md", "references/../SKILL.md", "assets/examples/*.json"):
            paths = gate.MODEL_CONTRACT_FILES | {invalid}
            with self.subTest(path=invalid), patch.object(gate, "MODEL_CONTRACT_FILES", paths):
                rc, report = self.run_gate()
                self.assertEqual(rc, 1)
                self.assertIn(f"/{invalid}]: invalid model contract path", str(report["errors"]))
                self.assertIn("tool.py:1]: hardcoded model version", str(report["warnings"]))
        (owner / "tool.py").unlink()
        cases.unlink()
        rc, report = self.run_gate()
        self.assertEqual(rc, 1)
        self.assertIn("cases.json]: missing model contract path", str(report["errors"]))

    def test_model_contract_requires_visible_heading_and_offline_json(self):
        _, doc, cases = self.write_model_contract()
        original = doc.read_text(encoding="utf-8")
        for prefix in ("", "<!-- ## 模型白名单与契约映射 -->", "```\n## 模型白名单与契约映射\n```"):
            with self.subTest(prefix=prefix):
                doc.write_text(prefix + "\ngemini-4-neon", encoding="utf-8")
                rc, report = self.run_gate()
                self.assertEqual(rc, 1)
                self.assertIn("dispatch.md]: invalid model contract", str(report["errors"]))
                self.assertIn("hardcoded model version", str(report["warnings"]))
        doc.write_text(original, encoding="utf-8")
        valid = cases.read_text(encoding="utf-8")
        for invalid in (valid[:-1], '{"x":NaN,' + valid[1:], valid.replace('"purpose"', '"other"'),
                        '{"purpose":"other",' + valid[1:], valid.replace("false", "0"),
                        valid.replace('"dispatch": false', '"dispatch": true'),
                        valid.replace('"execution_allowed": false', '"execution_allowed": true')):
            with self.subTest(data=invalid):
                cases.write_text(invalid, encoding="utf-8")
                rc, report = self.run_gate()
                self.assertEqual(rc, 1)
                self.assertIn("cases.json]: invalid model contract", str(report["errors"]))
                self.assertIn("cases.json:1]: hardcoded model version", str(report["warnings"]))

    def test_model_contract_keeps_other_ids_sections_and_secret_checks(self):
        _, doc, cases = self.write_model_contract()
        with doc.open("a", encoding="utf-8") as file:
            file.write("gemini-4-neon gpt-5.4\n```\ngemini-4-carbon\n```\n## Other\ngemini-4-neon\n")
        cases.write_text(cases.read_text(encoding="utf-8").replace("gemini-4-carbon", "gemini-4-carbon-extra"),
                         encoding="utf-8")
        rc, report = self.run_gate()
        self.assertEqual(rc, 1)
        self.assertEqual(report["errors"], [])
        self.assertEqual(len(report["warnings"]), 4)
        for location in ("dispatch.md:4", "dispatch.md:6", "dispatch.md:9", "cases.json:1"):
            self.assertIn(f"{location}]: hardcoded model version", str(report["warnings"]))
        fake = "ghp_" + "Y" * 24
        doc.write_text("## 模型白名单与契约映射\ngemini-4-neon " + fake, encoding="utf-8")
        rc, report = self.run_gate()
        self.assertEqual(rc, 1)
        self.assertIn("github_pat", str(report["errors"]))
        self.assertNotIn(fake, str(report))

    def test_sensitive_lines_do_not_reach_either_output(self):
        fake = "ghp_" + "Z" * 24
        self.write_skill(f"{fake} gpt-5.4")
        for json_output in (True, False):
            with self.subTest(json_output=json_output):
                result, report = self.run_gate(json_output=json_output)
                self.assertEqual(result, 1)
                self.assertIn("github_pat", str(report))
                self.assertNotIn(fake, str(report))

    def test_github_scripts_are_secret_scanned_and_redacted(self):
        fake = "ghp_" + "Z" * 24
        helper_dir = self.repo / ".github/scripts"
        helper_dir.mkdir(parents=True)
        (helper_dir / "helper.py").write_text(f"TOKEN = {fake!r}\n", encoding="utf-8")
        for json_output in (True, False):
            with self.subTest(json_output=json_output):
                result, report = self.run_gate(json_output=json_output)
                self.assertEqual(result, 1)
                self.assertIn("L2 [.github/scripts/helper.py:1]: matched 'github_pat'", str(report))
                self.assertNotIn(fake, str(report))

    def test_github_scripts_nested_files_are_l2_and_syntax_checked(self):
        nested = self.repo / ".github/scripts/nested"
        nested.mkdir(parents=True)
        fake = "ghp_" + "Z" * 24
        (nested / "secret.py").write_text(f"TOKEN = {fake!r}\n", encoding="utf-8")
        result, report = self.run_gate()
        self.assertEqual(result, 1)
        self.assertIn("L2 [.github/scripts/nested/secret.py:1]: matched 'github_pat'", str(report))
        self.assertNotIn(fake, str(report))
        (nested / "secret.py").unlink()

        (nested / "broken.py").write_text("def broken(: pass\n", encoding="utf-8")
        result, report = self.run_gate()
        self.assertEqual(result, 1)
        self.assertIn("L3 [.github/scripts/nested/broken.py]: Python syntax error", str(report))
        (nested / "broken.py").unlink()

        (nested / "broken.sh").write_text("if [ -f x ]; then\n", encoding="utf-8")
        result, report = self.run_gate()
        self.assertEqual(result, 1)
        self.assertIn("L3 [.github/scripts/nested/broken.sh]: shell syntax error", str(report))
        (nested / "broken.sh").unlink()

        (nested / "broken.mjs").write_text("export const = ;\n", encoding="utf-8")
        result, report = self.run_gate()
        self.assertEqual(result, 1)
        self.assertIn("L3 [.github/scripts/nested/broken.mjs]: JS syntax error", str(report))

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
            (tests / "test_example.py").write_text(
                f"import unittest\nclass Example(unittest.TestCase):\n    def test_example(self): {body}\n",
                encoding="utf-8",
            )

        self.write_indexes("sample", "alpha", "beta", "gamma")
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

    def test_key_python_clis_exist_are_unique_and_keep_existing_coverage(self):
        root = Path(__file__).resolve().parents[1]
        paths = [rel for rel, _ in gate.KEY_PYTHON_CLIS]
        self.assertEqual(len(paths), len(set(paths)))
        for rel in paths:
            self.assertTrue((root / rel).is_file(), rel)
        previous = {
            "skills/frontend-qa/ui-screenshot-comparator/scripts/compare_ui.py",
            "skills/frontend-qa/ui-screenshot-comparator/scripts/calibrate.py",
            "skills/frontend-qa/ui-screenshot-comparator/scripts/check_prerequisites.py",
            "skills/meta/custom-skill-creator/scripts/validate_skill.py",
            "skills/meta/custom-skill-creator/scripts/scaffold_skill.py",
            "skills/engineering/worktree-coordinator/scripts/agent-collaboration.py",
            "skills/meta/skill-evaluator/scripts/evidence.py",
            "skills/git-workflow/worktree-change-classifier/scripts/bucket.py",
        }
        self.assertTrue(previous.issubset(paths))
        added_core = {
            "skills/engineering/engineering-controls-auditor/scripts/check_delivery.py",
            "skills/engineering/open-source-maintainer/scripts/assess.py",
            "skills/engineering/quality-assurance-coordinator/scripts/check_pr_runs.py",
            "skills/engineering/session-coordinator/scripts/check_handoff.py",
        }
        self.assertTrue(added_core.issubset(paths))
        stale_prefixes = (
            "skills/frontend-qa/ui-screenshot-compare/",
            "skills/engineering/agent-collaboration/",
            "skills/meta/skill-evolution/",
            "skills/git-workflow/git-dirty-worktree-bucketing/",
        )
        self.assertFalse(any(rel.startswith(stale_prefixes) for rel in paths))

    def _allowlist_entry(self, path, state="approved", added=None, expires="AUTO", **overrides):
        today = date.today()
        entry = {
            "path": path,
            "state": state,
            "reviewer": "@5102a",
            "reason": "Requires bash-specific test semantics.",
            "review": "Maintainer semantic review with isolated temp probe and red check.",
            "review_ref": "fixture-review",
            "added": added if added is not None else today.isoformat(),
            "expires": (
                ((today + timedelta(days=15)).isoformat() if state == "pending" else None)
                if expires == "AUTO"
                else expires
            ),
        }
        entry.update(overrides)
        return entry

    def _write_allowlist(self, payload):
        text = payload if isinstance(payload, str) else json.dumps(payload, indent=2) + "\n"
        (self.repo / ".harness/shell-test-allowlist.json").write_text(text, encoding="utf-8")

    def test_shell_test_allowlist_missing_or_invalid_schema_fails(self):
        (self.repo / ".harness/shell-test-allowlist.json").unlink()
        rc, report = self.run_gate("--skip-tests")
        self.assertEqual(rc, 1)
        self.assertIn("shell-test-allowlist.json", str(report["errors"]))

        today = date.today()
        bad_payloads = (
            "{bad-json",
            {"schema": 2, "entries": []},
            {"schema": 1, "entries": [], "extra": True},
            {"schema": 1, "entries": [self._allowlist_entry("tests/test_a.sh", extra="x")]},
            {"schema": 1, "entries": [self._allowlist_entry("../test_a.sh")]},
            {"schema": 1, "entries": [self._allowlist_entry("skills/engineering/sample/scripts/agent-collab-test-preflight")]},
            {"schema": 1, "entries": [self._allowlist_entry("tests/test_a.sh"), self._allowlist_entry("tests/test_a.sh")]},
            {"schema": 1, "entries": [self._allowlist_entry("tests/test_a.sh", state="approved", expires=today.isoformat())]},
            {"schema": 1, "entries": [self._allowlist_entry("tests/test_a.sh", state="pending", expires=None)]},
            {"schema": 1, "entries": [self._allowlist_entry("tests/test_a.sh", state="pending", added=today.isoformat(), expires=(today + timedelta(days=31)).isoformat())]},
        )
        for index, payload in enumerate(bad_payloads):
            with self.subTest(index=index):
                self._write_allowlist(payload)
                rc, report = self.run_gate("--skip-tests")
                self.assertEqual(rc, 1)
                self.assertIn("shell-test-allowlist.json", str(report["errors"]))

    def test_shell_test_allowlist_approved_must_exist_and_unlisted_fails(self):
        self._write_allowlist({"schema": 1, "entries": [self._allowlist_entry("tests/test_missing.sh", state="approved")]})
        rc, report = self.run_gate("--skip-tests")
        self.assertEqual(rc, 1)
        self.assertIn("approved entry file does not exist: tests/test_missing.sh", str(report["errors"]))

        tests_dir = self.repo / "tests"
        tests_dir.mkdir(exist_ok=True)
        (tests_dir / "test_extra.sh").write_text("#!/usr/bin/env bash\necho ok\n", encoding="utf-8")
        self._write_allowlist({"schema": 1, "entries": []})
        rc, report = self.run_gate("--skip-tests")
        self.assertEqual(rc, 1)
        self.assertIn("unlisted shell test script", str(report["errors"]))

        self._write_allowlist({"schema": 1, "entries": [self._allowlist_entry("tests/test_extra.sh", state="approved")]})
        (self.skill / "tests").mkdir(exist_ok=True)
        empty_suffix = self.skill / "tests/test_.sh"
        empty_suffix.write_text("#!/usr/bin/env bash\necho empty\n", encoding="utf-8")
        rc, report = self.run_gate("--skip-tests")
        self.assertEqual(rc, 1)
        self.assertIn("skills/engineering/sample/tests/test_.sh", str(report["errors"]))
        empty_suffix.unlink()
        (self.skill / "tests/helper.sh").write_text("#!/usr/bin/env bash\necho helper\n", encoding="utf-8")
        (self.skill / "scripts").mkdir(exist_ok=True)
        (self.skill / "scripts/agent-collab-test-preflight").write_text("#!/usr/bin/env bash\necho preflight\n", encoding="utf-8")
        self.assertEqual(self.run_gate("--skip-tests")[0], 0)

    def test_shell_test_allowlist_pending_expiry_and_skip_tests_cannot_bypass(self):
        today = date.today()
        pending_path = "skills/engineering/sample/tests/test_pending.sh"
        self._write_allowlist({
            "schema": 1,
            "entries": [
                self._allowlist_entry(
                    pending_path,
                    state="pending",
                    added=today.isoformat(),
                    expires=(today + timedelta(days=30)).isoformat(),
                )
            ],
        })
        self.assertEqual(self.run_gate("--skip-tests")[0], 0)

        target = self.repo / pending_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("#!/usr/bin/env bash\necho pending\n", encoding="utf-8")
        self.assertEqual(self.run_gate("--skip-tests")[0], 0)

        self._write_allowlist({
            "schema": 1,
            "entries": [
                self._allowlist_entry(
                    pending_path,
                    state="pending",
                    added=(today - timedelta(days=20)).isoformat(),
                    expires=(today - timedelta(days=1)).isoformat(),
                )
            ],
        })
        rc, report = self.run_gate("--skip-tests")
        self.assertEqual(rc, 1)
        self.assertIn("expired", str(report["errors"]))

    def test_shell_test_allowlist_repo_entries_match_actual_tree(self):
        root = Path(__file__).resolve().parents[1]
        raw = (root / ".harness/shell-test-allowlist.json").read_text(encoding="utf-8")
        entries, errors = gate.validate_shell_test_allowlist(raw)
        self.assertEqual(errors, [])
        self.assertEqual(
            set(entries.keys()),
            {
                "tests/test_install.sh",
                "skills/engineering/session-coordinator/tests/test_session.sh",
                "skills/engineering/worktree-coordinator/tests/test_entrypoints.sh",
            },
        )
        for path, entry in entries.items():
            self.assertEqual(entry["state"], "approved")
            self.assertIsNone(entry["expires"])
            self.assertTrue((root / path).is_file(), path)
