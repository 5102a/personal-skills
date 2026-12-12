import contextlib
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from catalog_names import CURRENT
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import skill_profiles
CLARIFIER = CURRENT["grill"]
WRITER = CURRENT["work-writing-style"]
EVALUATOR = CURRENT["skill-evolution"]
REBASE = CURRENT["single-commit-rebase"]
SYNC = CURRENT["safe-git-fast-forward-sync"]


class SkillProfilesTest(unittest.TestCase):
    def test_explicit_skills_opt_out_of_implicit_host_selection(self):
        import yaml
        for row in skill_profiles.report(ROOT, ["manual-git"])["skills"]:
            config = ROOT / row["source"] / "agents" / "openai.yaml"
            self.assertIs(yaml.safe_load(config.read_text(encoding="utf-8"))["policy"]["allow_implicit_invocation"], False)

    def test_catalog_and_repeated_cli_selection(self):
        full = skill_profiles.report(ROOT)
        self.assertEqual(full["profiles"], list(skill_profiles.PROFILES))
        self.assertCountEqual([s["name"] for s in full["skills"]],
                              [p.parent.name for p in (ROOT / "skills").glob("*/*/SKILL.md")])
        self.assertCountEqual([s["name"] for s in full["skills"] if s["explicit_only"]],
                              [SYNC, REBASE])
        output = io.StringIO()
        args = ["skill_profiles.py", "--profile", "personal", "--profile", "frontend", "--profile", "personal"]
        with patch.object(sys, "argv", args), contextlib.redirect_stdout(output):
            skill_profiles.main()
        selected = json.loads(output.getvalue())
        self.assertEqual(selected["profiles"], ["personal", "frontend"])
        self.assertEqual(selected["count"], 5)
        self.assertEqual(selected["description_chars"], sum(s["description_chars"] for s in selected["skills"]))
        for row in selected["skills"]:
            self.assertTrue((ROOT / row["source"] / "SKILL.md").is_file())
            self.assertRegex(row["version"], r"^[0-9a-f]{64}$")

    def test_coverage_duplicates_and_manual_flags_even_outside_selection(self):
        for changes, message in [
            ({"personal": (CLARIFIER,)}, f"unassigned skills.*{WRITER}"),
            ({"extra": ("absent",)}, "missing skills.*absent"),
            ({"extra": (CLARIFIER,)}, f"duplicate profile assignments.*{CLARIFIER}"),
            ({"manual-git": (), "extra": skill_profiles.PROFILES["manual-git"]}, "disable-model-invocation"),
        ]:
            with self.subTest(changes=changes), patch.dict(skill_profiles.PROFILES, changes):
                with self.assertRaisesRegex(ValueError, message):
                    skill_profiles.report(ROOT, ["frontend"])

    def test_duplicate_source_directories(self):
        with tempfile.TemporaryDirectory() as tmp:
            for category in ("one", "two"):
                folder = Path(tmp) / "skills" / category / CLARIFIER
                folder.mkdir(parents=True)
                shutil.copyfile(ROOT / f"skills/engineering/{CLARIFIER}/SKILL.md", folder / "SKILL.md")
            with self.assertRaisesRegex(ValueError, f"duplicate catalog entry: {CLARIFIER}"):
                skill_profiles.catalog(Path(tmp))

    def test_read_only_subset_verification(self):
        with tempfile.TemporaryDirectory() as tmp:
            installed = Path(tmp)
            with self.assertRaisesRegex(ValueError, "--exact requires --installed"):
                skill_profiles.report(ROOT, ["personal"], exact=True)
            with self.assertRaisesRegex(ValueError, f"{CLARIFIER}: missing"):
                skill_profiles.report(ROOT, ["personal"], installed)
            self.assertEqual(list(installed.iterdir()), [])
            for row in skill_profiles.report(ROOT, ["personal"])["skills"]:
                shutil.copytree(ROOT / row["source"], installed / row["name"])
            foreign = installed / "vendor" / "SKILL.md"
            foreign.parent.mkdir()
            foreign.write_text("unrelated", encoding="utf-8")
            skill_profiles.report(ROOT, ["personal"], installed, exact=True)
            self.assertEqual(foreign.read_text(encoding="utf-8"), "unrelated")
            foreign.write_text(f"---\nname: {CLARIFIER}\n---\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, f"{CLARIFIER}: unexpected skill in vendor"):
                skill_profiles.report(ROOT, ["personal"], installed, exact=True)
            foreign.write_text("unrelated", encoding="utf-8")
            leak = installed / EVALUATOR
            (leak / "scripts").mkdir(parents=True)
            (leak / "SKILL.md").write_text("unexpected", encoding="utf-8")
            (leak / "scripts/evidence.py").write_text("raise SystemExit(3)", encoding="utf-8")
            skill_profiles.report(ROOT, ["personal"], installed)
            with self.assertRaisesRegex(ValueError, f"{EVALUATOR}: unexpected"):
                skill_profiles.report(ROOT, ["personal"], installed, exact=True)
            (installed / f"{CLARIFIER}/helper.py").write_text("raise SystemExit(3)", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, f"{CLARIFIER}: version mismatch"):
                skill_profiles.report(ROOT, ["personal"], installed)

    def test_canonical_cli_selection_and_scope(self):
        args = ["skill_profiles.py", "--skill", "open-source-maintainer",
                "--skill", "fast-forward-synchronizer", "--skill", "open-source-maintainer"]
        output = io.StringIO()
        with patch.object(sys, "argv", args), contextlib.redirect_stdout(output):
            skill_profiles.main()
        selected = json.loads(output.getvalue())
        self.assertEqual(selected["count"], 2)
        self.assertEqual(selected["profiles"], ["governance", "manual-git"])
        self.assertEqual(selected["skills"], [
            row for row in skill_profiles.report(ROOT)["skills"]
            if row["name"] in {"open-source-maintainer", "fast-forward-synchronizer"}
        ])
        for invalid in (["--skill", "not-in-catalog"], ["--skill", "engineering/open-source-maintainer"],
                        ["--skill", "grill"], ["--profile", "governance"]):
            with self.subTest(invalid=invalid), patch.object(sys, "argv", args + invalid):
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                    skill_profiles.main()
                self.assertEqual(error.exception.code, 2)

    def test_single_install_integrity_and_name_collision(self):
        name = "open-source-maintainer"
        source = ROOT / "skills" / "engineering" / name
        with tempfile.TemporaryDirectory() as tmp:
            installed = Path(tmp)
            target = installed / name

            def verify():
                return skill_profiles.report(ROOT, installed=installed, exact=True, skill_names=[name])

            with self.assertRaisesRegex(ValueError, f"{name}: missing"):
                verify()
            shutil.copytree(source, target)
            clean = verify()
            self.assertEqual(clean["count"], 1)
            helper = target / "scripts" / "assess.py"
            original = helper.read_bytes()
            helper.write_bytes(b"raise SystemExit(3)")
            with self.assertRaisesRegex(ValueError, f"{name}: version mismatch"):
                verify()
            self.assertEqual(helper.read_bytes(), b"raise SystemExit(3)")
            helper.unlink()
            with self.assertRaisesRegex(ValueError, f"{name}: version mismatch"):
                verify()
            self.assertFalse(helper.exists())
            helper.write_bytes(original)
            self.assertEqual(verify(), clean)

            alias = installed / "duplicate" / "SKILL.md"
            alias.parent.mkdir()
            alias.write_bytes((source / "SKILL.md").read_bytes())
            with self.assertRaisesRegex(ValueError, f"{name}: unexpected skill in duplicate"):
                verify()
            self.assertEqual(alias.read_bytes(), (source / "SKILL.md").read_bytes())
