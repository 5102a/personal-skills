import contextlib
import io
import json
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "assess.py"
sys.path.insert(0, str(SCRIPT.parent))
import assess


class RepositoryTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()

    def seed(self, *paths):
        for relative in paths:
            file = self.root / relative
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text("not evidence of compliance", encoding="utf8")

    def codes(self, policy):
        notes = assess.follow_up(assess.inventory(self.root), {"policy": policy})
        return {note["code"] for note in notes}

    def test_community_files_do_not_prove_enforcement(self):
        self.seed("docs/README.rst", ".github/CONTRIBUTING.md", "SECURITY.md",
                  ".github/CODEOWNERS", ".github/workflows/check.yml",
                  ".github/ISSUE_TEMPLATE/config.yml", ".github/ISSUE_TEMPLATE/bug.yaml")
        report = assess.assess(self.root)
        local = report["local"]
        self.assertIsNone(report["snapshot"])
        self.assertNotIn("verdict", report)
        self.assertEqual(local["files"]["readme"], ["docs/README.rst"])
        self.assertEqual(local["folder_counts"], {".github/ISSUE_TEMPLATE": 1, ".github/workflows": 1})
        self.assertTrue({"enforcement_unknown", "check_reporting"} <= self.codes({}))

    def test_gitlab_monorepo_and_standalone_library(self):
        self.seed(".gitlab-ci.yml", ".gitlab/CODEOWNERS", ".gitlab/merge_request_templates/default.md",
                  "pnpm-workspace.yaml", "package.json", "COPYING")
        local = assess.inventory(self.root)
        self.assertEqual(local["files"]["ci"], [".gitlab-ci.yml"])
        self.assertFalse({"owners", "pr_template", "license"} & set(local["not_observed"]))
        self.assertIn("workspace", self.codes({}))
        (self.root / "pnpm-workspace.yaml").unlink()
        self.assertNotIn("workspace", self.codes({}))

    def test_only_template_routing_config_is_not_a_template(self):
        self.seed(".github/ISSUE_TEMPLATE/config.yml", ".github/workflows/config.yaml")
        local = assess.inventory(self.root)
        self.assertIn("issue_template", local["not_observed"])
        self.assertNotIn("ci", local["not_observed"])

    def test_missing_and_truncated_paths_are_not_silent(self):
        self.seed(".github/workflows/first.yaml", ".github/workflows/second.yml", "README.md/bad")
        with patch.object(assess, "MAX_ENTRIES", 1):
            result = assess.inventory(self.root)
        self.assertEqual(result["incomplete"], [".github/workflows", "README.md"])
        self.assertEqual(result["folder_counts"][".github/workflows"], 1)

    def test_skips_linked_ancestor_without_opening_it(self):
        self.seed(".github/workflows/check.yml")
        original = Path.lstat

        def fake_link(path):
            if path == self.root / ".github":
                return SimpleNamespace(st_mode=stat.S_IFLNK)
            if self.root / ".github" in path.parents:
                self.fail("followed linked folder")
            return original(path)

        with patch.object(Path, "lstat", fake_link):
            result = assess.inventory(self.root)
        self.assertEqual(result["incomplete"], [".github"])
        self.assertIn("ci", result["not_observed"])
        reparse = SimpleNamespace(st_mode=stat.S_IFDIR,
                                  st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
        self.assertTrue(assess.linked(reparse))

    def test_reject_link_in_root_and_snapshot_ancestors(self):
        self.seed("alias/repo/README.md", "alias/input/facts.json")
        alias = self.root / "alias"
        original = Path.lstat

        def linked_parent(path):
            if path == alias:
                return SimpleNamespace(st_mode=stat.S_IFDIR,
                                       st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
            return original(path)

        with patch.object(Path, "lstat", linked_parent):
            for target, directory in ((alias / "repo", True), (alias / "input/facts.json", False)):
                with self.subTest(directory=directory), self.assertRaises(ValueError):
                    assess.local_path(target, directory)

    def test_unreadable_workflow_folder_is_incomplete(self):
        self.seed(".github/workflows/check.yml")
        with patch.object(assess.os, "scandir", side_effect=PermissionError):
            result = assess.assess(self.root)
        self.assertIn(".github/workflows", result["local"]["incomplete"])
        self.assertIn("limited_inventory", [n["code"] for n in result["follow_up"]])

    def test_eligibility_and_private_reporting_are_independent(self):
        policy = dict(writers=1, approvals=1, self_approval=False, private_reporting=True,
                      owner_review=True, required_checks=1)
        self.assertIn("review_capacity", self.codes(policy))
        self.assertIn("owners_unseen", self.codes(policy))
        self.assertNotIn("check_reporting", self.codes(policy))
        self.assertNotIn("review_capacity", self.codes(dict(policy, writers=2)))
        self.assertNotIn("review_capacity", self.codes(dict(policy, approvals=0)))
        del policy["self_approval"]
        self.assertNotIn("review_capacity", self.codes(policy))
        self.assertIn("check_reporting", self.codes(dict(policy, private_reporting=False)))

    def test_cli_in_untrusted_directory_does_not_import_or_write(self):
        self.seed("README.md", "LICENSE", ".github/workflows/private-file-name.yml")
        for name in ("observations.py", "json.py", "sitecustomize.py", "setup.py"):
            (self.root / name).write_text("raise RuntimeError('imported target')", encoding="utf8")
        before = {f: f.read_bytes() for f in self.root.rglob("*") if f.is_file()}
        run = subprocess.run([sys.executable, "-I", "-B", str(SCRIPT), "."], cwd=self.root,
                             capture_output=True, text=True, timeout=15,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertNotIn("private-file-name", run.stdout)
        self.assertNotIn("not evidence", run.stdout)
        self.assertEqual(json.loads(run.stdout)["local"]["files"]["license"], ["LICENSE"])
        self.assertEqual(before, {f: f.read_bytes() for f in self.root.rglob("*") if f.is_file()})

    def test_cli_rejects_bad_input_without_echoing_content(self):
        snapshot = self.root / "facts.json"
        snapshot.write_text('{"hidden-value":"not-for-output"}', encoding="utf8")
        for args in (["--project", "tool"], ["--snapshot", str(snapshot)]):
            err = io.StringIO()
            with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as raised:
                assess.main([str(self.root), *args])
            self.assertEqual(raised.exception.code, 2)
            self.assertNotIn("not-for-output", err.getvalue())
            self.assertNotIn("hidden-value", err.getvalue())


if __name__ == "__main__":
    unittest.main()
