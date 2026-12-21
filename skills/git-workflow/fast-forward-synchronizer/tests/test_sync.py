"""Exercise the documented command sequence without executing Markdown as shell code."""

import os
import shutil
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


class SyncTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._template_temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._template_temp.cleanup)
        cls._template_root = Path(cls._template_temp.name) / "template"
        cls._template_root.mkdir()
        env = _git_env(Path(cls._template_temp.name).parent)

        def run(*args, cwd, ok=True):
            result = subprocess.run(
                ("git", *args), cwd=cwd, env=env, capture_output=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            assert result.returncode == 0, result.stderr
            return result.stdout.decode().rstrip("\n")

        peer = cls._template_root / "peer"
        repo = cls._template_root / "local"
        origin = cls._template_root / "remote.git"
        run("init", "--bare", "-b", "main", origin, cwd=cls._template_root)
        run("clone", origin, peer, cwd=cls._template_root)
        for name in ("upstream.txt", "local.txt"):
            (peer / name).write_bytes(b"base\n")
        run("add", "local.txt", "upstream.txt", cwd=peer)
        run("commit", "-m", "base", cwd=peer)
        run("push", "origin", "main", cwd=peer)
        run("clone", origin, repo, cwd=cls._template_root)
        run("config", "merge.autostash", "true", cwd=repo)
        (repo / "new file").write_bytes(b"untracked\n")
        (peer / "upstream.txt").write_bytes(b"incoming\n")
        run("commit", "-am", "incoming", cwd=peer)
        cls._incoming = run("rev-parse", "HEAD", cwd=peer)

    @staticmethod
    def _rewrite_remote_url(git_dir, old_root, new_root):
        config = git_dir / ".git" / "config"
        if not config.exists():
            return
        text = config.read_text(encoding="utf-8")
        for old, new in (
            (str(old_root), str(new_root)),
            (old_root.as_posix(), new_root.as_posix()),
        ):
            text = text.replace(old, new)
        config.write_text(text, encoding="utf-8")

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.env = _git_env(self.root.parent)
        for name in ("remote.git", "peer", "local"):
            shutil.copytree(self._template_root / name, self.root / name)
        for name in ("peer", "local"):
            self._rewrite_remote_url(self.root / name, self._template_root, self.root)
        self.repo = self.root / "local"
        self.peer = self.root / "peer"
        self.origin = self.root / "remote.git"
        (self.repo / "new file").write_bytes(b"untracked\n")
        self.incoming = self._incoming
        doc = (Path(__file__).resolve().parents[1] / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("disable-model-invocation: true", doc.split("---", 2)[1])
        self.commands = iter(line for line in doc.splitlines() if line.startswith("git "))

    def git(self, *args, cwd=None, ok=True):
        result = subprocess.run(["git", *args], cwd=cwd or self.repo, env=self.env,
                                capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(result.returncode == 0, ok, result.stderr)
        return result.stdout.decode().rstrip("\n")

    def step(self, template, ok=True, **values):
        # Validate each command against a fixed expectation before running it.
        import shlex
        from string import Template

        self.assertEqual(next(self.commands), "git " + template)
        return self.git(*(Template(arg).substitute(values) for arg in shlex.split(template)), ok=ok)

    def snapshot(self):
        return (self.git("rev-parse", "HEAD"), (self.repo / ".git/index").read_bytes(),
                {p.name: p.read_bytes() for p in self.repo.iterdir() if p.is_file()})

    def exercise(self, conflict=False, custom=False, failed=False):
        remote, branch = ("team", "release") if custom else ("origin", "main")
        if custom:
            self.git("remote", "rename", "origin", remote)
            self.git("config", "branch.main.merge", "refs/heads/release")
        self.git("push", "origin", f"main:refs/heads/{branch}", cwd=self.peer)
        dirty = "upstream.txt" if conflict else "local.txt"
        (self.repo / dirty).write_bytes(b"local edit\n")
        if failed:
            self.git("remote", "set-url", remote, self.root / "missing.git")
            self.assertEqual(self.git("rev-parse", "origin/main"), self.git("rev-parse", "HEAD"))
        before = self.snapshot()
        self.assertEqual(self.git("branch", "--show-current"), "main")
        self.assertEqual(self.step('config --get "branch.$branch.remote"', branch="main"), remote)
        ref = self.step('config --get "branch.$branch.merge"', branch="main")
        self.assertEqual(ref, f"refs/heads/{branch}")
        self.step('fetch --no-tags --no-recurse-submodules -- "$remote" "$merge_ref"',
                  remote=remote, merge_ref=ref, ok=not failed)
        if failed:
            self.assertEqual(before, self.snapshot())
            return
        sha = self.step("rev-parse --verify 'FETCH_HEAD^{commit}'")
        self.assertEqual(sha, self.incoming)
        self.assertEqual(sha, self.git("rev-parse", f"{remote}/{branch}"))
        counts = 'rev-list --left-right --count "HEAD...$upstream_sha"'
        self.assertEqual(self.step(counts, upstream_sha=sha).split(), ["0", "1"])
        incoming = self.step('diff --name-only --no-renames -z HEAD "$upstream_sha"', upstream_sha=sha)
        others = self.step("ls-files --others -z")
        self.assertIn("new file", others.split("\0"))
        local = self.git("--no-optional-locks", "status", "--porcelain=v1", "-z")
        overlaps = {r[3:] for r in local.split("\0") if r}.intersection(incoming.split("\0"))
        if conflict:
            self.assertEqual(overlaps, {"upstream.txt"})
            self.assertEqual(before, self.snapshot())
            return
        self.assertFalse(overlaps)
        self.step('merge --ff-only --no-autostash --no-overwrite-ignore "$upstream_sha"', upstream_sha=sha)
        self.assertIsNone(next(self.commands, None))
        self.assertEqual(self.git("rev-parse", "HEAD"), sha)
        self.assertEqual(self.git("rev-list", "--left-right", "--count", "HEAD..." + sha).split(), ["0", "0"])
        self.assertEqual(self.snapshot()[2], {**before[2], "upstream.txt": b"incoming\n"})
        self.assertEqual(self.git("stash", "list"), "")

    def test_preserve_local(self):
        self.exercise()

    def test_overwrite(self):
        self.exercise(conflict=True)

    def test_configured_upstream(self):
        self.exercise(custom=True)

    def test_failed_fetch_stops_with_stale_tracking_ref(self):
        self.exercise(failed=True)
