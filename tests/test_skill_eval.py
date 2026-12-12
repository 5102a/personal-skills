import json
import os
import subprocess
import sys
import tempfile
import unittest
from catalog_names import CURRENT
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import skill_eval
CLARIFIER = CURRENT["grill"]
REBASE = CURRENT["single-commit-rebase"]
SYNC = CURRENT["safe-git-fast-forward-sync"]


class SkillEvalTest(unittest.TestCase):
    def setUp(self):
        self.deck, self.cases = skill_eval.prepare(ROOT, ROOT / "docs/skill-evals.md", 17)
        self.choices = {s["name"]: i for i, s in enumerate(self.deck["skills"], 1)}
        self.answers = [self.choices[name] if kind == "positive" and name not in skill_eval.manual(self.deck)
                        else 0 for name, kind, _, _ in self.cases]

    def score(self, selections):
        return skill_eval.score(self.deck, self.cases,
                                {"fingerprint": self.deck["fingerprint"], "choices": selections})

    def test_redirected_json_is_portable_across_code_pages(self):
        def run_cli(*args):
            result = subprocess.run([sys.executable, "-B", str(ROOT / "scripts/skill_eval.py"),
                                     "--seed", "17", *args],
                                    env={**os.environ, "PYTHONIOENCODING": "gbk:strict"},
                                    capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout.decode("utf-8", errors="strict"))

        self.assertEqual(run_cli(), self.deck)
        with tempfile.TemporaryDirectory() as tmp:
            answers = Path(tmp) / "answers.json"
            answers.write_text(json.dumps(dict(fingerprint=self.deck["fingerprint"], choices=self.answers)),
                               encoding="utf-8")
            self.assertEqual(run_cli("--answers", str(answers)), self.score(self.answers))

    def test_every_skill_has_three_cases_and_only_requests_are_exposed(self):
        self.assertEqual(len(self.cases), 3 * len(self.choices))
        self.assertEqual(self.deck["requests"], [c[2] for c in self.cases])
        for _, _, request, criteria in self.cases:
            self.assertTrue(request.strip() and criteria.strip())
            self.assertNotIn(criteria, request)
        self.assertEqual(skill_eval.manual(self.deck), {SYNC, REBASE})
        self.assertEqual(self.score(self.answers)["violations"], [])

    def test_positive_miss_wrong_neighbor_and_forbidden_automatic_choice(self):
        for match, choice in [
            ((CLARIFIER, "positive"), 0),
            ((CLARIFIER, "neighbor"), self.choices[CLARIFIER]),
            ((CLARIFIER, "boundary"), self.choices[REBASE]),
        ]:
            bad = self.answers.copy()
            index = next(i for i, item in enumerate(self.cases) if item[:2] == match)
            bad[index] = choice
            self.assertEqual([v["request"] for v in self.score(bad)["violations"]], [index + 1])

    def test_installation_checks_scripts_and_missing_entries_without_running_them(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "catalog/skills/engineering/fixture"
            destination = Path(tmp) / "installed/fixture"
            source.mkdir(parents=True)
            (source / "SKILL.md").write_text("body", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "missing"):
                skill_eval.check_installation(source.parents[2], destination.parent)
            self.assertFalse(destination.exists())
            destination.mkdir(parents=True)
            (destination / "SKILL.md").write_text("body", encoding="utf-8")
            for directory in (source, destination):
                (directory / "helper.py").write_text("raise SystemExit(3)", encoding="utf-8")
            skill_eval.check_installation(source.parents[2], destination.parent)
            (destination / "helper.py").write_text("changed", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "mismatch"):
                skill_eval.check_installation(source.parents[2], destination.parent)

    def test_missing_and_unobservable_never_count_as_success(self):
        for invalid in (self.answers[:-1], [True] * len(self.answers), [-1] * len(self.answers)):
            with self.assertRaises(ValueError):
                self.score(invalid)
        unknown = self.score([None] * len(self.answers))
        self.assertEqual(unknown["unobserved"], len(self.answers))
        self.assertEqual(sum(g["matched"] for g in unknown["groups"].values()), 0)
        with self.assertRaises(ValueError):
            skill_eval.score(self.deck, self.cases, {"fingerprint": "stale", "choices": self.answers})
