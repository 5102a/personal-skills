import contextlib
import io
from pathlib import Path
import runpy
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
import unittest
from unittest.mock import Mock, patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/agent-collaboration.py"
tool = runpy.run_path(str(SCRIPT))
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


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

    def test_not_yet_created_aliases_follow_platform_case_rules(self):
        insensitive = os.name == "nt"
        self.assertEqual(self.invoke("claim", "Future.py"), 0)
        handler = tool["command_claim"]
        args = tool["build_parser"]().parse_args(["claim", "--session-id", "second", "future.py"])
        with patch.dict(handler.__globals__, {
            "git_root": lambda _: self.root,
            "collab_file": lambda *_: ("fixture", self.state),
            "state_lock": self.lock,
        }), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(handler(args), 2 if insensitive else 0)
        hunk = {"path": "future.py", "start": 7, "end": 8}
        claim = {"path": "Future.py", "mode": "scoped", "ranges": [{"start": 6, "end": 9}]}
        self.assertEqual(tool["hunk_covered_by_claims"](hunk, [claim]), insensitive)
        handler = tool["command_preflight"]
        args = tool["build_parser"]().parse_args(["test-preflight", "--session-id", "first"])
        with patch.dict(handler.__globals__, {
            "git_root": lambda *_: self.root,
            "collab_file": lambda *_: ("fixture", self.state),
            "git_dirty_paths": lambda _: ["future.py"],
            "git_diff_hunks": lambda *_: [hunk],
            "state_lock": self.lock,
        }), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(handler(args), 0)
            self.assertIn("attribution: " + ("owned-or-clean" if insensitive else "mixed-worktree"), out.getvalue())
        self.assertEqual(self.invoke("release", "future.py"), 0)
        self.assertEqual("first" in tool["load_state"](self.state)["sessions"], not insensitive)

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
                           cwd=self.root, env=env, creationflags=FLAGS, check=True, capture_output=True)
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
                           cwd=self.root, env=env, creationflags=FLAGS, check=True, capture_output=True)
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
                           cwd=first, env=env, creationflags=FLAGS, check=True, capture_output=True)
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
            with patch.dict(os.environ, env, clear=True), contextlib.redirect_stdout(output):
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

    def test_preflight_reports_unknown_and_retains_partial_results(self):
        args = tool["build_parser"]().parse_args(
            ["test-preflight", "--workdir", str(self.root), "--session-id", "first"]
        )
        handler = tool["command_preflight"]
        self.save(self.state, {"sessions": {"first": {
            "owned_claims": [{"path": "a", "mode": "scoped"}],
            "lease_expires_at_epoch": tool["now"]() + 60,
        }}})
        failure = subprocess.CalledProcessError(128, "git")
        diff = "--- a/a\n+++ b/a\n@@ -1 +1 @@\n"
        for results, hint in [
            ([failure], "git_root: unknown"),
            ([FileNotFoundError("git")], "git_root: unknown"),
            ([str(self.root), failure, "", ""], "declared_owned_but_clean:\n- unknown"),
            ([str(self.root), "?? external\0", failure, diff], "external_dirty_paths:\n- external"),
            ([str(self.root), " M a\0", diff, failure], "owned_dirty_paths:\n- a"),
        ]:
            output = io.StringIO()
            with self.subTest(hint=hint), patch.dict(handler.__globals__, {
                "collab_file": lambda *_: ("fixture", self.state),
            }), patch.object(subprocess, "check_output", side_effect=results), contextlib.redirect_stdout(output):
                self.assertEqual(handler(args), 1)
                self.assertIn("attribution: unknown", output.getvalue())
                self.assertNotIn("owned-or-clean", output.getvalue())
                self.assertIn(hint, output.getvalue())
                if diff in results:
                    self.assertIn("out_of_scope_dirty_hunks:\n- a:1:1", output.getvalue())

    def test_unbounded_claims_skip_content_and_blob_queries(self):
        parser = tool["build_parser"]()
        with patch.dict(tool["make_claim"].__globals__, {
            "read_lines": self.fail, "git_blob_oid": self.fail,
        }):
            for flags in ([], ["--symbol", "foo"], ["--intent", "review"], ["--mode", "advisory"]):
                args = parser.parse_args(["claim", "a", *flags])
                claim = tool["make_claim"]("a", args, self.root)
                self.assertEqual(tool["stale_by_session"](self.root, {"s": [claim]})["s"],
                                 [(claim, ["file missing"])])
                (self.root / "a").touch()
                self.assertFalse(tool["stale_by_session"](self.root, {"s": [claim]})["s"])
                (self.root / "a").unlink()

    def test_stale_hashes_read_once_across_sessions_preserving_order(self):
        args = tool["build_parser"]().parse_args(["claim", "a", "--lines", "1", "--symbol", "fn:test:2:2"])
        (self.root / "a").write_text("one\ntwo\n", encoding="utf-8")
        with patch.dict(tool["make_claim"].__globals__, {"git_blob_oid": lambda *_: "oid"}):
            claim = tool["make_claim"]("a", args, self.root)
        self.assertEqual(claim["symbols"][0]["blob_oid"], "oid")
        self.assertEqual(claim["ranges"][0]["blob_oid"], "oid")
        self.assertFalse(tool["stale_by_session"](self.root, {"s": [claim]})["s"])
        (self.root / "a").write_text("changed\nchanged\n", encoding="utf-8")
        claims = [claim, tool["legacy_claim"]("b"), claim]
        read = Mock(wraps=tool["read_lines"])
        with patch.dict(tool["stale_by_session"].__globals__, {"read_lines": read}):
            stale = tool["stale_by_session"](self.root, {"s": claims, "t": [claim]})
        read.assert_called_once_with(self.root, "a")
        self.assertEqual([c for c, _ in stale["s"]], claims)
        self.assertEqual(stale["t"][0][1], ["lines 1:1 content changed", "symbol test lines 2:2 content changed"])

    def test_batch_claim_compares_only_matching_paths_in_request_order(self):
        compare = Mock(wraps=tool["compare_claims"])
        handler = tool["command_claim"]
        args = tool["build_parser"]().parse_args(["claim", "--session-id", "first", "z", "a", "c"])
        self.save(self.state, {"sessions": {
            sid: {"owned_paths": paths, "lease_expires_at_epoch": tool["now"]() + 60}
            for sid, paths in [("first", ["c"]), ("other", ["a", "b", "z"]), ("third", ["z"])]
        }})
        output = io.StringIO()
        with patch.dict(handler.__globals__, {
            "git_root": lambda _: self.root,
            "collab_file": lambda *_: ("fixture", self.state),
            "compare_claims": compare,
        }), contextlib.redirect_stdout(output):
            self.assertEqual(handler(args), 2)
        self.assertEqual(compare.call_count, 3)
        self.assertEqual([line.split(" reason=")[0] for line in output.getvalue().splitlines()
                          if line.startswith("conflict:")],
                         ["conflict: z owned_by other", "conflict: z owned_by third", "conflict: a owned_by other"])

    def test_parallel_cli_claims_serialize_on_real_lock(self):
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        env.update(AGENT_CONTEXT_HOME=str(self.root), PYTHONUTF8="1", GIT_CEILING_DIRECTORIES=str(self.root.parent))
        def claim(index):
            return subprocess.run(
                [sys.executable, "-B", str(SCRIPT), "claim", "--project", "race",
                 "--session-id", str(index), "shared" if index < 3 else "independent"],
                cwd=self.root, env=env, creationflags=FLAGS, capture_output=True, timeout=20,
            )
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(claim, range(4)))
        self.assertCountEqual([p.returncode for p in results[:3]], [0, 2, 2], [p.stderr for p in results])
        self.assertEqual(results[3].returncode, 0, results[3].stderr)
        sessions = tool["load_state"](self.root / "project-context" / "race" / "collab.json")["sessions"]
        winner = next(str(i) for i, p in enumerate(results[:3]) if p.returncode == 0)
        self.assertEqual(set(sessions), {winner, "3"})
        for result in results[:3]:
            if result.returncode:
                self.assertIn(f"owned_by {winner}".encode(), result.stdout)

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
