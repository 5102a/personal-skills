import contextlib
import io
from pathlib import Path
import runpy
import os
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/agent-collaboration.py"
# Windows can exercise the Git and state transitions, but only POSIX has flock.
if os.name == "nt":
    with patch.dict(sys.modules, {"fcntl": types.ModuleType("fcntl")}):
        tool = runpy.run_path(str(SCRIPT))
else:
    tool = runpy.run_path(str(SCRIPT))


class CollaborationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.state = self.root / "collab.json"
        self.save = tool["save_state"]

    def invoke(self, command, *paths):
        args = tool["build_parser"]().parse_args([command, "--session-id", "first", *paths])
        with patch.dict(tool[command_to_function(command)].__globals__, {
            "git_root": lambda _: self.root,
            "collab_file": lambda *_: ("fixture", self.state),
            "state_lock": self.lock,
        }), contextlib.redirect_stdout(io.StringIO()):
            return tool[command_to_function(command)](args)

    @contextlib.contextmanager
    def lock(self, _):
        self.lock_acquired = True
        yield

    def test_releasing_all_paths_removes_legacy_and_current_records(self):
        for legacy in (True, False):
            with self.subTest(legacy=legacy):
                record = {"owned_paths": ["one.txt", "two.txt"]}
                if not legacy:
                    record["owned_claims"] = [tool["legacy_claim"](p) for p in record["owned_paths"]]
                self.save(self.state, {"sessions": {"first": record, "other": {}}})
                self.assertEqual(self.invoke("release", "one.txt"), 0)
                self.assertEqual(tool["load_state"](self.state)["sessions"]["first"]["owned_paths"], ["two.txt"])
                self.assertEqual(self.invoke("release", "two.txt"), 0)
                self.assertEqual(tool["load_state"](self.state)["sessions"], {"other": {}})

    def test_status_reaps_expired_sessions_under_lock(self):
        self.save(self.state, {"sessions": {"first": {"lease_expires_at_epoch": 1}}})
        self.lock_acquired = False
        self.assertIsNone(self.invoke("status"))
        self.assertTrue(self.lock_acquired)
        self.assertEqual(tool["load_state"](self.state)["sessions"], {})

    def test_relative_dotfile_and_absolute_alias_share_a_claim(self):
        normalize = tool["normalize_path"]
        self.assertEqual(normalize(".config", self.root), ".config")
        self.assertEqual(normalize("sub/../.config", self.root), normalize(str(self.root / ".config"), self.root))

    def test_project_slug_cannot_leave_context_directory(self):
        with patch.dict(os.environ, {"AGENT_CONTEXT_HOME": str(self.root)}):
            with self.assertRaises(SystemExit):
                tool["collab_file"](self.root, "../outside")
            self.assertFalse((self.root / "outside").exists())

    def test_git_paths_preserve_spaces_and_non_ascii(self):
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        def git(*args):
            subprocess.run(["git", "-c", "core.hooksPath=" + str(self.root / "unused"), *args],
                           cwd=self.root, env=env, check=True, capture_output=True)
        git("init")
        staged = self.root / "多字 文件.py"
        staged.write_text("x = 1\n", encoding="utf-8")
        git("add", "--", staged.name)
        if os.name != "nt":
            (self.root / "another -> name.py").write_text("x = 2\n", encoding="utf-8")
        (self.root / "未 跟踪.txt").touch()
        with patch.dict(os.environ, env, clear=True):
            expected = [staged.name, "未 跟踪.txt"]
            if os.name != "nt":
                expected.append("another -> name.py")
            self.assertEqual(tool["git_dirty_paths"](self.root), sorted(expected))
            self.assertEqual(tool["git_diff_hunks"](self.root), [{"path": staged.name, "start": 1, "end": 1}])

    def test_git_deletions_cover_original_ranges_and_renames_keep_both_paths(self):
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        def git(*args):
            subprocess.run(["git", "-c", "core.hooksPath=" + str(self.root / "unused"),
                            "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", *args],
                           cwd=self.root, env=env, check=True, capture_output=True)
        git("init")
        partial = self.root / "partial file.py"
        whole = self.root / "whole file.py"
        original = "".join(f"line {i}\n" for i in range(1, 21))
        partial.write_text(original, encoding="utf-8")
        whole.write_text(original, encoding="utf-8")
        git("add", ".")
        git("commit", "-m", "fixture")
        partial.write_text("".join(original.splitlines(keepends=True)[:10]), encoding="utf-8")
        git("mv", whole.name, "renamed file.py")
        with patch.dict(os.environ, env, clear=True):
            self.assertEqual(tool["git_dirty_paths"](self.root),
                             ["partial file.py", "renamed file.py", "whole file.py"])
            self.assertCountEqual(tool["git_diff_hunks"](self.root), [
                {"path": "partial file.py", "start": 11, "end": 20},
                {"path": "renamed file.py", "start": 1, "end": 20},
                {"path": "whole file.py", "start": 1, "end": 20},
            ])

    def test_conflict_is_scoped_to_physical_worktree(self):
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                   AGENT_CONTEXT_HOME=str(self.root / "context"))
        first = self.root / "first"
        second = self.root / "second"
        first.mkdir()
        def git(*args):
            subprocess.run(["git", "-c", "core.hooksPath=" + str(self.root / "unused"),
                            "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", *args],
                           cwd=first, env=env, check=True, capture_output=True)
        git("init")
        (first / "parser.py").write_text("line\n" * 30, encoding="utf-8")
        git("add", "--", "parser.py")
        git("commit", "-m", "fixture")
        git("worktree", "add", "--detach", str(second))
        def cli(command, worktree, sid, *extra):
            handler = tool["command_preflight" if command == "test-preflight" else "command_" + command]
            args = tool["build_parser"]().parse_args(
                [command, "--workdir", str(worktree), "--session-id", sid, *extra]
            )
            output = io.StringIO()
            lock_override = {"state_lock": self.lock} if os.name == "nt" else {}
            with patch.dict(os.environ, env, clear=True), patch.dict(handler.__globals__, lock_override), contextlib.redirect_stdout(output):
                return handler(args), output.getvalue()
        self.assertEqual(cli("claim", first, "one", "--lines", "10:20", "parser.py")[0], 0)
        outcome, output = cli("claim", first, "two", "--lines", "15:25", "parser.py")
        self.assertEqual(outcome, 2)
        self.assertIn("owned_by one", output)
        self.assertEqual(cli("claim", second, "two", "--lines", "15:25", "parser.py")[0], 0)
        (first / "未登记文件.py").touch()
        outcome, output = cli("test-preflight", first, "one")
        self.assertEqual(outcome, 0)
        self.assertIn("external_dirty_paths:\n- 未登记文件.py", output)
        self.assertIn("attribution: mixed-worktree", output)

    def test_partial_hunk_is_outside_declared_ranges(self):
        claim = {"path": "one.txt", "mode": "scoped", "ranges": [{"start": 5, "end": 10}]}
        covered = tool["hunk_covered_by_claims"]
        hunk = {"path": "one.txt", "start": 6, "end": 11}
        self.assertFalse(covered(hunk, [claim]))
        adjacent = {**claim, "ranges": [{"start": 11, "end": 12}]}
        self.assertTrue(covered(hunk, [adjacent, claim]))
        self.assertFalse(covered(hunk, [{**adjacent, "path": "other.txt"}, claim]))


def command_to_function(command):
    return "command_" + command
