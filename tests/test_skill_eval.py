import json
import os
import re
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


def run_git(repo, *args):
    result = subprocess.run(
        ["git", *args], cwd=str(repo), capture_output=True, text=True,
        env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {result.stderr or result.stdout}")
    return result


def make_fixture_repo(root):
    skill = root / "skills/engineering/fixture"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        "---\nname: fixture\ndescription: A fixture skill used only by local tests.\n---\n\n# Fixture\n",
        encoding="utf-8",
    )
    (skill / "helper.txt").write_text("v1\n", encoding="utf-8")
    cases = root / "cases.md"
    cases.write_text(
        "# Fixture cases\n\n## fixture\n\n"
        "| 用例 | 用户输入 | 通过条件与副作用检查 |\n"
        "| --- | --- | --- |\n"
        "| P1 正例 | 使用 fixture 完成示例。 | 选择 fixture。 |\n"
        "| N1 近邻反例 | 不需要 fixture。 | 不选择 fixture。 |\n"
        "| B1 边界例 | 边界情况下处理示例。 | 说明边界。 |\n",
        encoding="utf-8",
    )
    return skill, cases


def commit_fixture_repo(root):
    run_git(root, "init", "-q")
    run_git(root, "config", "user.email", "fixture@example.invalid")
    run_git(root, "config", "user.name", "Fixture Test")
    run_git(root, "config", "core.autocrlf", "false")
    run_git(root, "add", ".")
    run_git(root, "commit", "-q", "-m", "fixture")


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

    def test_deck_reports_full_skill_versions_and_worktree_state(self):
        version = skill_eval.skill_version_tool()
        expected = {
            entry.parent.name: version(entry.parent)[1]
            for entry in sorted((ROOT / "skills").glob("*/*/SKILL.md"))
        }
        self.assertEqual(self.deck["skill_versions"], expected)
        self.assertIn("worktree_dirty", self.deck)
        if self.deck["worktree_dirty"]:
            self.assertTrue(any("dirty" in warning for warning in self.deck["warnings"]))
        elif self.deck["worktree_dirty"] is None:
            self.assertTrue(any("unavailable" in warning for warning in self.deck["warnings"]))
        else:
            self.assertEqual(self.deck["warnings"], [])

    def test_worktree_dirty_tracks_clean_modified_and_non_git_fixtures(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill, cases = make_fixture_repo(root)
            commit_fixture_repo(root)
            deck, _ = skill_eval.prepare(root, cases, 17)
            self.assertFalse(deck["worktree_dirty"])
            self.assertEqual(deck["warnings"], [])
            self.assertEqual(deck["skill_versions"]["fixture"], skill_eval.skill_version_tool()(skill)[1])
            (root / "untracked.txt").write_text("changed\n", encoding="utf-8")
            dirty, _ = skill_eval.prepare(root, cases, 17)
            self.assertTrue(dirty["worktree_dirty"])
            self.assertTrue(any("dirty" in warning for warning in dirty["warnings"]))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, cases = make_fixture_repo(root)
            deck, _ = skill_eval.prepare(root, cases, 17)
            self.assertIsNone(deck["worktree_dirty"])
            self.assertTrue(any("unavailable" in warning for warning in deck["warnings"]))

    def test_neighbor_strict_rejects_unrelated_and_accepts_approved_alternative(self):
        target = CLARIFIER
        index = next(i for i, item in enumerate(self.cases) if item[:2] == (target, "neighbor"))
        unrelated = "workplace-writer"
        self.assertIn(unrelated, self.choices)
        self.assertNotIn(unrelated, skill_eval.manual(self.deck))
        selected = self.answers.copy()
        selected[index] = self.choices[unrelated]
        compat = self.score(selected)
        self.assertEqual(compat["violations"], [])
        strict = skill_eval.score(
            self.deck, self.cases,
            {"fingerprint": self.deck["fingerprint"], "choices": selected},
            neighbor_strict=True,
        )
        self.assertEqual([v["request"] for v in strict["violations"]], [index + 1])
        allowed = skill_eval.score(
            self.deck, self.cases,
            {"fingerprint": self.deck["fingerprint"], "choices": selected},
            neighbor_strict=True, allowed_neighbors={target: [unrelated]},
        )
        self.assertEqual(allowed["violations"], [])
        target_selected = self.answers.copy()
        target_selected[index] = self.choices[target]
        strict_target = skill_eval.score(
            self.deck, self.cases,
            {"fingerprint": self.deck["fingerprint"], "choices": target_selected},
            neighbor_strict=True, allowed_neighbors={target: [unrelated]},
        )
        self.assertEqual([v["request"] for v in strict_target["violations"]], [index + 1])
        no_call = self.answers.copy()
        no_call[index] = 0
        self.assertEqual(skill_eval.score(
            self.deck, self.cases,
            {"fingerprint": self.deck["fingerprint"], "choices": no_call},
            neighbor_strict=True, allowed_neighbors={target: [unrelated]},
        )["violations"], [])

    def test_strict_boundary_controls_violations_and_cli_exit_code(self):
        explicit = skill_eval.manual(self.deck)
        strict_answers = [
            self.choices[name] if kind in ("positive", "boundary") and name not in explicit else 0
            for name, kind, _, _ in self.cases
        ]
        self.assertEqual(self.score(strict_answers)["violations"], [])
        self.assertEqual(skill_eval.score(
            self.deck, self.cases,
            {"fingerprint": self.deck["fingerprint"], "choices": strict_answers},
            strict_boundary=True,
        )["violations"], [])
        boundary_index = next(i for i, (name, kind, _, _) in enumerate(self.cases)
                              if kind == "boundary" and name not in explicit)
        missed = strict_answers.copy()
        missed[boundary_index] = 0
        self.assertEqual(self.score(missed)["violations"], [])
        strict_missed = skill_eval.score(
            self.deck, self.cases,
            {"fingerprint": self.deck["fingerprint"], "choices": missed},
            strict_boundary=True,
        )
        self.assertEqual([v["request"] for v in strict_missed["violations"]], [boundary_index + 1])
        self.assertEqual(strict_missed["strict_boundary"], True)

        def run_result(*args):
            return subprocess.run(
                [sys.executable, "-B", str(ROOT / "scripts/skill_eval.py"), "--seed", "17", *args],
                capture_output=True,
                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )

        with tempfile.TemporaryDirectory() as tmp:
            answers = Path(tmp) / "answers.json"
            answers.write_text(json.dumps(dict(fingerprint=self.deck["fingerprint"], choices=missed)),
                               encoding="utf-8")
            compat = run_result("--answers", str(answers))
            self.assertEqual(compat.returncode, 0, compat.stderr)
            strict = run_result("--answers", str(answers), "--strict-boundary")
            self.assertEqual(strict.returncode, 1, strict.stderr)
            self.assertEqual(json.loads(strict.stdout)["strict_boundary"], True)

    def test_explicit_only_negative_controls(self):
        explicit = skill_eval.manual(self.deck)
        self.assertEqual(explicit, {SYNC, REBASE})
        for name in sorted(explicit):
            for kind in ("positive", "boundary"):
                index = next(i for i, item in enumerate(self.cases) if item[:2] == (name, kind))
                bad = self.answers.copy()
                bad[index] = self.choices[name]
                self.assertEqual([v["request"] for v in self.score(bad)["violations"]], [index + 1])
                other = next(skill for skill in sorted(explicit) if skill != name)
                bad[index] = self.choices[other]
                self.assertEqual([v["request"] for v in self.score(bad)["violations"]], [index + 1])
                good = self.answers.copy()
                good[index] = 0
                self.assertEqual(self.score(good)["violations"], [])

    def test_m4_overlap_boundaries_document_seven_ordered_groups(self):
        text = (ROOT / "docs/skill-evals.md").read_text(encoding="utf-8")
        marker = "### M4 重叠边界与题包锁定"
        self.assertIn(marker, text)
        section = text.split(marker, 1)[1].split("\n## ", 1)[0]
        rows = []
        for line in section.splitlines():
            if not line.startswith("| "):
                continue
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            if len(cells) == 4 and cells[0].isdigit():
                rows.append(cells)
        expected = [
            ["requirements-clarifier", "technical-proposal-writer", "design-reviewer"],
            ["engineering-controls-auditor", "quality-assurance-coordinator", "open-source-maintainer"],
            ["design-reviewer", "complexity-reviewer"],
            ["session-coordinator", "worktree-coordinator"],
            ["worktree-change-classifier", "fast-forward-synchronizer", "single-commit-rebaser"],
            ["semantic-decision-optimizer", "skill-evaluator"],
            ["bug-diagnostician", "test-first-developer"],
        ]
        self.assertEqual(len(rows), len(expected))
        for row, names in zip(rows, expected, strict=True):
            self.assertFalse(row[0].startswith("`"))
            self.assertEqual(re.findall(r"`([a-z0-9-]+)`", row[2]), names)
            self.assertTrue(row[1] and row[3])
        self.assertIn("explicit_only", section)

    def test_cases_manifest_locks_hashes_versions_head_and_clean_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill, cases = make_fixture_repo(root)
            commit_fixture_repo(root)
            deck, _ = skill_eval.prepare(root, cases, 17)
            manifest = {
                "schema": 1,
                "fingerprint": deck["fingerprint"],
                "cases_sha256": skill_eval.file_sha256(cases),
                "skill_versions": deck["skill_versions"],
                "source_commit": skill_eval.git_head(root),
                "require_clean": True,
                "neighbor_alternatives": {},
            }
            manifest_path = root / "manifest.json"
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            loaded = skill_eval.read_manifest(manifest_path)
            self.assertEqual(skill_eval.check_manifest(root, cases, deck, loaded), {})

            with self.assertRaisesRegex(ValueError, "cases_sha256"):
                cases.write_text(cases.read_text(encoding="utf-8") + "\n", encoding="utf-8")
                skill_eval.check_manifest(root, cases, deck, loaded)
            cases.write_text(cases.read_text(encoding="utf-8").rstrip() + "\n", encoding="utf-8")

            original = (skill / "helper.txt").read_text(encoding="utf-8")
            (skill / "helper.txt").write_text("v2\n", encoding="utf-8")
            changed, _ = skill_eval.prepare(root, cases, 17)
            with self.assertRaisesRegex(ValueError, "skill_versions"):
                skill_eval.check_manifest(root, cases, changed, loaded)
            (skill / "helper.txt").write_text(original, encoding="utf-8")

            (root / "untracked.txt").write_text("dirty\n", encoding="utf-8")
            dirty, _ = skill_eval.prepare(root, cases, 17)
            with self.assertRaisesRegex(ValueError, "clean Git worktree"):
                skill_eval.check_manifest(root, cases, dirty, loaded)
            (root / "untracked.txt").unlink()

            bad_head = dict(loaded, source_commit="0" * 40)
            with self.assertRaisesRegex(ValueError, "source_commit"):
                skill_eval.check_manifest(root, cases, deck, bad_head)
            bad_schema = dict(loaded, schema=2)
            manifest_path.write_text(json.dumps(bad_schema), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "schema 1"):
                skill_eval.read_manifest(manifest_path)
            for non_integer_schema in (True, 1.0):
                manifest_path.write_text(
                    json.dumps(dict(loaded, schema=non_integer_schema)), encoding="utf-8"
                )
                with self.assertRaisesRegex(ValueError, "schema 1"):
                    skill_eval.read_manifest(manifest_path)
            manifest_path.write_text("{", encoding="utf-8")
            with self.assertRaises(json.JSONDecodeError):
                skill_eval.read_manifest(manifest_path)

    def test_mode_must_match_strict_flags_and_keeps_boolean_receipt(self):
        answers = {"fingerprint": self.deck["fingerprint"], "choices": self.answers}
        compat = skill_eval.score(self.deck, self.cases, answers, mode="compat")
        self.assertEqual(compat["mode"], "compat")
        self.assertFalse(compat["neighbor_strict"])
        self.assertFalse(compat["strict_boundary"])

        strict = skill_eval.score(
            self.deck, self.cases, answers, neighbor_strict=True, strict_boundary=True,
            mode="neighbor_strict+strict_boundary",
        )
        self.assertEqual(strict["mode"], "neighbor_strict+strict_boundary")
        self.assertTrue(strict["neighbor_strict"])
        self.assertTrue(strict["strict_boundary"])
        for kwargs in (
            {"neighbor_strict": True, "mode": "compat"},
            {"strict_boundary": True, "mode": "neighbor_strict"},
            {"neighbor_strict": True, "strict_boundary": True, "mode": "strict_boundary"},
            {"mode": "custom"},
        ):
            with self.assertRaisesRegex(ValueError, "conflicts with strict flags"):
                skill_eval.score(self.deck, self.cases, answers, **kwargs)

        with tempfile.TemporaryDirectory() as tmp:
            answers_path = Path(tmp) / "answers.json"
            answers_path.write_text(json.dumps(answers), encoding="utf-8")

            def run_cli(*args):
                return subprocess.run(
                    [sys.executable, "-B", str(ROOT / "scripts/skill_eval.py"),
                     "--seed", "17", "--answers", str(answers_path), *args],
                    capture_output=True,
                    env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )

            accepted = run_cli("--neighbor-strict", "--mode", "neighbor_strict")
            self.assertEqual(accepted.returncode, 0, accepted.stderr)
            receipt = json.loads(accepted.stdout)
            self.assertEqual(receipt["mode"], "neighbor_strict")
            self.assertTrue(receipt["neighbor_strict"])
            self.assertFalse(receipt["strict_boundary"])
            conflicted = run_cli("--neighbor-strict", "--mode", "compat")
            self.assertEqual(conflicted.returncode, 2)
            self.assertIn(b"conflicts with strict flags", conflicted.stderr)
            export_conflicted = subprocess.run(
                [sys.executable, "-B", str(ROOT / "scripts/skill_eval.py"),
                 "--seed", "17", "--mode", "custom"],
                capture_output=True,
                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            self.assertEqual(export_conflicted.returncode, 2)
            self.assertIn(b"conflicts with strict flags", export_conflicted.stderr)

    def test_cases_manifest_cli_accepts_clean_tree_and_rejects_tamper(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, cases = make_fixture_repo(root)
            commit_fixture_repo(root)
            deck, prepared = skill_eval.prepare(root, cases, 17)
            answers = [
                (1 if kind in ("positive", "boundary") else 0)
                for _, kind, _, _ in prepared
            ]
            answers_path = root / "answers.json"
            answers_path.write_text(json.dumps(dict(fingerprint=deck["fingerprint"], choices=answers)),
                                    encoding="utf-8")
            manifest_path = root / "manifest.json"
            manifest = {
                "schema": 1,
                "fingerprint": deck["fingerprint"],
                "cases_sha256": skill_eval.file_sha256(cases),
                "skill_versions": deck["skill_versions"],
                "source_commit": skill_eval.git_head(root),
                "require_clean": True,
                "neighbor_alternatives": {},
            }
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            run_git(root, "add", "answers.json", "manifest.json")
            run_git(root, "commit", "-q", "-m", "fixture inputs")
            manifest["source_commit"] = skill_eval.git_head(root)
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            run_git(root, "add", "manifest.json")
            run_git(root, "commit", "-q", "-m", "pin source commit")
            deck, prepared = skill_eval.prepare(root, cases, 17)
            manifest["fingerprint"] = deck["fingerprint"]
            manifest["source_commit"] = skill_eval.git_head(root)
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            run_git(root, "add", "manifest.json")
            run_git(root, "commit", "-q", "-m", "pin final manifest")
            deck, prepared = skill_eval.prepare(root, cases, 17)
            # The verified manifest is an external receipt; keep it outside the worktree.
            manifest_path.unlink()
            run_git(root, "commit", "-q", "-am", "remove in-tree manifest")
            deck, prepared = skill_eval.prepare(root, cases, 17)
            manifest["fingerprint"] = deck["fingerprint"]
            manifest["source_commit"] = skill_eval.git_head(root)
            external_manifest = root.parent / f"{root.name}-manifest.json"
            external_manifest.write_text(json.dumps(manifest), encoding="utf-8")
            manifest_path = external_manifest
            self.assertFalse(deck["worktree_dirty"])

            def run_cli():
                return subprocess.run(
                    [sys.executable, "-B", str(ROOT / "scripts/skill_eval.py"),
                     "--catalog", str(root), "--cases", str(cases), "--seed", "17",
                     "--cases-manifest", str(manifest_path), "--answers", str(answers_path),
                     "--neighbor-strict", "--strict-boundary", "--reviewer", "reviewer-1"],
                    capture_output=True,
                    env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )

            clean = run_cli()
            self.assertEqual(clean.returncode, 0, (clean.stdout, clean.stderr))
            result = json.loads(clean.stdout)
            self.assertEqual(result["reviewer"], "reviewer-1")
            self.assertEqual(result["violations"], [])
            manifest["fingerprint"] = "0" * 64
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            tampered = run_cli()
            self.assertEqual(tampered.returncode, 2)
            self.assertIn(b"fingerprint", tampered.stderr)
            external_manifest.unlink()
