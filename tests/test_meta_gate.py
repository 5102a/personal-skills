import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import yaml

GATE = Path(__file__).resolve().parents[1] / "scripts" / "meta_gate.py"


class MetaGateTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = Path(temp.name)
        self.env = {
            **{key: value for key, value in os.environ.items() if not key.upper().startswith("GIT_")},
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
        }
        self.git("init", "-q")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("config", "core.hooksPath", str(self.repo / "no-hooks"))
        for path in ("skills/demo/tests/test_example.py", "scripts/install.sh", "LICENSE", "SECURITY.md", "tests/test_gate.py"):
            self.write(path, "assert True\n")
        self.base = self.commit("Initial")

    def git(self, *args):
        return subprocess.check_output(
            ["git", *args], cwd=self.repo, env=self.env, text=True
        ).strip()

    def write(self, path, content):
        destination = self.repo / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(content, encoding="utf-8")

    def commit(self, subject):
        self.git("add", "-A")
        self.git("commit", "-qm", subject)
        return self.git("rev-parse", "HEAD")

    def rules(self, base=None, head="HEAD", branch="fix/test-case"):
        result = subprocess.run(
            [sys.executable, "-B", str(GATE), "--repo", str(self.repo),
             "--base", base or self.base, "--head", head, "--json"],
            env={**self.env, "PR_HEAD_REF": branch}, capture_output=True, text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.assertIn(result.returncode, (0, 1), result.stderr)
        return {violation["rule"] for violation in json.loads(result.stdout)["violations"]}

    def test_pr_branch_is_the_unmodified_short_name(self):
        for branch in ("fix/relay-reconnect", "docs/v2", "ci/branch-checks", "feat/2fa"):
            with self.subTest(branch=branch):
                self.assertEqual(self.rules(branch=branch), set())
        for branch in ("", "main", "fix/", "/x", "fix/123", "fix/1-2", "fix/x/y",
                       "fix//x", "fix/x--y", "fix/-x", "fix/x-", "fix/x_y", "fix/X",
                       "fix/x y", "fix/中文", "fix／x", "user/x", "tool/docs/x",
                       "origin/fix/x", "refs/heads/fix/x", "fix/x\n"):
            with self.subTest(branch=branch):
                self.assertEqual(self.rules(branch=branch), {"invalid_branch"})

    def test_every_non_merge_title_including_empty_and_multiline(self):
        self.git("commit", "--allow-empty", "-qm", "feat(api)!: 添加入口")
        self.git("commit", "--allow-empty", "-qm", "fix!: change path")
        self.assertEqual(self.rules(), set())
        start = self.git("rev-parse", "HEAD")
        for bad in ("", "Merge topic", "unknown: text", "fix(): text", "fix(  ): text",
                    "Fix: text", "fix:text", "docs:   ", "docs: \nbody", "docs:  extra space"):
            with self.subTest(title=bad):
                self.git("commit", "-q", "--allow-empty", "--allow-empty-message", "--cleanup=verbatim", "-m", bad)
                self.assertEqual(self.rules(start), {"invalid_commit_title"})
                start = self.git("rev-parse", "HEAD")
        self.git("commit", "--allow-empty", "-qm", "docs: valid final title")
        self.assertEqual(self.rules(), {"invalid_commit_title"})
        self.assertEqual(self.rules(start), set())

    def test_real_merge_does_not_hide_a_bad_parent(self):
        self.git("checkout", "-qb", "topic")
        self.git("commit", "--allow-empty", "-qm", "bad subject")
        self.git("checkout", "-q", "--detach", self.base)
        self.git("merge", "--no-ff", "-qm", "Merge topic", "topic")
        self.assertEqual(self.rules(), {"invalid_commit_title"})

    def test_normal_breaking_title_cannot_authorize_governance(self):
        self.write("scripts/install.sh", "Changed\n")
        self.commit("ci!: change installer")
        self.assertEqual(self.rules(), {"protected_path_modified"})

    def test_missing_base_fails_closed(self):
        result = subprocess.run(
            [sys.executable, "-I", "-B", str(GATE), "--repo", str(self.repo), "--base", "missing-base"],
            env={**self.env, "PR_HEAD_REF": "docs/test"}, capture_output=True, text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("META-GATE ERROR", result.stderr)

    def test_deleted_test_counted_against_its_own_path(self):
        self.write("skills/demo/notes.md", "Notes\n")
        (self.repo / "skills/demo/tests/test_example.py").unlink()
        self.commit("fix: remove fixture")
        self.assertEqual(self.rules(), {"net_assertion_decrease"})

    def test_protected_paths_and_rename_source(self):
        for path in ("scripts/install.sh", "LICENSE", "SECURITY.md", "tests/test_gate.py"):
            with self.subTest(path=path):
                base = self.git("rev-parse", "HEAD")
                (self.repo / path).rename(self.repo / (Path(path).name + ".moved"))
                self.commit("fix: move file")
                self.assertIn("protected_path_modified", self.rules(base))

    def test_renaming_test_out_of_collection_counts_as_removal(self):
        (self.repo / "skills/demo/tests/test_example.py").rename(self.repo / "skills/demo/helper.py")
        self.commit("fix: move fixture")
        self.assertEqual(self.rules(), {"net_assertion_decrease"})

    def test_renaming_test_to_undiscovered_helper_counts_as_removal(self):
        source = self.repo / "skills/demo/tests/test_example.py"
        original = source
        for filename in ("helper.py", "example.txt"):
            with self.subTest(filename=filename):
                destination = original.with_name(filename)
                source.rename(destination)
                self.commit("fix: move fixture")
                self.assertEqual(self.rules(), {"net_assertion_decrease"})
                source = destination

    def test_moving_test_below_an_uncollected_directory_is_a_removal(self):
        source = self.repo / "skills/demo/tests/test_example.py"
        folder = source.parent / "not_a_package"
        folder.mkdir()
        source.rename(folder / source.name)
        self.commit("test: move outside discovery")
        self.assertEqual(self.rules(), {"net_assertion_decrease"})

    def test_renaming_test_within_collection_preserves_assertions(self):
        (self.repo / "skills/demo/tests/test_example.py").rename(self.repo / "skills/demo/tests/test_moved.py")
        self.commit("fix: move fixture")
        self.assertEqual(self.rules(), set())

    def test_local_pr_recipe_matches_the_trusted_workflow_step(self):
        root = GATE.parents[1]
        workflow = yaml.safe_load((root / ".github/workflows/skill-gate.yml").read_text(encoding="utf-8"))
        steps = workflow["jobs"]["gate"]["steps"]
        step, = [item for item in steps if "PR_BASE_SHA" in item.get("env", {})]
        self.assertEqual(step["if"], "github.event_name == 'pull_request'")
        self.assertEqual(step["env"]["PR_BASE_SHA"], "${{ github.event.pull_request.base.sha }}")
        self.assertEqual(step["env"]["PR_HEAD_SHA"], "${{ github.event.pull_request.head.sha }}")
        self.assertEqual(step["env"]["PR_HEAD_REF"], "${{ github.event.pull_request.head.ref }}")
        self.assertNotIn("${{", step["run"])
        install = next(item for item in steps if "pip install" in item.get("run", ""))
        self.assertLess(steps.index(step), steps.index(install))
        self.assertFalse(step.get("continue-on-error", False))
        commands = step["run"].strip()
        self.assertIn('git show "$PR_BASE_SHA:scripts/meta_gate.py" > "$base_gate"', commands)
        self.assertIn('python3 -I -B "$base_gate"', commands)
        self.assertIn('--base "$PR_BASE_SHA" --head "$PR_HEAD_SHA"', commands)
        self.assertNotIn("--allow-governance", commands)
        guide = (root / "docs/admission-gate.md").read_text(encoding="utf-8")
        self.assertIn(f"\n{commands}\n", guide)
        self.assertLess(guide.index(commands), guide.index("pip install"))
        checks = [item["run"].strip() for item in steps[steps.index(install):] if "run" in item]
        local_block = "\n".join(["(", "set -euo pipefail", *checks, ")"])
        self.assertIn(f"\n{local_block}\n", guide)

    def test_governance_prefix_does_not_allow_mixed_skill_changes(self):
        self.write("scripts/install.sh", "Changed\n")
        self.write("skills/demo/SKILL.md", "Added\n")
        self.commit("chore(harness): mixed change")
        self.assertIn("mixed_governance_and_skills", self.rules())

    def test_shared_skill_validator_is_governance(self):
        self.write("skills/meta/custom-skill-creator/scripts/validate_skill.py", "print('validator')\n")
        self.commit("chore(harness): adjust shared validator")
        self.assertEqual(self.rules(), set())

    def test_governance_and_synthetic_merge(self):
        self.git("checkout", "-qb", "candidate")
        self.write("scripts/install.sh", "Changed\n")
        head = self.commit("chore(harness): adjust installer")
        self.git("checkout", "-q", "--detach", self.base)
        self.git("merge", "--no-ff", "-qm", "Merge candidate", head)
        self.assertEqual(self.rules(), set())

    def test_target_branch_changes_excluded(self):
        self.git("checkout", "-qb", "candidate")
        self.write("skills/demo/SKILL.md", "Added\n")
        head = self.commit("docs: add skill")
        self.git("checkout", "--detach", self.base)
        self.write("scripts/gate.py", "Changed\n")
        base = self.commit("chore(harness): update gate")
        self.assertEqual(self.rules(base, head), set())

    def test_diff_attribute_cannot_hide_removed_assertion(self):
        self.write(".gitattributes", "*.py -diff\n")
        base = self.commit("chore: suppress binary diff")
        self.write("skills/demo/tests/test_example.py", "pass\n")
        self.commit("test: drop assertion")
        self.assertEqual(self.rules(base), {"net_assertion_decrease"})

    def test_move_text_into_code_checks_added_directives(self):
        self.write("skills/demo/notes.md", "# " + "noqa\n")
        base = self.commit("docs: add fixture")
        (self.repo / "skills/demo/notes.md").rename(self.repo / "skills/demo/helper.py")
        self.commit("fix: move fixture")
        self.assertEqual(self.rules(base), {"new_suppression:noqa"})

    def test_quoted_paths_and_header_like_added_lines(self):
        self.write("skills/示例/test_quote.py", "assert True\n")
        head = self.commit("test: add fixture")
        self.write("skills/示例/test_quote.py", "+++ message\n")
        self.commit("test: drop assertion")
        self.assertEqual(self.rules(head), {"net_assertion_decrease"})

    def test_node_assertion_and_shell_check_removals(self):
        for path, check in (
            ("skills/demo/tests/logic.test.mjs", "  assert.equal(actual, expected);\n"),
            ("skills/demo/core/tests/test_script.sh", "[[ x == y ]]\n"),
        ):
            with self.subTest(path=path):
                self.write(path, "# fixture\n" + check)
                base = self.commit("test: add fixture")
                self.write(path, "# fixture\n")
                self.commit("test: remove check")
                self.assertEqual(self.rules(base), {"net_assertion_decrease"})

    def test_node_and_shell_rename_out_of_collection(self):
        for path, new_name, check in (
            ("skills/demo/tests/logic.test.mjs", "helper.mjs", "assert.equal(1, 1);\n"),
            ("skills/demo/core/tests/test_script.sh", "helper.sh", "[[ x == x ]]\n"),
        ):
            with self.subTest(path=path):
                self.write(path, check)
                base = self.commit("test: add fixture")
                source = self.repo / path
                source.rename(source.with_name(new_name))
                self.commit("test: move fixture")
                self.assertEqual(self.rules(base), {"net_assertion_decrease"})

    def test_node_skip_option(self):
        skip_key = "skip"
        for contents in (
            f"test('x', {{ {skip_key}: true }}, () => {{}});\n",
            f"test('x', {{\n  {skip_key}: 'platform',\n}}, () => {{}});\n",
        ):
            with self.subTest(contents=contents):
                base = self.git("rev-parse", "HEAD")
                self.write("skills/demo/tests/logic.test.mjs", contents)
                self.commit("test: bypass check")
                self.assertEqual(self.rules(base), {"new_test_skip:js_skip_option"})
                (self.repo / "skills/demo/tests/logic.test.mjs").unlink()
                self.commit("test: reset fixture")

    def test_known_shell_suite_cannot_disappear_without_assertion_syntax(self):
        for path, rename in (
            ("tests/test_install.sh", False),
            ("skills/demo/core/tests/test_session.sh", True),
        ):
            with self.subTest(path=path):
                self.write(path, "run_fixture_with_internal_checks\n")
                base = self.commit("chore(harness): add fixture")
                source = self.repo / path
                if rename:
                    source.rename(source.with_name("helper.sh"))
                else:
                    source.unlink()
                self.commit("chore(harness): remove fixture")
                self.assertEqual(self.rules(base), {"test_suite_removed"})
