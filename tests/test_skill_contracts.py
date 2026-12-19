import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import skill_contracts as contracts
import skill_profiles


class ContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.versions = {s["name"]: s["version"] for s in skill_profiles.report(ROOT)["skills"]}
        cls.good = json.loads((ROOT / ".harness/skills.json").read_bytes())

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.project = Path(directory.name) / "private-example"
        self.file = self.project / ".harness/skills.json"
        self.file.parent.mkdir(parents=True)
        (self.project / "AGENTS.md").write_text("See `.harness/skills.json`", encoding="utf-8")
        self.check = self.project / "scripts/gate.py"
        self.check.parent.mkdir()
        self.check.write_text("raise RuntimeError('must never run')", encoding="utf-8")
        self.write(self.good)

    def write(self, data):
        self.file.write_text(json.dumps(data), encoding="utf-8")

    def cli(self, code, *args):
        p = subprocess.run([sys.executable, "-I", "-B", ROOT / "scripts/skill_contracts.py", *args],
                           cwd=self.project, capture_output=True, timeout=20,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(p.returncode, code, p.stderr or p.stdout)
        self.assertNotIn(b"private-example", p.stdout + p.stderr)
        return json.loads(p.stdout)

    def test_real_pins_and_source_drift(self):
        self.assertEqual(set(self.good["skills"]), {"session-coordinator", "engineering-controls-auditor",
                                                    "quality-assurance-coordinator", "skill-evaluator"})
        self.assertEqual(contracts.check_local(ROOT), [])
        self.assertEqual(self.cli(0, "impact", ROOT)["projects"][0]["status"], "aligned")
        changed = dict(self.versions, **{"skill-evaluator": "a" * 64})
        self.assertEqual(contracts.compare(self.project, changed)["update"], ["skill-evaluator"])
        del changed["skill-evaluator"]
        self.assertEqual(contracts.compare(self.project, changed)["missing_source"], ["skill-evaluator"])

    def test_batch_reports_only_required_actions(self):
        data = copy.deepcopy(self.good)
        del data["skills"]["skill-evaluator"]
        data["skills"]["session-coordinator"] = "b" * 64
        self.write(data)
        before = self.file.read_bytes()
        rows = self.cli(1, "impact", self.file, ROOT, self.project / "absent")["projects"]
        self.assertEqual([r["status"] for r in rows], ["changed", "aligned", "missing_contract"])
        self.assertEqual(rows[0]["add"], ["skill-evaluator"])
        self.assertEqual(rows[0]["update"], ["session-coordinator"])
        self.assertNotIn("skills", rows[1])
        self.assertEqual(before, self.file.read_bytes())
        self.file.unlink()
        self.assertEqual(contracts.compare(self.project, self.versions)["status"], "missing_contract")

    def test_malformed_or_escaping_contracts(self):
        for value in (None, True, 1.0, "1", 2):
            self.write({**self.good, "schema": value})
            self.assert_invalid()
        for value in ("A" * 64, "a" * 63, "g" * 64, None, 12):
            self.write({**self.good, "skills": {**self.good["skills"], "session-coordinator": value}})
            self.assert_invalid()
        for field in ("check", "guide"):
            for value in ("../outside", "scripts/../AGENTS.md", "missing", "", "/tmp", "C:/file",
                          r"..\outside", "scripts", "AGENTS.md:stream", None):
                self.write({**self.good, field: value})
                self.assert_invalid()
        raw = json.dumps(self.good)
        for text in ('{"schema":1,' + raw[1:], raw.replace('"skills": {', '"skills": {"skill-evaluator":1,'),
                     "[]", "{", raw.replace("skill-evaluator", "not-a-pin")):
            self.file.write_text(text, encoding="utf-8")
            self.assert_invalid()
        self.write(self.good)
        self.check.unlink()
        self.assert_invalid()

    def assert_invalid(self):
        self.assertEqual(contracts.compare(self.project, self.versions)["status"], "invalid")

    def test_manifest_is_portable_and_rejects_duplicates(self):
        data = self.cli(0, "manifest")
        self.assertEqual(set(data), {"schema", "source_commit", "skills"})
        self.assertEqual(data["source_commit"], subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).strip())
        self.assertEqual(data["skills"], [{"name": n, "version": v} for n, v in sorted(self.versions.items())])
        file = self.project / "source.json"
        file.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(self.cli(0, "impact", "--manifest", file, self.project)["projects"][0]["status"], "aligned")
        data["skills"].append(data["skills"][0])
        file.write_text(json.dumps(data), encoding="utf-8")
        self.assertIn("error", self.cli(2, "impact", "--manifest", file, self.project))

    def test_many_inputs_one_invalid_does_not_hide_others(self):
        raw = json.dumps(self.good)
        self.file.write_text('{"schema":1,' + raw[1:], encoding="utf-8")
        result = self.cli(1, "impact", self.project, ROOT / ".harness/skills.json")
        self.assertEqual(result["projects"], [{"index": 1, "status": "invalid"}, {"index": 2, "status": "aligned"}])
        self.assertNotIn(self.good["skills"]["skill-evaluator"], json.dumps(result))

    def test_reference_cannot_cross_directory_link(self):
        outside = self.project.parent / "external"
        outside.mkdir()
        (outside / "guide.md").write_text("external", encoding="utf-8")
        link = self.project / "linked"
        if sys.platform == "win32":
            subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", "linked", r"..\external"],
                           cwd=self.project, capture_output=True, check=True, timeout=10,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        else:
            link.symlink_to(outside, target_is_directory=True)
        self.assertTrue((link / "guide.md").is_file())
        self.write({**self.good, "guide": "linked/guide.md"})
        self.assert_invalid()

    def test_empty_entrypoints_and_contract_references(self):
        guide = self.project / "AGENTS.md"
        for file in (guide, self.check):
            before = file.read_bytes()
            for blank in ("", " \t\n", "\ufeff\u3000\r\n"):
                file.write_text(blank, encoding="utf-8")
                self.assert_invalid()
            file.write_bytes(before)
        for valid in ("[pins](.harness/skills.json)", "[清单](./.harness/skills.json)",
                      "See `.harness/skills.json`.", "查阅 .harness/skills.json。"):
            guide.write_text(valid, encoding="utf-8")
            self.assertEqual(contracts.compare(self.project, self.versions)["status"], "aligned")
        for bad in ("Guide", "x.harness/skills.json", ".harness/skills.json.old", "[pin](../.harness/skills.json)",
                    "<!-- .harness/skills.json -->", "[.harness/skills.json](wrong)"):
            guide.write_text(bad, encoding="utf-8")
            self.assert_invalid()
        rows = self.cli(1, "impact", ROOT, self.project)["projects"]
        self.assertEqual([r["status"] for r in rows], ["aligned", "invalid"])

    def test_manifest_matches_commit_even_when_git_status_is_clean(self):
        root = self.project / "source"
        skill = root / "skills/engineering/demo"
        skill.mkdir(parents=True)
        (root / ".gitignore").write_text("*~\n*.swp\nThumbs.db\n__pycache__/\n*.log\n", encoding="utf-8")
        entry = skill / "SKILL.md"
        entry.write_bytes(b"---\nname: demo\ndescription: sample\n---\n")

        def git(*args):
            return subprocess.check_output(
                ["git", "-c", "core.autocrlf=false", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                 "-c", "commit.gpgsign=false", *args], cwd=root, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

        git("init", "-q")
        git("add", ".")
        git("commit", "-qm", "test: synthetic catalog")
        with patch.object(contracts, "ROOT", root), patch.dict(
                skill_profiles.PROFILES, {"engineering": ("demo",), "manual-git": ()}, clear=True):
            git("config", "core.autocrlf", "false")
            clean = contracts.manifest()
            git("config", "core.autocrlf", "true")
            self.assertEqual(contracts.manifest(), clean)
            git("config", "core.autocrlf", "false")
            (skill / "__pycache__").mkdir()
            (skill / "__pycache__/cache.pyc").write_bytes(b"cache")
            (skill / "trace.log").write_bytes(b"trace")
            self.assertEqual(contracts.manifest(), clean)
            for name in ("SKILL.md~", "scratch.swp", "Thumbs.db"):
                extra = skill / name
                extra.write_bytes(b"ignored but hashed")
                self.assertEqual(git("status", "--porcelain"), b"")
                with self.subTest(name=name), self.assertRaises(ValueError):
                    contracts.manifest()
                extra.unlink()
            git("update-index", "--assume-unchanged", "skills/engineering/demo/SKILL.md")
            original = entry.read_bytes()
            entry.write_bytes(original.replace(b"\n", b"\r\n"))
            self.assertEqual(git("status", "--porcelain"), b"")
            with self.assertRaises(ValueError):
                contracts.manifest()
            entry.write_bytes(original + b"changed")
            self.assertEqual(git("status", "--porcelain"), b"")
            with self.assertRaises(ValueError):
                contracts.manifest()

    def test_only_successful_main_pushes_export_the_checked_manifest(self):
        workflow = yaml.safe_load((ROOT / ".github/workflows/skill-gate.yml").read_bytes())
        self.assertEqual(workflow["permissions"], {"contents": "read"})
        steps = workflow["jobs"]["gate"]["steps"]
        export, upload = steps[-2:]
        for step in (export, upload):
            self.assertEqual(step["if"], "github.event_name == 'push' && github.ref == 'refs/heads/main'")
            self.assertFalse(step.get("continue-on-error"))
        self.assertEqual(export["run"], 'python3 -I -B scripts/skill_contracts.py manifest > "$RUNNER_TEMP/skill-versions.json"')
        self.assertRegex(upload["uses"], r"^actions/upload-artifact@[0-9a-f]{40}$")
        self.assertEqual(upload["with"]["name"], "skill-versions")
        self.assertEqual(upload["with"]["path"], "${{ runner.temp }}/skill-versions.json")
        self.assertEqual(upload["with"]["if-no-files-found"], "error")
