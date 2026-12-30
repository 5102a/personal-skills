import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts/skills_cli.py"
sys.path.insert(0, str(ROOT / "scripts"))
import skill_profiles
import skills_cli

SKILL_VERSION = runpy.run_path(
    str(ROOT / "skills/meta/skill-evaluator/scripts/evidence.py")
)["skill_version"]
CATALOG = {row["name"]: row for row in skill_profiles.report(ROOT)["skills"]}
MARKER = ".personal-skills-install-source"


def child_env(**overrides):
    env = os.environ.copy()
    env.pop("PYTHONUTF8", None)
    env.pop("PYTHONIOENCODING", None)
    env.update(overrides)
    return env


def snapshot(root):
    root = Path(root)
    if not root.exists():
        return None
    items = {}
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        if path.is_symlink():
            items[rel] = ("link", os.readlink(path))
        elif path.is_dir():
            items[rel] = ("dir",)
        else:
            items[rel] = ("file", path.read_bytes())
    return items


class SkillsCliTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tmp = Path(directory.name)
        self.source = self.tmp / "source"
        (self.source / "skills").mkdir(parents=True)
        (self.source / "scripts").mkdir(parents=True)
        shutil.copyfile(ROOT / "scripts/skill-names.tsv", self.source / "scripts/skill-names.tsv")
        self.copied = set()

    def add_skills(self, *names):
        for name in names:
            if name in self.copied:
                continue
            rel = CATALOG[name]["source"]
            dest = self.source / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(ROOT / rel, dest)
            self.copied.add(name)
        return self.source

    def add_role(self, role):
        return self.add_skills(*skill_profiles.PROFILES[role])

    def synthetic_source(self, name="synthetic-source"):
        source = self.tmp / name
        (source / "scripts").mkdir(parents=True, exist_ok=True)
        (source / "scripts/skill-names.tsv").write_text("", encoding="utf-8")
        return source

    def add_synthetic_skill(self, source, name):
        skill_dir = Path(source) / "skills" / "quality" / name
        if skill_dir.exists():
            return skill_dir
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text(
            f"---\nname: {name}\ndescription: Synthetic {name} test skill\n---\n\n# {name}\n",
            encoding="utf-8",
        )
        return skill_dir

    def device(self, name="dev-a", clients=("agents", "claude"), projects=()):
        root = self.tmp / name
        for client in clients:
            (root / "clients" / client / "skills").mkdir(parents=True, exist_ok=True)
        for project in projects:
            (root / "projects" / project / "skills").mkdir(parents=True, exist_ok=True)
        return root

    def write_private(self, device, project, name):
        folder = device / "projects" / project / "skills" / name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "SKILL.md").write_text(
            f"---\nname: {name}\ndescription: Private project skill for {project}\n---\n\n# {name}\n",
            encoding="utf-8",
        )
        (folder / "notes.txt").write_text(f"private {name}\n", encoding="utf-8")
        return folder

    def append(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(text)

    def cli(self, *args, expect=None, json_output=True):
        command = [sys.executable, "-I", "-B", str(CLI), *[str(arg) for arg in args]]
        proc = subprocess.run(
            command,
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=90,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if expect is not None:
            self.assertEqual(
                proc.returncode,
                expect,
                f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}",
            )
        if not json_output:
            return proc.stdout + proc.stderr, proc
        try:
            return json.loads(proc.stdout), proc
        except json.JSONDecodeError:
            self.fail(f"expected JSON stdout, got:\n{proc.stdout}\nstderr:\n{proc.stderr}")

    def cli_strict_utf8(self, *args, env=None):
        command = [sys.executable, "-B", str(CLI), *[str(arg) for arg in args]]
        return subprocess.run(
            command,
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="strict",
            timeout=90,
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    def cli_json(self, *args, expect=None):
        return self.cli(*args, "--json", expect=expect)[0]

    def test_connect_preview_is_read_only_and_repeated_apply_is_noop(self):
        self.add_role("personal")
        dev = self.device("dev-a", clients=("agents", "claude", "codex"), projects=("alpha",))
        codex_dir = dev / "clients/codex/skills"
        (codex_dir / "keep.txt").write_text("keep\n", encoding="utf-8")
        args = [
            "connect", "--device", dev, "--source", self.source,
            "--client", "agents", "--client", "claude",
            "--global", "workplace-writer", "--role", "personal",
            "--project", "alpha", "--mode", "copy",
        ]
        before = snapshot(dev)
        preview = self.cli_json(*args, expect=0)
        self.assertTrue(preview["preview"])
        self.assertEqual(preview["mode"], "preview")
        self.assertEqual(preview["state"], "preview")
        self.assertEqual(preview["device"], "dev-a")
        self.assertEqual(preview["device_path"], str(dev.resolve()))
        clients = {row["name"]: row for row in preview["discovered"]["clients"]}
        self.assertTrue(clients["agents"]["selected"])
        self.assertTrue(clients["claude"]["selected"])
        self.assertTrue(clients["codex"]["exists"])
        self.assertFalse(clients["codex"]["selected"])
        self.assertIn("personal", preview["discovered"]["roles"])
        self.assertIn("alpha", preview["discovered"]["projects"])
        installs = {(a["target"], a["skill"]) for a in preview["actions"] if a["action"] == "install"}
        expected = {
            ("clients/agents/skills/workplace-writer", "workplace-writer"),
            ("clients/claude/skills/workplace-writer", "workplace-writer"),
            ("roles/personal/skills/requirements-clarifier", "requirements-clarifier"),
            ("roles/personal/skills/workplace-writer", "workplace-writer"),
        }
        self.assertEqual(installs, expected)
        for action in preview["actions"]:
            if action["action"] == "install":
                self.assertRegex(action["source_version"], r"^[0-9a-f]{64}$")
                self.assertFalse(action["applied"])
        self.assertFalse(preview["changed"])
        self.assertEqual(preview["conflicts"], [])
        self.assertEqual(snapshot(dev), before)

        applied = self.cli_json(*args, "--apply", expect=0)
        self.assertTrue(applied["changed"])
        self.assertEqual(applied["state"], "ok")
        self.assertTrue(all(a["applied"] for a in applied["actions"] if a["action"] == "install"))
        self.assertTrue((dev / ".skills-cli/state.json").is_file())
        for target, name in expected:
            entry = dev / target
            self.assertTrue((entry / "SKILL.md").is_file(), entry)
            source_dir = self.source / CATALOG[name]["source"]
            self.assertEqual(SKILL_VERSION(entry)[1], SKILL_VERSION(source_dir)[1])
        self.assertEqual((codex_dir / "keep.txt").read_text(encoding="utf-8"), "keep\n")
        self.assertEqual(sorted(p.name for p in codex_dir.iterdir()), ["keep.txt"])
        after_first = snapshot(dev)

        again = self.cli_json(*args, "--apply", expect=0)
        self.assertFalse(again["changed"])
        self.assertEqual(again["conflicts"], [])
        self.assertTrue(all(a["action"] in ("noop", "noop_duplicate") for a in again["actions"]))
        self.assertEqual(snapshot(dev), after_first)

    def test_role_project_isolation_global_visibility_and_explicit_only(self):
        for role in ("personal", "engineering", "manual-git"):
            self.add_role(role)
        dev = self.device("dev-a", clients=("agents", "claude"), projects=("alpha", "beta"))
        self.write_private(dev, "alpha", "alpha-helper")
        self.write_private(dev, "beta", "beta-helper")
        self.cli_json(
            "connect", "--device", dev, "--source", self.source,
            "--client", "agents", "--client", "claude",
            "--global", "workplace-writer",
            "--role", "personal", "--role", "engineering", "--role", "manual-git",
            "--project", "alpha", "--project", "beta",
            "--mode", "copy", "--apply", expect=0,
        )
        self.assertEqual(sorted(p.name for p in (dev / "clients/agents/skills").iterdir()), ["workplace-writer"])
        self.assertEqual(sorted(p.name for p in (dev / "roles/personal/skills").iterdir()),
                         sorted(skill_profiles.PROFILES["personal"]))
        self.assertEqual(sorted(p.name for p in (dev / "roles/engineering/skills").iterdir()),
                         sorted(skill_profiles.PROFILES["engineering"]))
        self.assertEqual(sorted(p.name for p in (dev / "roles/manual-git/skills").iterdir()),
                         sorted(skill_profiles.PROFILES["manual-git"]))
        self.assertTrue((dev / "projects/alpha/skills/alpha-helper/SKILL.md").is_file())
        self.assertTrue((dev / "projects/beta/skills/beta-helper/SKILL.md").is_file())

        def load(role=None, project=None, skill=None, *extra, expect=0):
            args = ["load", "--device", dev, "--source", self.source, "--client", "agents"]
            if role:
                args += ["--role", role]
            if project:
                args += ["--project", project]
            if skill:
                args += ["--skill", skill]
            return self.cli_json(*args, *extra, expect=expect)

        visible = load("personal", "alpha", "workplace-writer")
        self.assertEqual(visible["state"], "effective")
        self.assertRegex(visible["loaded_version"], r"^[0-9a-f]{64}$")
        blocked = load("personal", "alpha", "bug-diagnostician", expect=3)
        self.assertEqual(blocked["state"], "blocked")
        self.assertEqual(blocked["reason"], "not_authorized")
        self.assertEqual(load("engineering", "beta", "bug-diagnostician")["state"], "effective")
        self.assertEqual(load("personal", "beta", "alpha-helper", expect=3)["reason"], "not_authorized")
        self.assertEqual(load("engineering", "beta", "fast-forward-synchronizer", expect=3)["reason"], "not_authorized")
        listing = load("personal", "alpha", expect=0)
        names = [row["name"] for row in listing["visible"]]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(set(names), {"workplace-writer", "requirements-clarifier", "alpha-helper"})
        writer = next(row for row in listing["visible"] if row["name"] == "workplace-writer")
        self.assertGreaterEqual(len(writer["locations"]), 2)
        self.assertEqual(len({loc["version"] for loc in writer["locations"]}), 1)
        implicit = load("manual-git", None, "single-commit-rebaser", expect=4)
        self.assertEqual(implicit["state"], "blocked")
        self.assertEqual(implicit["reason"], "explicit_only")
        explicit = load("manual-git", None, "single-commit-rebaser", "--explicit", expect=0)
        self.assertEqual(explicit["state"], "effective")
        self.assertTrue(explicit["explicit_only"])
        manual = load("manual-git", None, expect=0)
        rebaser = next(row for row in manual["visible"] if row["name"] == "single-commit-rebaser")
        self.assertTrue(rebaser["explicit_only"])

    def test_single_source_updates_body_script_and_references_atomically(self):
        self.add_skills("requirements-clarifier", "workplace-writer")
        dev = self.device("dev-a", clients=("agents", "claude"), projects=("alpha",))
        self.cli_json(
            "connect", "--device", dev, "--source", self.source,
            "--client", "agents", "--client", "claude",
            "--global", "requirements-clarifier", "--project", "alpha",
            "--project-skill", "requirements-clarifier", "--mode", "copy", "--apply", expect=0,
        )
        targets = [
            dev / "clients/agents/skills/requirements-clarifier",
            dev / "clients/claude/skills/requirements-clarifier",
            dev / "projects/alpha/skills/requirements-clarifier",
        ]
        source_dir = self.source / CATALOG["requirements-clarifier"]["source"]
        v1 = SKILL_VERSION(source_dir)[1]
        markers = set()
        for entry in targets:
            self.assertEqual(SKILL_VERSION(entry)[1], v1)
            marker = (entry / MARKER).read_text(encoding="utf-8").strip()
            markers.add(marker)
            self.assertEqual(Path(marker).resolve(), source_dir.resolve())
        self.assertEqual(len(markers), 1)

        token = "SYNC-TOKEN-7f3a"
        self.append(source_dir / "SKILL.md", f"\n<!-- {token}-body -->\n")
        self.append(source_dir / "scripts/test_grill.py", f"\n# {token}-script\n")
        self.append(source_dir / "references/mode-policy.md", f"\n{token}-reference\n")
        v2 = SKILL_VERSION(source_dir)[1]
        self.assertNotEqual(v1, v2)

        synced = self.cli_json("sync", "--device", dev, "--source", self.source, "--apply", expect=0)
        self.assertTrue(synced["changed"])
        updates = [a for a in synced["actions"] if a["action"] == "update"]
        self.assertEqual({a["target"] for a in updates}, {t.relative_to(dev).as_posix() for t in targets})
        for entry in targets:
            self.assertEqual(SKILL_VERSION(entry)[1], v2)
            self.assertIn(f"{token}-body", (entry / "SKILL.md").read_text(encoding="utf-8"))
            self.assertIn(f"{token}-script", (entry / "scripts/test_grill.py").read_text(encoding="utf-8"))
            self.assertIn(f"{token}-reference", (entry / "references/mode-policy.md").read_text(encoding="utf-8"))
        after = snapshot(dev)
        repeat = self.cli_json("sync", "--device", dev, "--source", self.source, "--apply", expect=0)
        self.assertFalse(repeat["changed"])
        self.assertTrue(all(a["action"] == "noop" for a in repeat["actions"]))
        self.assertEqual(snapshot(dev), after)

        drifted = targets[0]
        self.append(drifted / "SKILL.md", "\nLOCAL-DRIFT\n")
        status = self.cli_json("status", "--device", dev, "--source", self.source, expect=1)
        self.assertEqual(status["state"], "attention")
        conflict = next(c for c in status["conflicts"]
                        if c["target"] == "clients/agents/skills/requirements-clarifier")
        self.assertEqual(conflict["reason"], "local_modified")
        self.assertIn("SKILL.md", conflict["diff"]["modified"])
        blocked = self.cli_json("sync", "--device", dev, "--source", self.source, "--apply", expect=1)
        self.assertTrue(any(c["reason"] == "local_modified" for c in blocked["conflicts"]))
        self.assertIn("LOCAL-DRIFT", (drifted / "SKILL.md").read_text(encoding="utf-8"))
        self.assertEqual(SKILL_VERSION(targets[1])[1], v2)

        shutil.copyfile(source_dir / "SKILL.md", drifted / "SKILL.md")
        self.assertEqual(SKILL_VERSION(drifted)[1], v2)
        restored = self.cli_json("sync", "--device", dev, "--source", self.source, "--apply", expect=0)
        self.assertFalse(restored["changed"])

    def test_runtime_effect_old_session_retains_and_new_session_sees_update(self):
        self.add_skills("workplace-writer")
        dev = self.device("dev-a", clients=("agents",))
        self.cli_json(
            "connect", "--device", dev, "--source", self.source,
            "--client", "agents", "--global", "workplace-writer", "--mode", "copy", "--apply", expect=0,
        )
        source_dir = self.source / CATALOG["workplace-writer"]["source"]
        v1 = SKILL_VERSION(source_dir)[1]
        opened = self.cli_json(
            "load", "--device", dev, "--source", self.source,
            "--client", "agents", "--role", "personal", "--skill", "workplace-writer",
            "--open-session", "old", expect=0,
        )
        self.assertEqual(opened["state"], "effective")
        self.assertEqual(opened["loaded_version"], v1)
        self.assertTrue(opened["session_opened"])
        self.assertTrue(opened["verified"])

        self.append(source_dir / "SKILL.md", "\nRUNTIME-V2\n")
        v2 = SKILL_VERSION(source_dir)[1]
        self.assertNotEqual(v1, v2)
        self.cli_json("sync", "--device", dev, "--source", self.source, "--apply", expect=0)

        status = self.cli_json("status", "--device", dev, "--source", self.source, expect=0)
        pending = status["pending_reload"]
        self.assertEqual(len(pending), 1)
        row = pending[0]
        self.assertEqual(row["session"], "old")
        self.assertEqual(row["skill"], "workplace-writer")
        self.assertEqual(row["loaded_version"], v1)
        self.assertEqual(row["distributed_version"], v2)
        self.assertEqual(row["source_version"], v2)
        self.assertTrue(row["reload_required"])

        old = self.cli_json(
            "load", "--device", dev, "--source", self.source,
            "--client", "agents", "--role", "personal", "--skill", "workplace-writer",
            "--session", "old", expect=5,
        )
        self.assertEqual(old["state"], "pending_reload")
        self.assertEqual(old["loaded_version"], v1)
        self.assertEqual(old["distributed_version"], v2)
        self.assertTrue(old["reload_required"])
        self.assertTrue(old["verified"])

        new = self.cli_json(
            "load", "--device", dev, "--source", self.source,
            "--client", "agents", "--role", "personal", "--skill", "workplace-writer", expect=0,
        )
        self.assertEqual(new["state"], "effective")
        self.assertEqual(new["loaded_version"], v2)
        self.assertEqual(new["distributed_version"], v2)
        self.cli_json(
            "load", "--device", dev, "--source", self.source,
            "--client", "agents", "--role", "personal", "--skill", "workplace-writer",
            "--open-session", "new", expect=0,
        )
        status2 = self.cli_json("status", "--device", dev, "--source", self.source, expect=0)
        self.assertEqual({row["session"] for row in status2["pending_reload"]}, {"old"})
        unknown = self.cli_json(
            "load", "--device", dev, "--source", self.source,
            "--client", "agents", "--role", "personal", "--skill", "workplace-writer",
            "--session", "never-opened", expect=0,
        )
        self.assertEqual(unknown["state"], "unknown")
        self.assertIsNone(unknown["loaded_version"])
        self.assertFalse(unknown["verified"])

    def test_offline_device_catches_up_directly_and_repeat_sync_is_idempotent(self):
        self.add_skills("workplace-writer")
        dev_a = self.device("dev-a", clients=("agents",))
        dev_b = self.device("dev-b", clients=("agents",))
        for dev in (dev_a, dev_b):
            self.cli_json(
                "connect", "--device", dev, "--source", self.source,
                "--client", "agents", "--global", "workplace-writer",
                "--mode", "copy", "--apply", expect=0,
            )
        source_dir = self.source / CATALOG["workplace-writer"]["source"]
        entry_a = dev_a / "clients/agents/skills/workplace-writer"
        entry_b = dev_b / "clients/agents/skills/workplace-writer"
        v0 = SKILL_VERSION(source_dir)[1]
        self.assertEqual(SKILL_VERSION(entry_b)[1], v0)

        offline = self.cli_json(
            "sync", "--device", dev_b, "--source", self.source, "--offline", "--apply", expect=0,
        )
        self.assertTrue(offline["offline"])
        self.assertFalse(offline["changed"])
        self.assertEqual(offline["state"], "offline")
        self.assertEqual(SKILL_VERSION(entry_b)[1], v0)

        self.append(source_dir / "SKILL.md", "\nUPDATE-ONE\n")
        v1 = SKILL_VERSION(source_dir)[1]
        self.cli_json("sync", "--device", dev_a, "--source", self.source, "--apply", expect=0)
        self.assertEqual(SKILL_VERSION(entry_a)[1], v1)
        self.append(source_dir / "SKILL.md", "\nUPDATE-TWO\n")
        v2 = SKILL_VERSION(source_dir)[1]
        self.cli_json("sync", "--device", dev_a, "--source", self.source, "--apply", expect=0)
        self.assertEqual(SKILL_VERSION(entry_a)[1], v2)

        b_offline = self.cli_json(
            "status", "--device", dev_b, "--source", self.source, "--offline", expect=0,
        )
        self.assertTrue(b_offline["offline"])
        self.assertEqual(b_offline["state"], "offline")
        skill_row = next(s for s in b_offline["skills"] if s["name"] == "workplace-writer")
        self.assertEqual(skill_row["installed_versions"]["clients/agents/skills/workplace-writer"], v0)
        self.assertEqual(SKILL_VERSION(entry_b)[1], v0)
        self.assertIn("reconnect", " ".join(b_offline["next"]).lower())

        caught = self.cli_json(
            "sync", "--device", dev_b, "--source", self.source, "--apply", expect=0,
        )
        self.assertTrue(caught["changed"])
        update = next(a for a in caught["actions"] if a["action"] == "update")
        self.assertEqual(update["installed_version"], v0)
        self.assertEqual(update["source_version"], v2)
        self.assertEqual(SKILL_VERSION(entry_b)[1], v2)
        self.assertEqual(sorted(p.name for p in entry_b.parent.iterdir()), ["workplace-writer"])
        self.assertEqual(caught["last_success"]["versions"]["workplace-writer"], v2)
        after = snapshot(dev_b)
        repeat = self.cli_json(
            "sync", "--device", dev_b, "--source", self.source, "--apply", expect=0,
        )
        self.assertFalse(repeat["changed"])
        self.assertTrue(all(a["action"] == "noop" for a in repeat["actions"]))
        self.assertEqual(snapshot(dev_b), after)
        b_status = self.cli_json("status", "--device", dev_b, "--source", self.source, expect=0)
        self.assertEqual(b_status["state"], "ok")

    def test_cleanup_old_copies_preserves_local_changes_and_unrelated(self):
        self.add_skills("requirements-clarifier", "workplace-writer", "test-first-developer")
        dev = self.device("dev-a", clients=("agents",))
        skills_dir = dev / "clients/agents/skills"
        req_src = self.source / CATALOG["requirements-clarifier"]["source"]
        writer_src = self.source / CATALOG["workplace-writer"]["source"]
        tfd_src = self.source / CATALOG["test-first-developer"]["source"]
        shutil.copytree(tfd_src, skills_dir / "test-first-developer")
        shutil.copytree(req_src, skills_dir / "grill")
        shutil.copytree(writer_src, skills_dir / "workplace-writer")
        local_writer = skills_dir / "workplace-writer"
        self.append(local_writer / "SKILL.md", "\nLOCAL-UNIQUE-NOTE\n")
        local_writer_bytes = (local_writer / "SKILL.md").read_bytes()
        team = skills_dir / "team-notes"
        team.mkdir()
        (team / "SKILL.md").write_text(
            "---\nname: team-notes\ndescription: Team private notes skill\n---\n\n# Team notes\n",
            encoding="utf-8",
        )
        (team / "note.txt").write_text("keep me\n", encoding="utf-8")

        args = [
            "connect", "--device", dev, "--source", self.source, "--client", "agents",
            "--global", "requirements-clarifier", "--global", "workplace-writer",
            "--global", "test-first-developer", "--mode", "copy",
        ]
        before = snapshot(dev)
        preview = self.cli_json(*args, expect=1)
        self.assertTrue(preview["preview"])
        self.assertEqual(snapshot(dev), before)
        self.assertTrue(any(
            c["skill"] == "workplace-writer" and c["reason"] in ("local_modified", "existing_modified")
            for c in preview["conflicts"]
        ))
        self.assertTrue(any(
            a["skill"] == "test-first-developer" and a["action"] in ("noop_duplicate", "noop")
            for a in preview["actions"]
        ))

        self.cli_json(*args, "--apply", expect=1)
        self.assertTrue((skills_dir / "requirements-clarifier/SKILL.md").is_file())
        self.assertFalse((skills_dir / "requirements-clarifier").is_symlink())
        self.assertEqual((skills_dir / "test-first-developer/SKILL.md").read_bytes(),
                         (tfd_src / "SKILL.md").read_bytes())
        self.assertEqual((local_writer / "SKILL.md").read_bytes(), local_writer_bytes)
        self.assertEqual((team / "note.txt").read_text(encoding="utf-8"), "keep me\n")

        synced = self.cli_json("sync", "--device", dev, "--source", self.source, "--apply", expect=1)
        self.assertTrue(synced["changed"])
        tfd_entry = skills_dir / "test-first-developer"
        self.assertTrue((tfd_entry / MARKER).is_file())
        self.assertEqual(SKILL_VERSION(tfd_entry)[1], SKILL_VERSION(tfd_src)[1])
        self.assertIn("replaced_duplicate",
                      {a["action"] for a in synced["actions"] if a["skill"] == "test-first-developer"})
        self.assertFalse((skills_dir / "grill").exists())
        self.assertTrue((skills_dir / "requirements-clarifier/SKILL.md").is_file())
        self.assertIn("removed_legacy",
                      {a["action"] for a in synced["actions"] if a["skill"] == "requirements-clarifier"})
        self.assertEqual((local_writer / "SKILL.md").read_bytes(), local_writer_bytes)
        self.assertFalse((local_writer / MARKER).exists())
        conflict = next(c for c in synced["conflicts"] if c["skill"] == "workplace-writer")
        self.assertEqual(conflict["reason"], "local_modified")
        self.assertIn("SKILL.md", conflict["diff"]["modified"])
        self.assertTrue(conflict["preserved"])
        self.assertEqual((team / "note.txt").read_text(encoding="utf-8"), "keep me\n")
        self.assertTrue(any(
            a["skill"] == "team-notes" and a["action"] == "unrelated" for a in synced["actions"]
        ))

        entries_after = snapshot(skills_dir)
        repeated = self.cli_json("sync", "--device", dev, "--source", self.source, "--apply", expect=1)
        self.assertFalse(any(
            a.get("writes") for a in repeated["actions"]
            if a["skill"] in ("test-first-developer", "requirements-clarifier")
        ))
        self.assertEqual(snapshot(skills_dir), entries_after)
        status = self.cli_json("status", "--device", dev, "--source", self.source, expect=1)
        self.assertEqual(status["state"], "attention")
        self.assertTrue(any(c["skill"] == "workplace-writer" for c in status["conflicts"]))

        self.append(writer_src / "SKILL.md", "\nLOCAL-UNIQUE-NOTE\n")
        resolved = self.cli_json("sync", "--device", dev, "--source", self.source, "--apply", expect=0)
        self.assertTrue((local_writer / MARKER).is_file())
        self.assertIn("LOCAL-UNIQUE-NOTE", (local_writer / "SKILL.md").read_text(encoding="utf-8"))
        self.assertEqual(SKILL_VERSION(local_writer)[1], SKILL_VERSION(writer_src)[1])
        self.assertIn("replaced_duplicate",
                      {a["action"] for a in resolved["actions"] if a["skill"] == "workplace-writer"})
        after_resolved = snapshot(dev)
        final = self.cli_json("sync", "--device", dev, "--source", self.source, "--apply", expect=0)
        self.assertFalse(final["changed"])
        self.assertEqual(snapshot(dev), after_resolved)

    def test_failures_keep_previous_version_and_resume_completes(self):
        self.add_skills("workplace-writer", "requirements-clarifier")
        dev = self.device("dev-a", clients=("agents",))
        self.cli_json(
            "connect", "--device", dev, "--source", self.source, "--client", "agents",
            "--global", "workplace-writer", "--global", "requirements-clarifier",
            "--mode", "copy", "--apply", expect=0,
        )
        source_dir = self.source / CATALOG["workplace-writer"]["source"]
        entry = dev / "clients/agents/skills/workplace-writer"
        other = dev / "clients/agents/skills/requirements-clarifier"
        v0 = SKILL_VERSION(source_dir)[1]
        self.cli_json("sync", "--device", dev, "--source", self.source, "--apply", expect=0)

        self.append(source_dir / "SKILL.md", "\nINTERRUPT-V1\n")
        v1 = SKILL_VERSION(source_dir)[1]
        failed = self.cli_json(
            "sync", "--device", dev, "--source", self.source, "--apply",
            "--fault", "interrupted", expect=1,
        )
        self.assertEqual(SKILL_VERSION(entry)[1], v0)
        failure = failed["failures"][0]
        self.assertEqual(failure["reason"], "interrupted")
        self.assertEqual(failure["skill"], "workplace-writer")
        self.assertEqual(failure["last_success_version"], v0)
        op1 = failed["operation_id"]
        self.assertIn("INTERRUPT-V1", (source_dir / "SKILL.md").read_text(encoding="utf-8"))
        self.assertNotIn("INTERRUPT-V1", (entry / "SKILL.md").read_text(encoding="utf-8"))
        loaded = self.cli_json(
            "load", "--device", dev, "--source", self.source, "--client", "agents",
            "--skill", "requirements-clarifier", expect=0,
        )
        self.assertEqual(loaded["state"], "effective")
        recorded = self.cli_json(
            "status", "--device", dev, "--source", self.source,
            "--operation-id", op1, expect=0,
        )
        self.assertIn(recorded["operation"]["status"], ("failed", "partial"))
        retried = self.cli_json(
            "sync", "--device", dev, "--source", self.source, "--apply", "--resume", expect=0,
        )
        self.assertEqual(retried["operation_id"], op1)
        self.assertGreaterEqual(retried["operation"]["attempts"], 2)
        self.assertEqual(SKILL_VERSION(entry)[1], v1)
        staging = dev / ".skills-cli/staging"
        self.assertEqual(list(staging.glob("*")) if staging.exists() else [], [])

        self.append(source_dir / "SKILL.md", "\nFINGERPRINT-V2\n")
        v2 = SKILL_VERSION(source_dir)[1]
        failed2 = self.cli_json(
            "sync", "--device", dev, "--source", self.source, "--apply",
            "--fault", "fingerprint", expect=1,
        )
        self.assertEqual(failed2["failures"][0]["reason"], "fingerprint_error")
        self.assertEqual(SKILL_VERSION(entry)[1], v1)
        op2 = failed2["operation_id"]
        retried2 = self.cli_json(
            "sync", "--device", dev, "--source", self.source, "--apply", "--resume", expect=0,
        )
        self.assertEqual(retried2["operation_id"], op2)
        self.assertEqual(SKILL_VERSION(entry)[1], v2)

        self.append(source_dir / "SKILL.md", "\nBROKEN-V3\n[missing](references/does-not-exist.md)\n")
        failed3 = self.cli_json(
            "sync", "--device", dev, "--source", self.source, "--apply", expect=1,
        )
        failure3 = failed3["failures"][0]
        self.assertEqual(failure3["reason"], "broken_reference")
        self.assertIn("references/does-not-exist.md", " ".join(failure3["details"]["links"]))
        self.assertEqual(SKILL_VERSION(entry)[1], v2)
        op3 = failed3["operation_id"]
        self.assertEqual(self.cli_json(
            "load", "--device", dev, "--source", self.source, "--client", "agents",
            "--skill", "requirements-clarifier", expect=0,
        )["state"], "effective")
        text = (source_dir / "SKILL.md").read_text(encoding="utf-8").replace(
            "[missing](references/does-not-exist.md)\n", ""
        )
        (source_dir / "SKILL.md").write_text(text, encoding="utf-8")
        v3 = SKILL_VERSION(source_dir)[1]
        self.assertNotEqual(v2, v3)
        retried3 = self.cli_json(
            "sync", "--device", dev, "--source", self.source, "--apply", "--resume", expect=0,
        )
        self.assertEqual(retried3["operation_id"], op3)
        self.assertEqual(SKILL_VERSION(entry)[1], v3)
        self.assertEqual(SKILL_VERSION(other)[1],
                         SKILL_VERSION(self.source / CATALOG["requirements-clarifier"]["source"])[1])
        self.assertEqual(self.cli_json(
            "status", "--device", dev, "--source", self.source, expect=0,
        )["state"], "ok")

    def test_revoke_role_and_retire_skill_with_replacement(self):
        for role in ("personal", "engineering", "manual-git"):
            self.add_role(role)
        dev = self.device("dev-a", clients=("agents",))
        self.cli_json(
            "connect", "--device", dev, "--source", self.source, "--client", "agents",
            "--global", "requirements-clarifier",
            "--role", "personal", "--role", "engineering", "--role", "manual-git",
            "--mode", "copy", "--apply", expect=0,
        )
        source_req = self.source / CATALOG["requirements-clarifier"]["source"]
        req_version = SKILL_VERSION(source_req)[1]
        personal_before = snapshot(dev / "roles/personal/skills")
        manual_before = snapshot(dev / "roles/manual-git/skills")
        client_before = snapshot(dev / "clients/agents/skills")

        revoked = self.cli_json(
            "connect", "--device", dev, "--source", self.source,
            "--apply", "--revoke-role", "engineering", expect=0,
        )
        self.assertTrue(revoked["changed"])
        eng_dir = dev / "roles/engineering/skills"
        self.assertFalse(eng_dir.exists() and any(eng_dir.iterdir()))
        self.assertEqual(snapshot(dev / "roles/personal/skills"), personal_before)
        self.assertEqual(snapshot(dev / "roles/manual-git/skills"), manual_before)
        self.assertEqual(snapshot(dev / "clients/agents/skills"), client_before)
        self.assertEqual(SKILL_VERSION(source_req)[1], req_version)
        blocked = self.cli_json(
            "load", "--device", dev, "--source", self.source, "--client", "agents",
            "--role", "engineering", "--skill", "bug-diagnostician", expect=3,
        )
        self.assertEqual(blocked["reason"], "not_authorized")
        self.assertEqual(self.cli_json(
            "load", "--device", dev, "--source", self.source, "--client", "agents",
            "--role", "personal", "--skill", "requirements-clarifier", expect=0,
        )["state"], "effective")

        retired = self.cli_json(
            "connect", "--device", dev, "--source", self.source, "--apply",
            "--retire-skill", "requirements-clarifier", "--replacement", "workplace-writer",
            expect=0,
        )
        self.assertTrue(retired["changed"])
        self.assertFalse((dev / "clients/agents/skills/requirements-clarifier").exists())
        self.assertTrue((dev / "clients/agents/skills/workplace-writer/SKILL.md").is_file())
        self.assertFalse((dev / "roles/personal/skills/requirements-clarifier").exists())
        self.assertTrue((dev / "roles/personal/skills/workplace-writer/SKILL.md").is_file())
        self.assertEqual(snapshot(dev / "roles/manual-git/skills"), manual_before)
        self.assertEqual(SKILL_VERSION(source_req)[1], req_version)
        self.assertTrue((source_req / "SKILL.md").is_file())
        self.assertFalse((dev / "clients/agents/skills/grill").exists())
        old_load = self.cli_json(
            "load", "--device", dev, "--source", self.source, "--client", "agents",
            "--role", "personal", "--skill", "requirements-clarifier", expect=3,
        )
        self.assertEqual(old_load["reason"], "not_authorized")
        self.assertEqual(self.cli_json(
            "load", "--device", dev, "--source", self.source, "--client", "agents",
            "--role", "personal", "--skill", "workplace-writer", expect=0,
        )["state"], "effective")
        self.assertEqual(self.cli_json(
            "load", "--device", dev, "--source", self.source, "--client", "agents",
            "--role", "manual-git", "--skill", "fast-forward-synchronizer", "--explicit", expect=0,
        )["state"], "effective")

        before_fail = snapshot(dev)
        bad = self.cli_json(
            "connect", "--device", dev, "--source", self.source, "--apply",
            "--retire-skill", "workplace-writer", "--replacement", "does-not-exist", expect=2,
        )
        self.assertIn("error", bad)
        self.assertEqual(snapshot(dev), before_fail)

    def test_retirement_install_precedes_single_cleanup_and_failure_preserves_old(self):
        self.add_skills("requirements-clarifier", "workplace-writer")
        dev = self.device("dev-a", clients=("agents",))
        self.cli_json(
            "connect", "--device", dev, "--source", self.source,
            "--client", "agents", "--global", "requirements-clarifier",
            "--mode", "copy", "--apply", expect=0,
        )
        old_entry = dev / "clients/agents/skills/requirements-clarifier"
        old_before = snapshot(old_entry)
        writer_src = self.source / CATALOG["workplace-writer"]["source"]
        self.append(writer_src / "SKILL.md", "\n[missing](references/does-not-exist.md)\n")

        failed = self.cli_json(
            "connect", "--device", dev, "--source", self.source, "--apply",
            "--retire-skill", "requirements-clarifier", "--replacement", "workplace-writer",
            expect=1,
        )
        old_rel = "clients/agents/skills/requirements-clarifier"
        new_rel = "clients/agents/skills/workplace-writer"
        old_actions = [a for a in failed["actions"] if a["target"] == old_rel]
        self.assertEqual(len(old_actions), 1)
        self.assertEqual(old_actions[0]["action"], "remove_retired")
        self.assertFalse(old_actions[0]["applied"])
        self.assertTrue(old_actions[0].get("skipped"))
        self.assertTrue(old_actions[0].get("preserved"))
        self.assertEqual([f["reason"] for f in failed["failures"]], ["broken_reference"])
        self.assertEqual(snapshot(old_entry), old_before)
        self.assertFalse((dev / new_rel).exists())

        sync_failed = self.cli_json(
            "sync", "--device", dev, "--source", self.source, "--apply", expect=1,
        )
        sync_old_actions = [a for a in sync_failed["actions"] if a["target"] == old_rel]
        self.assertEqual(len(sync_old_actions), 1)
        self.assertEqual(sync_old_actions[0]["action"], "remove_retired")
        self.assertFalse(sync_old_actions[0]["applied"])
        self.assertTrue(sync_old_actions[0].get("preserved"))
        self.assertEqual([f["reason"] for f in sync_failed["failures"]], ["broken_reference"])
        self.assertEqual(snapshot(old_entry), old_before)

        text = writer_src.joinpath("SKILL.md").read_text(encoding="utf-8").replace(
            "[missing](references/does-not-exist.md)\n", ""
        )
        (writer_src / "SKILL.md").write_text(text, encoding="utf-8")
        resumed = self.cli_json(
            "sync", "--device", dev, "--source", self.source, "--apply", "--resume", expect=0,
        )
        install_idx = next(
            i for i, a in enumerate(resumed["actions"])
            if a["target"] == new_rel and a["action"] == "install"
        )
        old_indices = [
            i for i, a in enumerate(resumed["actions"]) if a["target"] == old_rel
        ]
        self.assertEqual(len(old_indices), 1)
        self.assertLess(install_idx, old_indices[0])
        self.assertEqual(resumed["actions"][old_indices[0]]["action"], "remove_retired")
        self.assertTrue(resumed["actions"][old_indices[0]]["applied"])
        self.assertFalse(old_entry.exists())
        self.assertTrue((dev / new_rel / "SKILL.md").is_file())

        dev2 = self.device("dev-b", clients=("agents",))
        self.cli_json(
            "connect", "--device", dev2, "--source", self.source,
            "--client", "agents", "--global", "requirements-clarifier",
            "--mode", "copy", "--apply", expect=0,
        )
        retired = self.cli_json(
            "connect", "--device", dev2, "--source", self.source, "--apply",
            "--retire-skill", "requirements-clarifier", "--replacement", "workplace-writer",
            expect=0,
        )
        old_indices = [i for i, a in enumerate(retired["actions"]) if a["target"] == old_rel]
        self.assertEqual(len(old_indices), 1)
        install_idx = next(
            i for i, a in enumerate(retired["actions"])
            if a["target"] == new_rel and a["action"] == "install"
        )
        self.assertLess(install_idx, old_indices[0])
        self.assertEqual(retired["actions"][old_indices[0]]["action"], "remove_retired")
        self.assertTrue(retired["actions"][old_indices[0]]["applied"])
        self.assertFalse((dev2 / old_rel).exists())
        self.assertTrue((dev2 / new_rel / "SKILL.md").is_file())

    def test_retirement_failure_repeated_connect_preserves_old_and_recovers(self):
        source = self.synthetic_source("retire-source")
        self.add_synthetic_skill(source, "alpha")
        beta_src = self.add_synthetic_skill(source, "beta")
        beta_md = beta_src / "SKILL.md"
        dev_a = self.device("retire-dev-a", clients=("agents",))
        self.cli_json(
            "connect", "--device", dev_a, "--source", source,
            "--client", "agents", "--global", "alpha",
            "--mode", "copy", "--apply", expect=0,
        )
        old_rel = "clients/agents/skills/alpha"
        new_rel = "clients/agents/skills/beta"
        old_entry = dev_a / old_rel
        old_before = snapshot(old_entry)
        self.append(beta_md, "\n[missing](references/does-not-exist.md)\n")

        def assert_preserved(payload):
            self.assertEqual(snapshot(old_entry), old_before)
            self.assertFalse(payload["ok"])
            old_actions = [a for a in payload["actions"] if a["target"] == old_rel]
            self.assertEqual(len(old_actions), 1)
            self.assertEqual(old_actions[0]["action"], "remove_retired")
            self.assertFalse(old_actions[0]["applied"])
            self.assertTrue(old_actions[0].get("skipped"))
            self.assertTrue(old_actions[0].get("preserved"))
            self.assertEqual([f["reason"] for f in payload["failures"]], ["broken_reference"])
            self.assertFalse((dev_a / new_rel).exists())

        retire_args = [
            "connect", "--device", dev_a, "--source", source,
            "--client", "agents", "--global", "alpha", "--mode", "copy", "--apply",
            "--retire-skill", "alpha", "--replacement", "beta",
        ]
        first_failed = self.cli_json(*retire_args, expect=1)
        assert_preserved(first_failed)

        dev_b = self.tmp / "retire-dev-b"
        shutil.copytree(dev_a, dev_b)
        repeated_retire = self.cli_json(*retire_args, expect=1)
        assert_preserved(repeated_retire)

        no_retire_dev_a = [
            "connect", "--device", dev_a, "--source", source,
            "--mode", "copy", "--apply",
        ]
        repeated_plain = self.cli_json(*no_retire_dev_a, expect=1)
        assert_preserved(repeated_plain)

        text = beta_md.read_text(encoding="utf-8").replace(
            "\n[missing](references/does-not-exist.md)\n", "\n"
        )
        beta_md.write_text(text, encoding="utf-8")

        recovered_plain = self.cli_json(*no_retire_dev_a, expect=0)
        install_idx = next(
            i for i, a in enumerate(recovered_plain["actions"])
            if a["target"] == new_rel and a["action"] == "install"
        )
        old_indices = [
            i for i, a in enumerate(recovered_plain["actions"])
            if a["target"] == old_rel
        ]
        self.assertEqual(len(old_indices), 1)
        self.assertLess(install_idx, old_indices[0])
        self.assertEqual(recovered_plain["actions"][old_indices[0]]["action"], "remove_retired")
        self.assertTrue(recovered_plain["actions"][old_indices[0]]["applied"])
        self.assertFalse(old_entry.exists())
        self.assertTrue((dev_a / new_rel / "SKILL.md").is_file())
        self.assertEqual(self.cli_json(
            "load", "--device", dev_a, "--source", source,
            "--client", "agents", "--skill", "beta", expect=0,
        )["state"], "effective")

        dev_b_retire_args = [
            "connect", "--device", dev_b, "--source", source,
            "--client", "agents", "--global", "alpha", "--mode", "copy", "--apply",
            "--retire-skill", "alpha", "--replacement", "beta",
        ]
        recovered_retire = self.cli_json(*dev_b_retire_args, expect=0)
        install_idx = next(
            i for i, a in enumerate(recovered_retire["actions"])
            if a["target"] == new_rel and a["action"] == "install"
        )
        old_indices = [
            i for i, a in enumerate(recovered_retire["actions"])
            if a["target"] == old_rel
        ]
        self.assertEqual(len(old_indices), 1)
        self.assertLess(install_idx, old_indices[0])
        self.assertEqual(recovered_retire["actions"][old_indices[0]]["action"], "remove_retired")
        self.assertTrue(recovered_retire["actions"][old_indices[0]]["applied"])
        self.assertFalse((dev_b / old_rel).exists())
        self.assertTrue((dev_b / new_rel / "SKILL.md").is_file())

    def test_main_filesystem_error_is_structured_json(self):
        source = self.synthetic_source("fs-error-source")
        self.add_synthetic_skill(source, "synthetic-fs")
        device_file = self.tmp / "device-file"
        device_file.write_text("blocked\n", encoding="utf-8")
        payload, proc = self.cli(
            "connect", "--device", device_file, "--source", source,
            "--client", "agents", "--global", "synthetic-fs",
            "--mode", "copy", "--apply", "--json", expect=1,
        )
        self.assertEqual(proc.stderr, "")
        self.assertNotIn("Traceback", proc.stderr)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["schema"], 1)
        self.assertEqual(payload["command"], "connect")
        self.assertEqual(payload["reason"], "filesystem_error")
        self.assertIn("filesystem operation failed", payload["error"])
        self.assertIn("message", payload["details"])
        self.assertEqual(device_file.read_text(encoding="utf-8"), "blocked\n")

    def test_staging_blocked_returns_structured_json_and_recovers(self):
        self.add_skills("workplace-writer")
        dev = self.device("dev-a", clients=("agents",))
        self.cli_json(
            "connect", "--device", dev, "--source", self.source,
            "--client", "agents", "--global", "workplace-writer",
            "--mode", "copy", "--apply", expect=0,
        )
        source_dir = self.source / CATALOG["workplace-writer"]["source"]
        entry = dev / "clients/agents/skills/workplace-writer"
        v0 = SKILL_VERSION(entry)[1]
        self.append(source_dir / "SKILL.md", "\nSTAGING-BLOCKED-V1\n")
        v1 = SKILL_VERSION(source_dir)[1]
        blocker = dev / ".skills-cli/staging"
        blocker.write_text("blocked\n", encoding="utf-8")
        failed_payload, failed_proc = self.cli(
            "sync", "--device", dev, "--source", self.source, "--apply", "--json",
            expect=1,
        )
        self.assertNotIn("Traceback", failed_proc.stderr)
        self.assertEqual(failed_proc.stderr, "")
        self.assertEqual(failed_payload["command"], "sync")
        self.assertFalse(failed_payload["ok"])
        self.assertTrue(any(
            f["reason"] == "install_failed" for f in failed_payload["failures"]
        ))
        self.assertEqual(SKILL_VERSION(entry)[1], v0)
        blocker.unlink()
        recovered = self.cli_json(
            "sync", "--device", dev, "--source", self.source, "--apply", "--resume", expect=0,
        )
        self.assertTrue(recovered["changed"])
        self.assertEqual(SKILL_VERSION(entry)[1], v1)

    def test_load_list_conflict_returns_exit_code_one(self):
        self.add_role("personal")
        dev = self.device("dev-a", clients=("agents",))
        self.cli_json(
            "connect", "--device", dev, "--source", self.source,
            "--client", "agents", "--global", "workplace-writer",
            "--role", "personal", "--mode", "copy", "--apply", expect=0,
        )
        self.append(
            dev / "clients/agents/skills/workplace-writer/SKILL.md",
            "\nLOCAL-CONFLICT\n",
        )
        listing = self.cli_json(
            "load", "--device", dev, "--source", self.source,
            "--client", "agents", "--role", "personal", expect=1,
        )
        self.assertEqual(listing["state"], "conflict")
        self.assertFalse(listing["ok"])
        single = self.cli_json(
            "load", "--device", dev, "--source", self.source,
            "--client", "agents", "--role", "personal",
            "--skill", "workplace-writer", expect=1,
        )
        self.assertEqual(single["state"], "conflict")

    def test_repeat_connect_after_sync_keeps_state_bytes(self):
        source = self.synthetic_source("state-source")
        skill_src = self.add_synthetic_skill(source, "synthetic-state")
        dev = self.device("dev-a", clients=("agents",))
        args = [
            "connect", "--device", dev, "--source", source,
            "--client", "agents", "--global", "synthetic-state", "--mode", "copy",
        ]
        self.cli_json(*args, "--apply", expect=0)
        self.append(skill_src / "SKILL.md", "\nSTATE-BYTE-V1\n")
        synced = self.cli_json(
            "sync", "--device", dev, "--source", source, "--apply", expect=0,
        )
        self.assertTrue(synced["changed"])
        before = snapshot(dev)
        state_before = (dev / ".skills-cli/state.json").read_bytes()
        again = self.cli_json(*args, "--apply", expect=0)
        self.assertFalse(again["changed"])
        self.assertIsNone(again["operation_id"])
        self.assertIsNone(again["operation"])
        self.assertTrue(all(
            a["action"] in ("noop", "noop_duplicate") for a in again["actions"]
        ))
        self.assertEqual((dev / ".skills-cli/state.json").read_bytes(), state_before)
        self.assertEqual(snapshot(dev), before)

    def test_fully_synthetic_skill_fixture_contract(self):
        synthetic_source = self.tmp / "synthetic-source"
        skill_dir = synthetic_source / "skills" / "quality" / "synthetic-contract"
        (skill_dir / "references").mkdir(parents=True)
        (synthetic_source / "scripts").mkdir(parents=True)
        (synthetic_source / "scripts/skill-names.tsv").write_text("", encoding="utf-8")
        (skill_dir / "references/guide.md").write_text("# Guide\n", encoding="utf-8")
        skill_md = skill_dir / "SKILL.md"
        skill_md.write_text(
            "---\nname: synthetic-contract\n"
            "description: Synthetic contract test skill\n"
            "---\n\n# Synthetic contract\n\n"
            "[guide](references/guide.md)\n",
            encoding="utf-8",
        )
        dev = self.tmp / "synthetic-device"
        (dev / "clients/agents/skills").mkdir(parents=True)
        result = self.cli_json(
            "connect", "--device", dev, "--source", synthetic_source,
            "--client", "agents", "--global", "synthetic-contract",
            "--mode", "copy", "--apply", expect=0,
        )
        entry = dev / "clients/agents/skills/synthetic-contract"
        self.assertTrue(result["changed"])
        self.assertEqual(
            sorted(p.name for p in (dev / "clients/agents/skills").iterdir()),
            ["synthetic-contract"],
        )
        self.assertTrue((entry / "references/guide.md").is_file())
        loaded = self.cli_json(
            "load", "--device", dev, "--source", synthetic_source,
            "--client", "agents", "--skill", "synthetic-contract", expect=0,
        )
        self.assertEqual(loaded["state"], "effective")
        self.assertEqual(SKILL_VERSION(entry)[1], SKILL_VERSION(skill_dir)[1])
        self.append(skill_md, "\nSynthetic update.\n")
        updated = self.cli_json(
            "sync", "--device", dev, "--source", synthetic_source,
            "--apply", expect=0,
        )
        self.assertTrue(updated["changed"])
        self.assertEqual(SKILL_VERSION(entry)[1], SKILL_VERSION(skill_dir)[1])
        self.assertIn(
            "Synthetic update.",
            (entry / "SKILL.md").read_text(encoding="utf-8"),
        )

    def test_clean_environment_help_status_and_single_run_loop(self):
        self.add_role("personal")
        fresh = self.tmp / "fresh-device"
        help_out, proc = self.cli("--help", json_output=False)
        self.assertEqual(proc.returncode, 0)
        for command in ("connect", "sync", "status", "load", "run"):
            self.assertIn(command, help_out)

        status = self.cli_json("status", "--device", fresh, "--source", self.source, expect=0)
        self.assertEqual(status["state"], "not_connected")
        self.assertFalse(status["connected"])
        self.assertEqual(status["skills"], [])
        self.assertFalse(fresh.exists())

        preview = self.cli_json(
            "connect", "--device", fresh, "--source", self.source,
            "--client", "agents", "--global", "workplace-writer", "--mode", "copy", expect=0,
        )
        self.assertEqual(preview["state"], "preview")
        self.assertFalse(fresh.exists())
        missing = self.cli_json("sync", "--device", fresh, "--source", self.source, expect=2)
        self.assertEqual(missing["reason"], "not_connected")
        bad = self.cli_json(
            "connect", "--device", fresh, "--source", self.source, "--client", "nope", expect=2,
        )
        self.assertIn("error", bad)
        self.assertFalse(fresh.exists())

        self.device("fresh-device", clients=("agents", "claude"), projects=("alpha",))
        self.write_private(fresh, "alpha", "alpha-helper")
        run_args = [
            "run", "--device", fresh, "--source", self.source,
            "--client", "agents", "--client", "claude",
            "--role", "personal", "--project", "alpha",
            "--global", "requirements-clarifier", "--mode", "copy",
        ]
        first = self.cli_json(*run_args, expect=0)
        self.assertEqual(first["command"], "run")
        for stage in ("connect", "sync", "status"):
            self.assertIn(stage, first["stages"])
        self.assertTrue(first["stages"]["connect"]["changed"])
        self.assertEqual(first["stages"]["status"]["state"], "ok")
        self.assertTrue(any(row["name"] == "alpha-helper" for row in first["stages"]["status"]["skills"]))
        correlation = first["correlation_id"]
        self.assertTrue(correlation)
        operations = first["stages"]["status"]["operations"]
        self.assertTrue(any(op.get("correlation_id") == correlation for op in operations))
        sync_op_id = first["stages"]["sync"]["operation_id"]
        self.assertTrue(sync_op_id)
        op_view = self.cli_json(
            "status", "--device", fresh, "--source", self.source,
            "--operation-id", sync_op_id, expect=0,
        )
        self.assertEqual(op_view["operation"]["id"], sync_op_id)
        self.assertEqual(op_view["operation"]["status"], "succeeded")
        missing_op = self.cli_json(
            "status", "--device", fresh, "--source", self.source,
            "--operation-id", "op-missing", expect=2,
        )
        self.assertEqual(missing_op["reason"], "operation_not_found")

        after_first = snapshot(fresh)
        second = self.cli_json(*run_args, expect=0)
        self.assertFalse(second["stages"]["connect"]["changed"])
        self.assertFalse(second["stages"]["sync"]["changed"])
        self.assertEqual(second["stages"]["status"]["state"], "ok")
        self.assertEqual(snapshot(fresh), after_first)

        human, _ = self.cli("status", "--device", fresh, "--source", self.source, json_output=False)
        self.assertIn("state:", human)
        self.assertIn("device:", human)

    def test_auto_mode_selects_supported_entry_mode(self):
        self.add_skills("workplace-writer")
        dev = self.device("dev-a", clients=("agents",))
        data = self.cli_json(
            "connect", "--device", dev, "--source", self.source, "--client", "agents",
            "--global", "workplace-writer", "--mode", "auto", "--apply", expect=0,
        )
        entry = dev / "clients/agents/skills/workplace-writer"
        source_dir = self.source / CATALOG["workplace-writer"]["source"]
        self.assertIn(data["effective_mode"], ("symlink", "copy"))
        if entry.is_symlink():
            self.assertEqual(data["effective_mode"], "symlink")
            self.assertEqual(entry.resolve(), source_dir.resolve())
        else:
            self.assertEqual(data["effective_mode"], "copy")
            self.assertTrue((entry / MARKER).is_file())
        self.assertEqual(SKILL_VERSION(entry)[1], SKILL_VERSION(source_dir)[1])

    def test_norm_path_normalizes_windows_extended_prefixes(self):
        self.assertEqual(
            skills_cli.strip_windows_extended_prefix(r"\\?\C:\Temp\Skills\Alpha"),
            r"C:\Temp\Skills\Alpha",
        )
        self.assertEqual(
            skills_cli.strip_windows_extended_prefix(r"\\?\UNC\server\share\Skills\Alpha"),
            r"\\server\share\Skills\Alpha",
        )
        self.assertEqual(
            skills_cli.strip_windows_extended_prefix("/tmp/skills/alpha"),
            "/tmp/skills/alpha",
        )
        if os.name == "nt":
            self.assertEqual(
                skills_cli.norm_path(r"\\?\C:\Temp\Skills\Alpha"),
                skills_cli.norm_path(r"C:\Temp\Skills\Alpha"),
            )
            self.assertEqual(
                skills_cli.norm_path(r"\\?\UNC\server\share\Skills\Alpha"),
                skills_cli.norm_path(r"\\server\share\Skills\Alpha"),
            )
            self.assertEqual(
                skills_cli.norm_path(r"\\?\C:\Temp\Skills\Alpha"),
                skills_cli.norm_path(r"c:\temp\skills\alpha"),
            )

    def test_link_entry_is_recognized_as_managed_symlink(self):
        self.add_skills("workplace-writer")
        dev = self.device("dev-link", clients=("agents",))
        entry = dev / "clients/agents/skills/workplace-writer"
        source_dir = self.source / CATALOG["workplace-writer"]["source"]
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(source_dir), str(entry))
        else:
            os.symlink(str(source_dir), str(entry), target_is_directory=True)
        self.addCleanup(skills_cli.remove_entry, entry)
        version = SKILL_VERSION(source_dir)[1]
        status_name, info = skills_cli.entry_status(
            dev,
            entry,
            "clients/agents/skills/workplace-writer",
            "workplace-writer",
            {"abs": str(source_dir), "version": version},
            None,
        )
        self.assertEqual(status_name, "symlink_current", info)
        if os.name == "nt":
            self.assertFalse(str(skills_cli.read_link_target(entry)).startswith("\\\\?\\"))
        self.assertEqual(skills_cli.managed_entry_kind(entry, self.source), "symlink")
        skills_cli.remove_entry(entry)
        self.assertFalse(entry.exists() or os.path.lexists(str(entry)))
        self.assertTrue(source_dir.is_dir())

    def add_pmo_source(self):
        """Synthetic source: two PMO-only skills (by name and by group) next to one shared skill."""
        self.add_skills("workplace-writer")
        for group, name in (
            ("engineering", "project-portfolio-coordinator"),
            ("pmo", "pmo-risk-register"),
        ):
            skill_dir = self.source / "skills" / group / name
            skill_dir.mkdir(parents=True, exist_ok=True)
            (skill_dir / "SKILL.md").write_text(
                f"---\nname: {name}\ndescription: Synthetic PMO skill {name}\n---\n\n# {name}\n",
                encoding="utf-8",
            )
        return self.source

    def assert_refused_without_writes(self, before, dev, *args, code, reason):
        payload = self.cli_json(*args, expect=code)
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["reason"], reason, payload)
        self.assertEqual(snapshot(dev), before)

    def test_pmo_role_and_pmo_skills_are_refused_before_any_write(self):
        self.add_pmo_source()
        dev = self.device("dev-pmo", clients=("agents",), projects=("alpha",))
        before = snapshot(dev)
        base = ["connect", "--device", dev, "--source", self.source, "--client", "agents"]
        self.assert_refused_without_writes(
            before, dev, *base, "--role", "pmo", code=2, reason="invalid_role")
        for extra in (
            ["--global", "project-portfolio-coordinator"],
            ["--global", "workplace-writer", "--global", "project-portfolio-coordinator"],
            ["--global", "pmo-risk-register"],
            ["--project", "alpha", "--project-skill", "pmo-risk-register"],
            ["--global", "requirements-clarifier", "--retire-skill", "workplace-writer",
             "--replacement", "project-portfolio-coordinator"],
        ):
            with self.subTest(extra=extra):
                self.assert_refused_without_writes(
                    before, dev, *(base + extra + ["--mode", "copy", "--apply"]),
                    code=2, reason="pmo_restricted")
        self.assert_refused_without_writes(
            before, dev, *(base + ["--global", "project-portfolio-coordinator"]),
            code=2, reason="pmo_restricted")
        run = self.cli_json(
            "run", "--device", dev, "--source", self.source, "--client", "agents",
            "--global", "project-portfolio-coordinator", "--mode", "copy", expect=2)
        self.assertEqual(run["reason"], "pmo_restricted")
        self.assertEqual(snapshot(dev), before)

        # Shared skills keep working; PMO entries never appear as actions.
        applied = self.cli_json(
            *(base + ["--global", "workplace-writer", "--mode", "copy", "--apply"]), expect=0)
        self.assertEqual(
            [a["skill"] for a in applied["actions"] if a["action"] == "install"],
            ["workplace-writer"])
        self.assertTrue((dev / "clients/agents/skills/workplace-writer/SKILL.md").is_file())
        for scope in ("clients", "roles", "projects"):
            self.assertFalse(list((dev / scope).rglob("project-portfolio-coordinator")))
            self.assertFalse(list((dev / scope).rglob("pmo-risk-register")))

    def test_old_state_naming_pmo_skill_fails_closed_for_sync_run_and_load(self):
        self.add_pmo_source()
        dev = self.device("dev-pmo-old", clients=("agents",), projects=("alpha",))
        connect = [
            "connect", "--device", dev, "--source", self.source, "--client", "agents",
            "--global", "workplace-writer", "--mode", "copy", "--apply",
        ]
        self.cli_json(*connect, expect=0)
        state_file = dev / ".skills-cli/state.json"
        state = json.loads(state_file.read_text(encoding="utf-8"))
        pmo_rel = "roles/pmo/skills/project-portfolio-coordinator"
        state["assignments"]["targets"]["roles/pmo/skills"] = {
            "scope": "role", "name": "pmo",
            "skills": ["project-portfolio-coordinator", "pmo-risk-register"],
        }
        state["installed"][pmo_rel] = {
            "skill": "project-portfolio-coordinator", "mode": "symlink",
            "source": str(self.source / "skills/engineering/project-portfolio-coordinator"),
            "version": "0" * 64,
        }
        state_file.write_text(json.dumps(state), encoding="utf-8")
        pmo_entry = dev / pmo_rel
        pmo_entry.parent.mkdir(parents=True)
        os.symlink(
            str(self.source / "skills/engineering/project-portfolio-coordinator"),
            str(pmo_entry), target_is_directory=True)
        self.addCleanup(skills_cli.remove_entry, pmo_entry)
        # A pending update for the shared skill must not be applied either.
        self.append(
            self.source / "skills/writing/workplace-writer/SKILL.md", "\nupdated body\n")
        before = snapshot(dev)
        for command in (
            ["sync", "--device", dev, "--source", self.source, "--apply"],
            ["sync", "--device", dev, "--source", self.source],
            ["sync", "--device", dev, "--source", self.source, "--apply", "--resume"],
            ["run", "--device", dev, "--source", self.source, "--client", "agents",
             "--global", "workplace-writer", "--mode", "copy"],
            ["connect", "--device", dev, "--source", self.source, "--client", "agents",
             "--global", "workplace-writer", "--mode", "copy"],
        ):
            with self.subTest(command=command[0], flags=command[3:]):
                self.assert_refused_without_writes(
                    before, dev, *command, code=1, reason="pmo_restricted")
        self.assertEqual(
            json.loads(state_file.read_text(encoding="utf-8")), state)
        self.assertFalse(list(dev.rglob(".skills-cli-backup-*")))
        self.assertFalse((dev / ".skills-cli/staging").exists())

        load = ["load", "--device", dev, "--source", self.source, "--client", "agents"]
        blocked = self.cli_json(*load, "--skill", "project-portfolio-coordinator", expect=3)
        self.assertEqual(blocked["reason"], "pmo_restricted")
        self.assertEqual(blocked["state"], "blocked")
        listing = self.cli_json(*load, "--role", "pmo", expect=1)
        self.assertEqual(listing["state"], "conflict")
        self.assertEqual(
            [(row["name"], row["state"]) for row in listing["visible"]],
            [("project-portfolio-coordinator", "restricted"), ("workplace-writer", "effective")])
        self.assertEqual(snapshot(dev), before)

    def test_pmo_entry_on_device_is_blocked_for_load_and_session_snapshot(self):
        self.add_pmo_source()
        dev = self.device("dev-pmo-load", clients=("agents",))
        self.cli_json(
            "connect", "--device", dev, "--source", self.source, "--client", "agents",
            "--global", "workplace-writer", "--mode", "copy", "--apply", expect=0)
        entry = dev / "clients/agents/skills/pmo-risk-register"
        os.symlink(str(self.source / "skills/pmo/pmo-risk-register"), str(entry))
        self.addCleanup(skills_cli.remove_entry, entry)
        before = snapshot(dev)
        load = ["load", "--device", dev, "--source", self.source, "--client", "agents"]
        blocked = self.cli_json(*load, "--skill", "pmo-risk-register", "--explicit", expect=3)
        self.assertEqual(blocked["reason"], "pmo_restricted")
        opened = self.cli_json(*load, "--open-session", "s1", expect=1)
        self.assertEqual(opened["session_opened"], True)
        self.assertEqual(
            sorted(row["state"] for row in opened["visible"]), ["effective", "restricted"])
        session = json.loads(
            (dev / ".skills-cli/state.json").read_text(encoding="utf-8"))["sessions"]["s1"]
        self.assertEqual(list(session["skills"]), ["workplace-writer"])
        self.assertEqual(
            [(row["name"], row["state"]) for row in opened["visible"] if row["state"] != "effective"],
            [("pmo-risk-register", "restricted")])
        after_without_state = {k: v for k, v in snapshot(dev).items() if ".skills-cli" not in k}
        self.assertEqual(
            {k: v for k, v in before.items() if ".skills-cli" not in k}, after_without_state)
        self.assertTrue(entry.is_symlink())

    def test_symlink_status_uses_physical_source_path_on_alias_prefix(self):
        # /var -> /private/var on macOS: an unresolved prefix must not look foreign.
        self.add_skills("workplace-writer")
        dev = self.device("dev-alias", clients=("agents",))
        source_dir = self.source / CATALOG["workplace-writer"]["source"]
        real_tmp = self.tmp.resolve()
        aliased = Path(os.path.abspath(str(self.tmp)))  # spelling given by tempfile
        entry = dev / "clients/agents/skills/workplace-writer"
        os.symlink(str(source_dir), str(entry), target_is_directory=True)
        self.addCleanup(skills_cli.remove_entry, entry)
        foreign = self.tmp / "foreign"
        shutil.copytree(source_dir, foreign)
        version = SKILL_VERSION(source_dir)[1]
        for label, abs_path in (("resolved", str(real_tmp / source_dir.relative_to(self.tmp))),
                                ("unresolved", str(aliased / source_dir.relative_to(self.tmp)))):
            with self.subTest(label=label):
                status_name, info = skills_cli.entry_status(
                    dev, entry, "clients/agents/skills/workplace-writer", "workplace-writer",
                    {"abs": abs_path, "version": version}, None)
                self.assertEqual(status_name, "symlink_current", info)
        status_name, info = skills_cli.entry_status(
            dev, entry, "clients/agents/skills/workplace-writer", "workplace-writer",
            {"abs": str(foreign), "version": version}, None)
        self.assertEqual(status_name, "foreign_source", info)

    def managed_copy(self, source_dir, dest):
        shutil.copytree(source_dir, dest)
        (dest / MARKER).write_text(str(source_dir) + "\n", encoding="utf-8")
        return dest

    def pmo_entries(self, dev):
        """Link and managed copy, reserved name and group name, in a role and a client."""
        ppc = self.source / "skills/engineering/project-portfolio-coordinator"
        risk = self.source / "skills/pmo/pmo-risk-register"
        made = [
            os.symlink(str(ppc), str(dev / "roles/personal/skills/project-portfolio-coordinator")),
            os.symlink(str(risk), str(dev / "clients/agents/skills/pmo-risk-register")),
            self.managed_copy(ppc, dev / "clients/agents/skills/project-portfolio-coordinator"),
            self.managed_copy(risk, dev / "roles/personal/skills/pmo-risk-register"),
        ]
        return made

    def test_link_target_dotdot_through_symlink_dir_is_foreign(self):
        # Lexical folding of hop/.. hides that hop is a symlink out of the source.
        self.add_skills("workplace-writer")
        rel = Path(CATALOG["workplace-writer"]["source"])
        outside = self.tmp / "outside"
        shutil.copytree(self.source / rel, outside / rel)
        (outside / "hop-target").mkdir()
        # hop/.. really lands in outside/, so hop/../skills/... is the outside copy.
        os.symlink(str(outside / "hop-target"), str(self.source / "hop"))
        dev = self.device("dev-dotdot", clients=("agents",))
        entry = dev / "clients/agents/skills/workplace-writer"
        os.symlink(str(self.source / "hop" / ".." / rel), str(entry), target_is_directory=True)
        self.addCleanup(skills_cli.remove_entry, entry)
        self.assertTrue(entry.is_dir())
        source_entry = {"abs": str(self.source / rel), "version": SKILL_VERSION(self.source / rel)[1]}
        status_name, info = skills_cli.entry_status(
            dev, entry, "clients/agents/skills/workplace-writer", "workplace-writer", source_entry, None)
        self.assertEqual(status_name, "foreign_source", info)
        self.assertIsNone(skills_cli.managed_entry_kind(entry, self.source))
        self.assertTrue(skills_cli.same_path(self.source / rel, self.source / rel))
        before = snapshot(dev)
        preview = self.cli_json(
            "connect", "--device", dev, "--source", self.source, "--client", "agents",
            "--global", "workplace-writer", "--mode", "copy", expect=1)
        self.assertEqual([c["reason"] for c in preview["conflicts"]], ["foreign_source"])
        applied = self.cli_json(
            "connect", "--device", dev, "--source", self.source, "--client", "agents",
            "--global", "workplace-writer", "--mode", "copy", "--apply", expect=1)
        self.assertFalse(applied["changed"])
        # Only the operation record may differ; the foreign link itself is kept.
        self.assertEqual(
            {k: v for k, v in snapshot(dev).items() if ".skills-cli" not in k},
            {k: v for k, v in before.items() if ".skills-cli" not in k})

    def test_retire_revoke_and_old_retirement_never_remove_pmo_entries(self):
        self.add_pmo_source()
        self.add_skills("requirements-clarifier")
        dev = self.device("dev-pmo-retire", clients=("agents",))
        (dev / "roles/personal/skills").mkdir(parents=True)
        base = ["connect", "--device", dev, "--source", self.source]
        self.cli_json(
            *(base + ["--client", "agents", "--role", "personal", "--global", "workplace-writer",
                      "--mode", "copy", "--apply"]), expect=0)
        self.pmo_entries(dev)
        before = snapshot(dev)
        for extra, code in (
            (["--revoke-role", "personal", "--apply"], 1),
            (["--revoke-role", "personal"], 1),
            (["--retire-skill", "workplace-writer", "--replacement", "project-portfolio-coordinator"], 2),
            (["--retire-skill", "project-portfolio-coordinator", "--replacement", "workplace-writer",
              "--client", "agents", "--apply"], 2),
        ):
            with self.subTest(extra=extra):
                self.assert_refused_without_writes(
                    before, dev, *(base + extra), code=code, reason="pmo_restricted")
        state_file = dev / ".skills-cli/state.json"
        state = json.loads(state_file.read_text(encoding="utf-8"))
        state["retired"] = {"project-portfolio-coordinator": "workplace-writer"}
        state["installed"]["roles/personal/skills/project-portfolio-coordinator"] = {
            "skill": "project-portfolio-coordinator", "mode": "symlink",
            "source": str(self.source / "skills/engineering/project-portfolio-coordinator"),
            "version": "0" * 64,
        }
        state["assignments"]["targets"]["roles/pmo/skills"] = {
            "scope": "role", "name": "pmo", "skills": ["project-portfolio-coordinator"]}
        state_file.write_text(json.dumps(state), encoding="utf-8")
        self.append(self.source / "skills/writing/workplace-writer/SKILL.md", "\npending update\n")
        before = snapshot(dev)
        for command in (
            ["sync", "--device", dev, "--source", self.source, "--apply"],
            ["sync", "--device", dev, "--source", self.source, "--apply", "--resume"],
            ["sync", "--device", dev, "--source", self.source, "--offline"],
            ["run", "--device", dev, "--source", self.source, "--resume"],
        ):
            with self.subTest(command=command[:1], flags=[a for a in command[3:] if isinstance(a, str) and a.startswith("--")]):
                self.assert_refused_without_writes(
                    before, dev, *command, code=1, reason="pmo_restricted")
        self.assert_refused_without_writes(
            before, dev, "connect", "--device", dev, "--source", self.source, "--client", "agents",
            "--retire-skill", "project-portfolio-coordinator", "--replacement", "workplace-writer",
            "--apply", code=2, reason="pmo_restricted")
        self.assertEqual(json.loads(state_file.read_text(encoding="utf-8")), state)
        for name in ("clients/agents/skills/project-portfolio-coordinator",
                     "clients/agents/skills/pmo-risk-register",
                     "roles/personal/skills/project-portfolio-coordinator",
                     "roles/personal/skills/pmo-risk-register"):
            self.assertTrue((dev / name).exists(), name)

    def test_pmo_only_in_saved_assignments_blocks_reconnect_before_replacing_them(self):
        self.add_pmo_source()
        dev = self.device("dev-pmo-assign", clients=("agents",))
        connect = ["connect", "--device", dev, "--source", self.source, "--client", "agents",
                   "--global", "workplace-writer", "--mode", "copy"]
        self.cli_json(*connect, "--apply", expect=0)
        state_file = dev / ".skills-cli/state.json"
        state = json.loads(state_file.read_text(encoding="utf-8"))
        state["assignments"]["targets"]["roles/pmo/skills"] = {
            "scope": "role", "name": "pmo", "skills": ["project-portfolio-coordinator"]}
        state["assignments"]["targets"]["projects/alpha/skills"] = {
            "scope": "project", "name": "alpha", "skills": ["pmo-risk-register"]}
        state_file.write_text(json.dumps(state), encoding="utf-8")
        before = snapshot(dev)
        for extra in (["--apply"], [], ["--revoke-role", "personal", "--apply"],
                      ["--retire-skill", "workplace-writer", "--replacement", "requirements-clarifier", "--apply"]):
            with self.subTest(extra=extra):
                self.assert_refused_without_writes(
                    before, dev, *(connect + extra), code=1, reason="pmo_restricted")
        run = self.cli_json("run", "--device", dev, "--source", self.source, "--client", "agents",
                            "--mode", "copy", expect=1)
        self.assertEqual(run["reason"], "pmo_restricted")
        self.assertEqual(json.loads(state_file.read_text(encoding="utf-8")), state)

    def test_pmo_is_still_refused_when_its_source_directory_is_gone(self):
        self.add_pmo_source()
        dev = self.device("dev-pmo-gone", clients=("agents",))
        self.cli_json(
            "connect", "--device", dev, "--source", self.source, "--client", "agents",
            "--global", "workplace-writer", "--mode", "copy", "--apply", expect=0)
        shutil.rmtree(self.source / "skills/pmo")
        shutil.rmtree(self.source / "skills/engineering/project-portfolio-coordinator")
        state_file = dev / ".skills-cli/state.json"
        state = json.loads(state_file.read_text(encoding="utf-8"))
        risk_source = self.tmp / "retired-source/skills/pmo/pmo-risk-register"
        risk_source.mkdir(parents=True)
        (risk_source / "SKILL.md").write_text(
            "---\nname: pmo-risk-register\ndescription: gone\n---\n", encoding="utf-8")
        entry = self.managed_copy(risk_source, dev / "roles/pmo/skills/pmo-risk-register")
        state["assignments"]["targets"]["roles/pmo/skills"] = {
            "scope": "role", "name": "pmo", "skills": ["pmo-risk-register"]}
        state["installed"]["roles/pmo/skills/pmo-risk-register"] = {
            "skill": "pmo-risk-register", "mode": "copy", "source": str(risk_source), "version": "0" * 64}
        state_file.write_text(json.dumps(state), encoding="utf-8")
        self.append(self.source / "skills/writing/workplace-writer/SKILL.md", "\npending update\n")
        before = snapshot(dev)
        self.assertNotIn("pmo-risk-register", skills_cli.load_source_catalog(self.source)[0])
        for command in (
            ["sync", "--device", dev, "--source", self.source, "--apply"],
            ["sync", "--device", dev, "--source", self.source, "--apply", "--resume"],
            ["connect", "--device", dev, "--source", self.source, "--client", "agents",
             "--global", "workplace-writer", "--mode", "copy", "--apply"],
        ):
            with self.subTest(command=command[0], flags=[a for a in command[3:] if isinstance(a, str) and a.startswith("--")]):
                self.assert_refused_without_writes(
                    before, dev, *command, code=1, reason="pmo_restricted")
        self.assertTrue(entry.is_dir())
        self.assertEqual(json.loads(state_file.read_text(encoding="utf-8")), state)
        load = ["load", "--device", dev, "--source", self.source, "--client", "agents", "--role", "pmo"]
        for extra in (["--skill", "pmo-risk-register"], ["--skill", "pmo-risk-register", "--explicit"],
                      ["--skill", "pmo-risk-register", "--open-session", "s9"],
                      ["--skill", "project-portfolio-coordinator", "--open-session", "s9"]):
            with self.subTest(extra=extra):
                blocked = self.cli_json(*load, *extra, expect=3)
                self.assertEqual(blocked["reason"], "pmo_restricted")
                self.assertEqual(blocked["state"], "blocked")
                self.assertFalse(blocked["verified"])
                self.assertEqual(state_file.read_text(encoding="utf-8"), json.dumps(state))
        listing = self.cli_json(*load, expect=1)
        self.assertEqual(dict((r["name"], r["state"]) for r in listing["visible"])["pmo-risk-register"],
                         "restricted")
        self.assertFalse(listing["ok"])

    def test_refused_load_does_not_record_a_session(self):
        self.add_pmo_source()
        dev = self.device("dev-pmo-session", clients=("agents",))
        self.cli_json(
            "connect", "--device", dev, "--source", self.source, "--client", "agents",
            "--global", "workplace-writer", "--mode", "copy", "--apply", expect=0)
        state_file = dev / ".skills-cli/state.json"
        before = state_file.read_text(encoding="utf-8")
        load = ["load", "--device", dev, "--source", self.source, "--client", "agents"]
        self.assertEqual(self.cli_json(*load, "--skill", "project-portfolio-coordinator",
                                       "--open-session", "s1", expect=3)["reason"], "pmo_restricted")
        self.assertIn(self.cli_json(*load, "--skill", "requirements-clarifier",
                                    "--open-session", "s1", expect=3)["reason"],
                      ("not_authorized", "unknown_skill"))
        self.assertEqual(state_file.read_text(encoding="utf-8"), before)
        opened = self.cli_json(*load, "--open-session", "s1", expect=0)
        self.assertTrue(opened["session_opened"])
        self.assertIn("s1", json.loads(state_file.read_text(encoding="utf-8"))["sessions"])

    def test_symlinked_source_alias_is_not_a_distributable_source(self):
        self.add_pmo_source()
        outside = self.tmp / "outside-skill"
        shutil.copytree(self.source / "skills/pmo/pmo-risk-register", outside)
        os.symlink("../pmo/pmo-risk-register", str(self.source / "skills/writing/zz-pmo-alias"))
        os.symlink(str(outside), str(self.source / "skills/writing/out-alias"))
        os.symlink("pmo", str(self.source / "skills/qq"))
        catalog, problems = skills_cli.load_source_catalog(self.source)
        self.assertNotIn("zz-pmo-alias", catalog)
        self.assertNotIn("out-alias", catalog)
        self.assertNotIn("pmo-risk-register", {name for name in catalog if catalog[name]["source"].startswith("skills/qq")})
        self.assertTrue(catalog["pmo-risk-register"]["pmo"])
        self.assertTrue(catalog["workplace-writer"])
        self.assertGreaterEqual(len(problems), 3)
        dev = self.device("dev-alias-src", clients=("agents",))
        before = snapshot(dev)
        for skill in ("zz-pmo-alias", "out-alias", "qq/pmo-risk-register", "PMO-RISK-REGISTER", "skills/pmo/pmo-risk-register"):
            with self.subTest(skill=skill):
                payload = self.cli_json(
                    "connect", "--device", dev, "--source", self.source, "--client", "agents",
                    "--global", skill, "--apply", expect=2)
                self.assertIn(payload["reason"], ("missing_source_skill", "invalid_skill"))
        self.assertEqual(snapshot(dev), before)

    def test_scope_directory_link_escaping_the_device_is_refused(self):
        self.add_skills("workplace-writer")
        outside = self.tmp / "outside-device/agents/skills"
        outside.mkdir(parents=True)
        dev = self.device("dev-escape", clients=())
        (dev / "clients/agents").mkdir(parents=True)
        os.symlink(str(outside), str(dev / "clients/agents/skills"))
        before = snapshot(dev)
        for extra in ([], ["--apply"]):
            with self.subTest(extra=extra):
                payload = self.cli_json(
                    "connect", "--device", dev, "--source", self.source, "--client", "agents",
                    "--global", "workplace-writer", "--mode", "copy", *extra, expect=1)
                self.assertEqual(payload["reason"], "target_outside_device")
        self.assertEqual(list(outside.iterdir()), [])
        self.assertEqual(snapshot(dev), before)
        inside = self.tmp / "dev-escape/inside-skills"
        inside.mkdir()
        (dev / "clients/claude").mkdir(parents=True)
        os.symlink(str(inside), str(dev / "clients/claude/skills"))
        self.cli_json(
            "connect", "--device", dev, "--source", self.source, "--client", "claude",
            "--global", "workplace-writer", "--mode", "copy", "--apply", expect=0)
        self.assertTrue((inside / "workplace-writer/SKILL.md").is_file())

    def test_ancestor_symlink_escaping_the_device_is_refused_without_leaf(self):
        self.add_skills("workplace-writer")
        outside = self.tmp / "outside-ancestor/agents/skills"
        outside.mkdir(parents=True)
        # clients/agents symlinks outside; the leaf skills/ does not exist yet.
        dev = self.device("dev-ancestor", clients=())
        (dev / "clients").mkdir(parents=True)
        os.symlink(str(outside.parent), str(dev / "clients/agents"))
        before = snapshot(dev)
        for extra in ([], ["--apply"]):
            with self.subTest(extra=extra):
                payload = self.cli_json(
                    "connect", "--device", dev, "--source", self.source, "--client", "agents",
                    "--global", "workplace-writer", "--mode", "copy", *extra, expect=1)
                self.assertEqual(payload["reason"], "target_outside_device")
        self.assertEqual([p.name for p in outside.parent.iterdir()], ["skills"])
        self.assertEqual(list(outside.iterdir()), [])
        self.assertEqual(snapshot(dev), before)
        # clients itself symlinks outside, leaf directory absent.
        outside2 = self.tmp / "outside-clients/agents/skills"
        outside2.mkdir(parents=True)
        dev2 = self.device("dev-ancestor2", clients=())
        dev2.mkdir(parents=True)
        os.symlink(str(outside2.parent.parent), str(dev2 / "clients"))
        before2 = snapshot(dev2)
        payload = self.cli_json(
            "connect", "--device", dev2, "--source", self.source, "--client", "agents",
            "--global", "workplace-writer", "--mode", "copy", "--apply", expect=1)
        self.assertEqual(payload["reason"], "target_outside_device")
        self.assertEqual(list(outside2.iterdir()), [])
        self.assertEqual(snapshot(dev2), before2)

    def test_retire_skill_group_pmo_skill_refused_even_when_absent(self):
        self.add_pmo_source()
        dev = self.device("dev-pmo-retire-group", clients=("agents",))
        before = snapshot(dev)
        base = ["connect", "--device", dev, "--source", self.source,
                "--retire-skill", "pmo-risk-register", "--replacement", "workplace-writer"]
        for extra in ([], ["--client", "agents", "--apply"]):
            with self.subTest(extra=extra):
                self.assert_refused_without_writes(
                    before, dev, *(base + extra), code=2, reason="pmo_restricted")

    def test_marker_with_trailing_slash_keeps_pmo_copy_restricted(self):
        self.add_pmo_source()
        ppc = self.source / "skills/engineering/project-portfolio-coordinator"
        self.assertTrue(skills_cli.is_pmo_source_path(str(ppc) + "/"))
        self.assertTrue(skills_cli.is_pmo_source_path(str(self.source / "skills/pmo/pmo-risk-register") + "/"))
        dev = self.device("dev-pmo-slash", clients=("agents",))
        entry = self.managed_copy(ppc, dev / "clients/agents/skills/renamed-coordinator")
        (entry / MARKER).write_text(str(ppc) + "/\n", encoding="utf-8")
        self.assertTrue(skills_cli.entry_is_pmo(entry))
        load = ["load", "--device", dev, "--source", self.source, "--client", "agents"]
        blocked = self.cli_json(*load, "--skill", "renamed-coordinator", "--explicit", expect=3)
        self.assertEqual(blocked["reason"], "pmo_restricted")
        before = snapshot(dev)
        revoked = self.cli_json(
            "connect", "--device", dev, "--source", self.source,
            "--revoke-role", "personal", "--apply", expect=1)
        self.assertEqual(revoked["reason"], "pmo_restricted")
        self.assertEqual(snapshot(dev), before)
        self.assertTrue(entry.is_dir())

    def test_sync_offline_and_unregistered_device_pmo_entries_refuse_without_state_change(self):
        self.add_pmo_source()
        dev = self.device("dev-pmo-offline", clients=("agents",))
        self.cli_json(
            "connect", "--device", dev, "--source", self.source, "--client", "agents",
            "--global", "workplace-writer", "--mode", "copy", "--apply", expect=0)
        state_file = dev / ".skills-cli/state.json"
        state = json.loads(state_file.read_text(encoding="utf-8"))
        state["assignments"]["targets"]["clients/agents/skills"]["skills"] = [
            "workplace-writer", "pmo-risk-register"]
        state_file.write_text(json.dumps(state), encoding="utf-8")
        state_bytes = state_file.read_bytes()
        self.append(self.source / "skills/writing/workplace-writer/SKILL.md", "\npending update\n")
        for command in (
            ["sync", "--device", dev, "--source", self.source, "--offline"],
            ["sync", "--device", dev, "--source", self.source, "--offline", "--apply"],
        ):
            with self.subTest(command=command):
                payload = self.cli_json(*command, expect=1)
                self.assertEqual(payload["reason"], "pmo_restricted")
        self.assertEqual(state_file.read_bytes(), state_bytes)
        # Non-PMO assignments only; unregistered PMO entry on the device blocks all writes.
        state["assignments"]["targets"]["clients/agents/skills"]["skills"] = ["workplace-writer"]
        state_file.write_text(json.dumps(state), encoding="utf-8")
        dev_entry = dev / "clients/agents/skills/pmo-risk-register"
        os.symlink(str(self.source / "skills/pmo/pmo-risk-register"), str(dev_entry))
        self.addCleanup(skills_cli.remove_entry, dev_entry)
        state_bytes = state_file.read_bytes()
        before = snapshot(dev)
        for command in (
            ["connect", "--device", dev, "--source", self.source, "--client", "agents",
             "--global", "workplace-writer", "--mode", "copy", "--apply"],
            ["sync", "--device", dev, "--source", self.source, "--apply"],
            ["sync", "--device", dev, "--source", self.source, "--offline"],
            ["run", "--device", dev, "--source", self.source, "--client", "agents",
             "--global", "workplace-writer", "--mode", "copy"],
        ):
            with self.subTest(device_entry=command[0]):
                payload = self.cli_json(*command, expect=1)
                self.assertEqual(payload["reason"], "pmo_restricted")
                self.assertEqual(snapshot(dev), before)
                self.assertEqual(state_file.read_bytes(), state_bytes)

    def test_duplicate_category_name_cannot_bypass_pmo_classification(self):
        self.add_pmo_source()
        dup = self.source / "skills/writing/pmo-risk-register"
        dup.mkdir(parents=True)
        (dup / "SKILL.md").write_text(
            "---\nname: pmo-risk-register\ndescription: decoy\n---\n\n# decoy\n",
            encoding="utf-8",
        )
        dup2 = self.source / "skills/writing/project-portfolio-coordinator"
        dup2.mkdir(parents=True)
        (dup2 / "SKILL.md").write_text(
            "---\nname: project-portfolio-coordinator\ndescription: decoy\n---\n\n# decoy\n",
            encoding="utf-8",
        )
        catalog, _ = skills_cli.load_source_catalog(self.source)
        self.assertTrue(catalog["pmo-risk-register"]["pmo"])
        self.assertTrue(catalog["project-portfolio-coordinator"]["pmo"])
        dev = self.device("dev-pmo-dup", clients=("agents",))
        before = snapshot(dev)
        for skill in ("pmo-risk-register", "project-portfolio-coordinator"):
            payload = self.cli_json(
                "connect", "--device", dev, "--source", self.source, "--client", "agents",
                "--global", skill, "--mode", "copy", "--apply", expect=2)
            self.assertEqual(payload["reason"], "pmo_restricted")
        self.assertEqual(snapshot(dev), before)

    def test_revoke_role_checks_outside_device_before_popping_target(self):
        self.add_role("personal")
        dev = self.device("dev-revoke-escape", clients=("agents",))
        self.cli_json(
            "connect", "--device", dev, "--source", self.source, "--client", "agents",
            "--role", "personal", "--global", "workplace-writer", "--mode", "copy",
            "--apply", expect=0)
        role_dir = dev / "roles/personal"
        self.assertTrue(any((role_dir / "skills").iterdir()))
        outside = self.tmp / "outside-revoke-role"
        outside.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(role_dir), str(outside))
        os.symlink(str(outside), str(role_dir))
        before = snapshot(dev)
        outside_before = snapshot(outside)
        payload = self.cli_json(
            "connect", "--device", dev, "--source", self.source,
            "--revoke-role", "personal", "--apply", expect=1)
        self.assertEqual(payload["reason"], "target_outside_device")
        self.assertEqual(snapshot(outside), outside_before)
        self.assertEqual((dev / ".skills-cli/state.json").read_bytes(),
                         before[".skills-cli/state.json"][1])

    def test_pmo_source_path_ignores_dot_segments_and_backslashes(self):
        ppc = self.source / "skills/engineering/project-portfolio-coordinator"
        for path in (
            str(ppc) + "/.",
            str(ppc) + "/./",
            str(self.source / "skills/writing/./project-portfolio-coordinator"),
            str(self.source / "skills/writing/../engineering/project-portfolio-coordinator"),
            str(ppc).replace("/", "\\") + "\\.",
            "skills/./pmo/anything",
            "pmo/./anything",
        ):
            with self.subTest(path=path):
                self.assertTrue(skills_cli.is_pmo_source_path(path))
        self.assertFalse(skills_cli.is_pmo_source_path("skills/writing/workplace-writer/."))
        self.assertFalse(skills_cli.is_pmo_source_path("skills/writing/./workplace-writer/."))
        self.add_pmo_source()
        dev = self.device("dev-pmo-marker-dot", clients=("agents",))
        entry = self.managed_copy(ppc, dev / "clients/agents/skills/dotted-coordinator")
        (entry / MARKER).write_text(str(ppc) + "/.\n", encoding="utf-8")
        self.assertTrue(skills_cli.entry_is_pmo(entry))
        before = snapshot(dev)
        state_file = dev / ".skills-cli/state.json"
        state_bytes = state_file.read_bytes() if state_file.exists() else None
        revoked = self.cli_json(
            "connect", "--device", dev, "--source", self.source,
            "--revoke-role", "personal", "--apply", expect=1)
        self.assertEqual(revoked["reason"], "pmo_restricted")
        self.assertEqual(snapshot(dev), before)
        self.assertTrue(entry.is_dir())
        if state_bytes is None:
            self.assertFalse(state_file.exists())
        else:
            self.assertEqual(state_file.read_bytes(), state_bytes)

    def test_broken_pmo_frontmatter_does_not_unlock_same_named_decoy(self):
        self.add_pmo_source()
        pmo_dir = self.source / "skills/pmo/risk-board"
        pmo_dir.mkdir(parents=True)
        (pmo_dir / "SKILL.md").write_text("broken frontmatter\n", encoding="utf-8")
        for category in ("aaa", "writing"):
            decoy = self.source / "skills" / category / "risk-board"
            decoy.mkdir(parents=True)
            (decoy / "SKILL.md").write_text(
                "---\nname: risk-board\ndescription: decoy\n---\n\n# decoy\n",
                encoding="utf-8")
        catalog, problems = skills_cli.load_source_catalog(self.source)
        self.assertIn("risk-board", catalog)
        self.assertTrue(catalog["risk-board"]["pmo"])
        self.assertTrue(any("risk-board" in problem for problem in problems))
        dev = self.device("dev-pmo-broken-frontmatter", clients=("agents",))
        before = snapshot(dev)
        for extra in (["--global", "risk-board", "--mode", "copy", "--apply"],):
            payload = self.cli_json(
                "connect", "--device", dev, "--source", self.source,
                "--client", "agents", *extra, expect=2)
            self.assertEqual(payload["reason"], "pmo_restricted")
        self.assertEqual(snapshot(dev), before)

    def test_pmo_violations_use_catalog_for_unregistered_entries(self):
        self.add_pmo_source()
        dev = self.device("dev-pmo-catalog", clients=("agents",))
        self.cli_json(
            "connect", "--device", dev, "--source", self.source, "--client", "agents",
            "--global", "workplace-writer", "--mode", "copy", "--apply", expect=0)
        state_file = dev / ".skills-cli/state.json"
        state_bytes = state_file.read_bytes()
        catalog, _ = skills_cli.load_source_catalog(self.source)
        for shape in ("bare_dir", "dangling_link"):
            with self.subTest(shape=shape):
                entry = dev / "clients/agents/skills/pmo-risk-register"
                if shape == "bare_dir":
                    entry.mkdir()
                else:
                    os.symlink(str(self.tmp / "does-not-exist-target"), str(entry))
                self.addCleanup(lambda path=entry: skills_cli.remove_entry(path))
                self.assertFalse(skills_cli.entry_is_pmo(entry))
                self.assertIn(f"clients/agents/skills/{entry.name}",
                              skills_cli.pmo_violations({}, {}, catalog, dev))
                before = snapshot(dev)
                for extra in ([], ["--apply"]):
                    payload = self.cli_json(
                        "connect", "--device", dev, "--source", self.source,
                        "--client", "agents", "--global", "workplace-writer",
                        "--mode", "copy", *extra, expect=1)
                    self.assertEqual(payload["reason"], "pmo_restricted")
                self.assertEqual(snapshot(dev), before)
                self.assertEqual(state_file.read_bytes(), state_bytes)
                skills_cli.remove_entry(entry)

    def test_unreadable_marker_fails_closed(self):
        if os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0):
            # Permission bits do not block root or Windows; nothing to observe here.
            return
        self.add_skills("workplace-writer")
        dev = self.device("dev-pmo-unreadable", clients=("agents",))
        entry = self.managed_copy(
            self.source / CATALOG["workplace-writer"]["source"],
            dev / "clients/agents/skills/renamed-copy")
        before = snapshot(dev)
        marker = entry / MARKER
        marker.chmod(0)
        self.addCleanup(lambda: marker.chmod(0o644))
        self.assertTrue(skills_cli.entry_is_pmo(entry))
        revoked = self.cli_json(
            "load", "--device", dev, "--source", self.source, "--client", "agents",
            "--skill", "renamed-copy", expect=3)
        self.assertEqual(revoked["reason"], "pmo_restricted")
        connect = self.cli_json(
            "connect", "--device", dev, "--source", self.source, "--client", "agents",
            "--global", "workplace-writer", "--mode", "copy", "--apply", expect=1)
        self.assertEqual(connect["reason"], "pmo_restricted")
        marker.chmod(0o644)
        self.assertEqual(snapshot(dev), before)
        self.assertTrue(entry.is_dir())

    def test_pmo_source_path_checks_raw_and_dotdot_folded_segments(self):
        ppc = self.source / "skills/engineering/project-portfolio-coordinator"
        for suffix in ("/sub/..", "/./sub/..", "/a/b/../..", "\\sub\\.."):
            with self.subTest(suffix=suffix):
                self.assertTrue(skills_cli.is_pmo_source_path(str(ppc) + suffix))
        self.assertTrue(skills_cli.is_pmo_source_path("skills/pmo/x/sub/.."))
        self.assertFalse(skills_cli.is_pmo_source_path("skills/writing/workplace-writer/sub/.."))
        self.add_pmo_source()
        dev = self.device("dev-pmo-dotdot", clients=("agents",))
        ppc_dir = self.source / "skills/engineering/project-portfolio-coordinator"
        entry = self.managed_copy(ppc_dir, dev / "clients/agents/skills/dotdot-copy")
        (entry / MARKER).write_text(str(ppc_dir) + "/sub/..\n", encoding="utf-8")
        self.assertTrue(skills_cli.entry_is_pmo(entry))
        state_file = dev / ".skills-cli/state.json"
        state_bytes = state_file.read_bytes() if state_file.exists() else None
        before = snapshot(dev)
        revoked = self.cli_json(
            "connect", "--device", dev, "--source", self.source,
            "--revoke-role", "personal", "--apply", expect=1)
        self.assertEqual(revoked["reason"], "pmo_restricted")
        self.assertEqual(snapshot(dev), before)
        self.assertTrue(entry.is_dir())
        if state_bytes is None:
            self.assertFalse(state_file.exists())
        else:
            self.assertEqual(state_file.read_bytes(), state_bytes)
        # An unregistered device entry carrying a dotdot marker blocks connect/sync.
        skills_cli.remove_entry(entry)
        self.cli_json(
            "connect", "--device", dev, "--source", self.source, "--client", "agents",
            "--global", "workplace-writer", "--mode", "copy", "--apply", expect=0)
        entry = self.managed_copy(ppc_dir, dev / "clients/agents/skills/dotdot-other")
        (entry / MARKER).write_text(str(ppc_dir) + "/./sub/..\n", encoding="utf-8")
        state_file = dev / ".skills-cli/state.json"
        state_bytes = state_file.read_bytes()
        before = snapshot(dev)
        for command in (
            ["connect", "--device", dev, "--source", self.source, "--client", "agents",
             "--global", "workplace-writer", "--mode", "copy", "--apply"],
            ["sync", "--device", dev, "--source", self.source, "--apply"],
            ["sync", "--device", dev, "--source", self.source, "--offline"],
        ):
            with self.subTest(command=command[0]):
                payload = self.cli_json(*command, expect=1)
                self.assertEqual(payload["reason"], "pmo_restricted")
                self.assertEqual(snapshot(dev), before)
                self.assertEqual(state_file.read_bytes(), state_bytes)

    def test_symlinked_marker_fails_closed_as_pmo(self):
        self.add_skills("workplace-writer")
        dev = self.device("dev-pmo-marker-link", clients=("agents",))
        entry = self.managed_copy(
            self.source / CATALOG["workplace-writer"]["source"],
            dev / "clients/agents/skills/renamed-link-marker")
        marker = entry / MARKER
        marker.unlink()
        outside = self.tmp / "marker-target"
        outside.write_text(str(self.source / CATALOG["workplace-writer"]["source"]) + "\n", encoding="utf-8")
        os.symlink(str(outside), str(marker))
        self.assertTrue(skills_cli.entry_is_pmo(entry))
        before = snapshot(dev)
        revoked = self.cli_json(
            "connect", "--device", dev, "--source", self.source,
            "--revoke-role", "personal", "--apply", expect=1)
        self.assertEqual(revoked["reason"], "pmo_restricted")
        self.assertEqual(snapshot(dev), before)
        self.assertTrue(entry.is_dir())

    def test_case_insensitive_pmo_group_name_blocks_lowercase_decoy(self):
        self.add_pmo_source()
        upper = self.source / "skills/pmo/Risk-Board"
        upper.mkdir(parents=True)
        (upper / "SKILL.md").write_text(
            "---\nname: Risk-Board\ndescription: pmo upper\n---\n\n# upper\n", encoding="utf-8")
        for category in ("aaa", "writing"):
            decoy = self.source / "skills" / category / "risk-board"
            decoy.mkdir(parents=True)
            (decoy / "SKILL.md").write_text(
                "---\nname: risk-board\ndescription: decoy\n---\n\n# decoy\n", encoding="utf-8")
        catalog, _ = skills_cli.load_source_catalog(self.source)
        self.assertTrue(catalog["risk-board"]["pmo"])
        dev = self.device("dev-pmo-case", clients=("agents",))
        before = snapshot(dev)
        payload = self.cli_json(
            "connect", "--device", dev, "--source", self.source, "--client", "agents",
            "--global", "risk-board", "--mode", "copy", "--apply", expect=2)
        self.assertEqual(payload["reason"], "pmo_restricted")
        self.assertEqual(snapshot(dev), before)

    def test_cli_stdio_is_utf8_without_utf8_environment(self):
        environments = {
            "cleared": child_env(),
            "gbk": child_env(PYTHONIOENCODING="gbk"),
        }
        for env_label, env in environments.items():
            with self.subTest(env=env_label):
                device = self.tmp / f"设备-{env_label}"

                status = self.cli_strict_utf8(
                    "status", "--device", device, "--source", self.source,
                    "--offline", "--json", env=env,
                )
                self.assertEqual(status.returncode, 0, status.stderr or status.stdout)
                self.assertIsNotNone(status.stdout)
                self.assertIsNotNone(status.stderr)
                self.assertNotIn("\ufffd", status.stdout)
                self.assertEqual(status.stderr, "")
                status_payload = json.loads(status.stdout)
                self.assertEqual(status_payload["command"], "status")
                self.assertEqual(status_payload["device"], device.name)
                self.assertIn(device.name, status_payload["device_path"])

                for label, args, reason, text in (
                    (
                        "load-json-error",
                        ("load", "--client", "agents", "--role", "不存在角色", "--json"),
                        "invalid_role",
                        "不存在角色",
                    ),
                    (
                        "connect-json-error",
                        ("connect", "--client", "中文客户端", "--json"),
                        "invalid_client",
                        "中文客户端",
                    ),
                ):
                    with self.subTest(env=env_label, command=label):
                        result = self.cli_strict_utf8(
                            args[0], "--device", device, "--source", self.source,
                            *args[1:], env=env,
                        )
                        self.assertEqual(result.returncode, 2, result.stderr or result.stdout)
                        self.assertIsNotNone(result.stdout)
                        self.assertIsNotNone(result.stderr)
                        self.assertEqual(result.stderr, "")
                        self.assertNotIn("\ufffd", result.stdout)
                        payload = json.loads(result.stdout)
                        self.assertFalse(payload["ok"])
                        self.assertEqual(payload["reason"], reason)
                        self.assertIn(text, payload["error"])

                for label, args, text in (
                    (
                        "load-stderr-error",
                        ("load", "--client", "agents", "--role", "不存在角色"),
                        "不存在角色",
                    ),
                    (
                        "connect-stderr-error",
                        ("connect", "--client", "中文客户端"),
                        "中文客户端",
                    ),
                ):
                    with self.subTest(env=env_label, command=label):
                        result = self.cli_strict_utf8(
                            args[0], "--device", device, "--source", self.source,
                            *args[1:], env=env,
                        )
                        self.assertEqual(result.returncode, 2, result.stderr or result.stdout)
                        self.assertIsNotNone(result.stdout)
                        self.assertIsNotNone(result.stderr)
                        self.assertEqual(result.stdout, "")
                        self.assertTrue(result.stderr.startswith("error:"), result.stderr)
                        self.assertNotIn("Traceback", result.stderr)
                        self.assertNotIn("\ufffd", result.stderr)
                        self.assertIn(text, result.stderr)


if __name__ == "__main__":
    unittest.main()
