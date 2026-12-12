import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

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

    def rules(self, base=None, head="HEAD"):
        result = subprocess.run(
            [sys.executable, "-B", str(GATE), "--repo", str(self.repo),
             "--base", base or self.base, "--head", head, "--json"],
            env=self.env, capture_output=True, text=True
        )
        self.assertIn(result.returncode, (0, 1), result.stderr)
        return {violation["rule"] for violation in json.loads(result.stdout)["violations"]}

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

    def test_renaming_test_within_collection_preserves_assertions(self):
        (self.repo / "skills/demo/tests/test_example.py").rename(self.repo / "skills/demo/tests/test_moved.py")
        self.commit("fix: move fixture")
        self.assertEqual(self.rules(), set())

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
