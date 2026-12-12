from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "evidence.py"


class EvidenceTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.context = self.root / "context"
        self.env = dict(os.environ, AGENT_CONTEXT_HOME=str(self.context))
        self.skill = self.root / "example-skill"
        self.skill.mkdir()
        self.criteria = self.root / "criteria.md"
        self.criteria.write_text("Keep the original output intact.\n", encoding="utf-8")
        self.version("original")

    def version(self, body):
        (self.skill / "SKILL.md").write_text(
            f"---\nname: example-skill\ndescription: A test skill.\n---\n{body}\n",
            encoding="utf-8",
        )

    def invoke(self, *args, ok=True):
        run = subprocess.run(
            [sys.executable, "-B", str(SCRIPT), *map(str, args)], cwd=self.root,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            env=self.env, capture_output=True, text=True, encoding="utf-8",
        )
        if ok:
            self.assertEqual(run.returncode, 0, run.stderr)
            return json.loads(run.stdout)
        self.assertNotEqual(run.returncode, 0)
        return run

    def record(self, phase, result, receipt, project="demo", ok=True):
        path = self.root / "receipt.txt"
        path.write_text(receipt, encoding="utf-8")
        return self.invoke(
            "record", "--skill-dir", self.skill, "--project", project, "--case", "case-1",
            "--criteria", self.criteria, "--phase", phase, "--result", result, "--evidence", path,
            ok=ok,
        )

    def status(self):
        return self.invoke('status')['cases']

    def state(self):
        criteria = hashlib.sha256(self.criteria.read_bytes()).hexdigest()
        return next(group['state'] for group in self.status()
                    if group['project'] == 'demo' and group['criteria'] == criteria)

    def test_status_does_not_create_storage(self):
        self.status()
        self.assertFalse(self.context.exists())

    def test_live_recheck_then_reopen(self):
        self.record("observe", "fail", "live defect")
        self.assertEqual(self.state(), "needs_change")
        self.record("replay", "fail", "baseline reproduction")
        self.version("candidate")
        self.record("replay", "pass", "fixture passed")
        self.assertEqual(self.state(), "needs_followup")
        self.record("followup", "unknown", "no live access")
        self.assertEqual(self.state(), "needs_followup")
        self.record("followup", "pass", "live fixed")
        self.assertEqual(self.state(), "verified")
        self.record("followup", "fail", "live regressed")
        self.assertEqual(self.state(), "needs_change")

    def test_replay_must_match_project_criteria_and_version(self):
        self.record("observe", "fail", "live defect")
        self.record("replay", "pass", "same version fixture")
        self.assertEqual(self.state(), "needs_change")
        self.version("candidate")
        self.record("replay", "pass", "other project fixture", project="other")
        self.assertEqual(self.state(), "needs_change")
        self.criteria.write_text("Changed expectations", encoding="utf-8")
        self.record("replay", "pass", "fixture with changed expectations")
        self.assertNotIn("verified", {group['state'] for group in self.status()})
        self.criteria.write_text("Keep the original output intact.\n", encoding="utf-8")
        self.record("replay", "fail", "candidate fixture fails")
        self.assertEqual(self.state(), "needs_change")
        self.record("replay", "pass", "candidate fixture passes")
        self.version("another candidate")
        self.record("followup", "pass", "live result for other revision")
        self.assertNotEqual(self.state(), "verified")

    def test_private_receipts_and_idempotent_retry(self):
        marker = "private material that stays in the fixture"
        self.record("observe", "fail", marker)
        previous = self.status()
        self.record("observe", "fail", marker)
        self.assertEqual(self.status(), previous)
        self.record("replay", "fail", "baseline reproduction")
        self.version("candidate")
        self.record("replay", "pass", "unique candidate receipt")
        self.record("followup", "pass", "unique candidate receipt", ok=False)
        self.assertEqual(self.state(), "needs_followup")
        self.assertNotIn(marker, json.dumps(self.status()))
        for file in self.context.rglob("*"):
            if file.is_file():
                self.assertNotIn(marker.encode(), file.read_bytes())
                self.assertNotIn(b"receipt.txt", file.read_bytes())

    def test_concurrent_retries_create_one_receipt(self):
        evidence = self.root / "same-receipt.txt"
        evidence.write_text("concurrent receipt", encoding="utf-8")
        args = ("record", "--skill-dir", self.skill, "--project", "demo", "--case", "case-1",
                "--criteria", self.criteria, "--phase", "observe", "--result", "fail",
                "--evidence", evidence)
        with ThreadPoolExecutor(max_workers=4) as workers:
            created = list(workers.map(lambda _: self.invoke(*args), range(4)))
        self.assertEqual(created, [created[0]] * 4)
        self.assertEqual(self.status()[0]["records"], [created[0]])

    def test_empty_material_is_rejected_without_storage(self):
        for blank in ("", " \n\t"):
            with self.subTest(blank=blank):
                self.record("observe", "fail", blank, ok=False)
        self.criteria.write_text("", encoding="utf-8")
        self.record("observe", "fail", "unique candidate receipt", ok=False)
        self.assertFalse(self.context.exists())

    def test_new_candidate_needs_its_own_live_recheck(self):
        baseline = self.record("observe", "fail", "defect")["version"]
        self.record("replay", "fail", "baseline reproduction")
        self.version("first candidate")
        first = self.record("replay", "pass", "first replay")["version"]
        self.record("followup", "pass", "first live pass")
        group, = self.status()
        self.assertEqual((group["state"], group["baseline"], group["candidate"]),
                         ("verified", baseline, first))
        self.version("second candidate")
        second = self.record("replay", "pass", "second replay")["version"]
        self.assertNotEqual(first, second)
        group, = self.status()
        self.assertEqual((group["state"], group["candidate"]), ("needs_followup", second))

    def test_candidate_requires_fresh_baseline_replay_before_its_pass(self):
        self.record("observe", "fail", "defect")
        self.version("candidate")
        self.record("replay", "fail", "wrong version red")
        self.record("replay", "pass", "candidate green too early")
        self.record("followup", "pass", "early live pass")
        self.assertEqual(self.state(), "needs_change")
        self.version("original")
        self.record("replay", "fail", "correct baseline red")
        self.version("candidate")
        self.record("followup", "pass", "old green cannot count")
        self.assertEqual(self.state(), "needs_change")
        self.record("replay", "pass", "green after red")
        self.record("followup", "pass", "fixed live")
        self.assertEqual(self.state(), "verified")
        self.record("followup", "fail", "regression")
        self.version("next candidate")
        self.record("replay", "pass", "green after regression")
        self.record("followup", "pass", "live after regression")
        self.assertEqual(self.state(), "needs_change")
