import importlib.util
import io
import json
import shutil
import sys
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


def _git_env(ceiling):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        GIT_ALLOW_PROTOCOL="file", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="core.hooksPath", GIT_CONFIG_VALUE_0=os.devnull,
        GIT_AUTHOR_NAME="Test", GIT_AUTHOR_EMAIL="test@example.org",
        GIT_COMMITTER_NAME="Test", GIT_COMMITTER_EMAIL="test@example.org",
        GIT_TERMINAL_PROMPT="0", GIT_CEILING_DIRECTORIES=str(ceiling),
    )
    return env


class BucketTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._template_temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._template_temp.cleanup)
        cls._template = Path(cls._template_temp.name) / "repo"
        cls._template.mkdir()
        env = _git_env(Path(cls._template_temp.name).parent)
        for args in (
            ("init", "-b", "main"),
        ):
            result = subprocess.run(
                ("git", *args), cwd=cls._template, env=env, capture_output=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            assert result.returncode == 0, result.stderr
        for name in ("old", "mixed", "staged"):
            (cls._template / name).write_bytes(b"base")
        for args in (
            ("add", "old", "mixed", "staged"),
            ("commit", "-m", "base"),
        ):
            result = subprocess.run(
                ("git", *args), cwd=cls._template, env=env, capture_output=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            assert result.returncode == 0, result.stderr
        script = Path(__file__).resolve().parents[1] / "scripts" / "bucket.py"
        spec = importlib.util.spec_from_file_location("bucket_under_test", script)
        shell = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(shell)
        cls._bucket_script = script
        cls._bucket_module = shell

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.env = _git_env(self.root.parent)
        shutil.copytree(self._template, self.root, dirs_exist_ok=True)

    def call(self, *command, ok=True):
        result = subprocess.run(command, cwd=self.root, env=self.env, capture_output=True,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(result.returncode == 0, ok, result.stderr)
        return result.stdout

    def bucket(self, *args, ok=True):
        index = self.root / ".git" / "index"
        before = index.read_bytes()
        out = io.BytesIO()
        err = io.BytesIO()
        old_argv, old_stdout, old_stderr = sys.argv, sys.stdout, sys.stderr
        stdout = io.TextIOWrapper(out, encoding="utf-8", write_through=True)
        stderr = io.TextIOWrapper(err, encoding="utf-8", write_through=True)
        sys.argv = [str(self._bucket_script), str(self.root), *map(str, args)]
        sys.stdout, sys.stderr = stdout, stderr
        code = 0
        try:
            self._bucket_module.main()
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else 1
        finally:
            stdout.flush()
            stderr.flush()
            sys.argv, sys.stdout, sys.stderr = old_argv, old_stdout, old_stderr
        self.assertEqual(code == 0, ok, err.getvalue())
        self.assertEqual(before, index.read_bytes())
        return out.getvalue()

    def test_exact_paths_and_drift(self):
        new = ["src/新 [1].py", "src/新 1.py", "src/cache", "third_party/a", "CODEOWNERS"]
        for name in new:
            path = self.root / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b"new")
        (self.root / "old").unlink()
        (self.root / "staged").write_bytes(b"stage")
        self.call("git", "add", "staged")
        rows = json.loads(self.bucket())["entries"]
        self.assertEqual([e["path"] for e in rows], sorted(new + ["old", "staged"]))
        self.assertTrue(all(e["bucket"] == "review" for e in rows))
        args = ["--ship", new[0], "--other", new[1], "--exclude", new[2], "--other", new[3],
                "--ship", "old", "--ship", "staged"]
        self.assertEqual(self.bucket(*args, "--ship0", ok=False), b"")
        args.extend(["--other", new[4]])
        self.assertEqual(self.bucket(*args, "--ship0"), b"old\0" + os.fsencode(new[0]) + b"\0")
        self.bucket(*args, "--ship", new[2], ok=False)
        self.bucket(*args[:-4], "--other", "staged", "--other", new[4], "--ship0", ok=False)
        (self.root / new[0]).rename(self.root / "moved")
        self.assertEqual(self.bucket(*args, "--ship0", ok=False), b"")

    def test_directory_pathspec_cannot_collect_other_work(self):
        path = self.root / "old"
        path.unlink()
        path.mkdir()
        # Git lists the missing tracked file without a trailing slash.
        self.assertTrue(json.loads(self.bucket("--ship", "old"))["blocked"])
        (path / "private").write_bytes(b"external work")
        args = ("--ship", "old", "--other", "old/private")
        self.assertTrue(json.loads(self.bucket(*args))["blocked"])
        self.assertEqual(self.bucket(*args, "--ship0", ok=False), b"")
        script = Path(__file__).resolve().parents[1] / "scripts" / "bucket.py"
        self.call(sys.executable, "-B", script, path, *args, "--ship0", ok=False)

    def test_file_cannot_collect_nested_deletions(self):
        directory = self.root / "folder"
        directory.mkdir()
        item = directory / "external"
        item.write_bytes(b"existing")
        self.call("git", "add", "folder/external")
        self.call("git", "commit", "-m", "child")
        item.unlink()
        directory.rmdir()
        directory.write_bytes(b"replacement")
        args = ("--ship", "folder", "--other", "folder/external")
        self.assertTrue(json.loads(self.bucket(*args))["blocked"])
        self.assertEqual(self.bucket(*args, "--ship0", ok=False), b"")

    def test_recreated_deletion(self):
        path = self.root / "old"
        path.unlink()
        self.call("git", "add", "old")
        path.write_bytes(b"recreated")
        row, = json.loads(self.bucket())["entries"]
        self.assertEqual(row["state"], "mixed")
        self.assertCountEqual(row["xy"], ["D ", "??"])
        self.bucket("--ship", "old", "--ship0", ok=False)

    def test_mixed_and_conflict(self):
        path = self.root / "mixed"
        path.write_bytes(b"first")
        self.call("git", "add", "mixed")
        path.write_bytes(b"second")
        self.assertEqual(json.loads(self.bucket())["entries"][0]["state"], "mixed")
        self.bucket("--ship", "mixed", "--ship0", ok=False)
        self.call("git", "commit", "-m", "first")
        self.call("git", "commit", "-am", "second")
        self.call("git", "switch", "-c", "topic", "HEAD~2")
        path.write_bytes(b"topic")
        self.call("git", "commit", "-am", "topic")
        self.call("git", "merge", "main", ok=False)
        self.assertEqual(json.loads(self.bucket())["entries"][0]["state"], "conflict")
        self.bucket("--ship", "mixed", "--ship0", ok=False)
