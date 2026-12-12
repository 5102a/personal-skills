from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "evidence.py"


class ObservationTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.skill = self.root / "sample"
        self.skill.mkdir()
        (self.skill / "SKILL.md").write_text("old", encoding="utf-8")
        self.context = self.root / "state"
        self.path = self.context / "skill-evolution" / "evidence.sqlite3"
        self.criteria = self.root / "criteria"
        self.criteria.write_bytes(b"frozen")
        self.receipt = self.root / "private-file"
        self.receipt.write_bytes(b"private material")

    def invoke(self, *args, fail=False):
        proc = subprocess.run(
            [sys.executable, "-I", "-B", str(SCRIPT), *map(str, args)], cwd=self.root,
            env=dict(os.environ, AGENT_CONTEXT_HOME=str(self.context)),
            capture_output=True, text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if fail:
            self.assertNotEqual(proc.returncode, 0)
            self.assertNotIn("Traceback", proc.stderr)
            return
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def observe(self, project="alpha", owner="skill", *extra, fail=False):
        return self.invoke("observe", "--skill-dir", self.skill, "--project", project,
                           "--case", "missing", "--criteria", self.criteria, "--evidence", self.receipt,
                           "--owner", owner, "--cause", "routing", "--recheck", "fresh-session",
                           "--kind", "miss", *extra, fail=fail)

    def record(self, phase, result, detail):
        self.receipt.write_text(detail, encoding="utf-8")
        return self.invoke("record", "--skill-dir", self.skill, "--project", "alpha",
                           "--case", "missing", "--criteria", self.criteria, "--evidence", self.receipt,
                           "--phase", phase, "--result", result)

    def test_review_is_read_only_and_unattributed_findings_are_separate(self):
        self.assertEqual(self.invoke("review")["observations"], [])
        self.assertFalse(self.context.exists())
        for owner in ("project", "environment", "authorization", "unknown"):
            self.observe(owner, owner)
        self.assertEqual(self.invoke("status")["cases"], [])
        pending, = self.invoke("review", "--owner", "unknown")["observations"]
        self.assertEqual(pending["state"], "unresolved")
        self.assertEqual(pending["trigger"], "unknown")
        self.assertEqual(pending["recheck"], "fresh-session")
        self.assertTrue(all(row["state"] == "external" for row in
                            self.invoke("review")["observations"] if row["owner"] != "unknown"))

    def test_concurrent_retry_conflict_and_cross_project_lookup(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            receipts = list(pool.map(lambda _: self.observe(), range(4)))
        self.assertEqual(receipts, [receipts[0]] * 4)
        self.observe("alpha", "project", fail=True)
        self.observe("alpha", "skill", "--priority", "high", fail=True)
        self.observe("beta", "skill", "--priority", "high", "--trigger", "explicit")
        rows = self.invoke("review", "--cause", "routing")["observations"]
        self.assertEqual([row["project"] for row in rows], ["beta", "alpha"])
        self.assertEqual(self.invoke("review", "--cause", "other")["observations"], [])
        self.assertEqual(len(self.invoke("status", "--project", "alpha")["cases"][0]["records"]), 1)
        data = self.path.read_bytes()
        for marker in (b"private material", b"private-file", str(self.root).encode()):
            self.assertNotIn(marker, data)
        self.observe("gamma", "skill", "--recheck", "../raw", fail=True)

    def test_recheck_requires_fresh_chain_and_matching_version(self):
        self.observe()
        self.record("replay", "fail", "red")
        (self.skill / "SKILL.md").write_text("new", encoding="utf-8")
        self.record("replay", "pass", "green")
        pending, = self.invoke("review", "--state", "needs_followup")["observations"]
        self.assertEqual(pending["project"], "alpha")
        self.assertNotEqual(pending["candidate"], pending["version"])
        self.record("followup", "pass", "live")
        self.assertEqual(self.invoke("review")["observations"][0]["state"], "verified")
        self.record("followup", "fail", "regression")
        self.assertEqual(self.invoke("review")["observations"][0]["state"], "needs_change")
        self.receipt.write_bytes(b"new investigation")
        self.observe("alpha", "environment")
        self.assertEqual(self.invoke("review")["observations"][0]["state"], "external")
        self.assertEqual(self.invoke("review", "--owner", "skill")["observations"], [])
        self.receipt.write_bytes(b"fresh observation")
        self.observe()
        self.record("followup", "pass", "late")
        self.assertEqual(self.invoke("review")["observations"][0]["state"], "needs_change")

    def test_legacy_rows_are_not_relabelled_and_backup_can_be_restored(self):
        self.record("observe", "fail", "legacy")
        prior = self.invoke("status")
        self.assertEqual(self.invoke("review")["observations"], [])
        backup = self.root / "before.db"
        with closing(sqlite3.connect(self.path)) as db, closing(sqlite3.connect(backup)) as dest:
            db.backup(dest)
        self.observe(fail=True)
        self.assertEqual(self.invoke("review")["observations"], [])
        self.receipt.write_bytes(b"another observation")
        self.observe("beta")
        self.assertEqual(self.invoke("status", "--project", "alpha"), prior)
        self.context = self.root / "restored"
        target = self.context / "skill-evolution" / "evidence.sqlite3"
        target.parent.mkdir(parents=True)
        with closing(sqlite3.connect(backup)) as src, closing(sqlite3.connect(target)) as dest:
            src.backup(dest)
            self.assertEqual(dest.execute("PRAGMA integrity_check").fetchone(), ("ok",))
        self.assertEqual(self.invoke("status"), prior)
        self.assertEqual(self.invoke("review")["observations"], [])

    def test_review_preserves_dependencies_before_the_latest_observation(self):
        self.observe()
        self.record("replay", "fail", "old red")
        (self.skill / "SKILL.md").write_text("C", encoding="utf-8")
        self.record("replay", "pass", "old green")
        (self.skill / "SKILL.md").write_text("B", encoding="utf-8")
        self.receipt.write_bytes(b"B observation")
        baseline = self.observe()["version"]
        self.record("replay", "fail", "B red")
        (self.skill / "SKILL.md").write_text("D", encoding="utf-8")
        candidate = self.record("replay", "pass", "D green")["version"]
        (self.skill / "SKILL.md").write_text("old", encoding="utf-8")
        self.record("replay", "pass", "old red withdrawn")
        (self.skill / "SKILL.md").write_text("D", encoding="utf-8")
        self.record("followup", "pass", "D live")
        case, = self.invoke("status", "--summary")["cases"]
        current, = self.invoke("review")["observations"]
        for item in (case, current):
            self.assertEqual((item["baseline"], item["candidate"], item["state"]),
                             (baseline, candidate, "verified"))
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM records WHERE evidence=?", (current["evidence"],))
        self.invoke("review", fail=True)

    def submit(self, project, phase, *, case="missing", fail=False):
        common = ("--skill-dir", self.skill, "--project", project, "--criteria", self.criteria,
                  "--evidence", self.receipt, "--result", "pass")
        if phase == "task":
            return self.invoke("task", *common, "--task", "t1", "--arm", "candidate", fail=fail)
        return self.invoke("record", *common, "--case", case, "--phase", phase, fail=fail)

    def test_replay_and_followup_are_not_portable_between_projects_or_cases(self):
        for project in ("alpha", "beta"):
            (self.skill / "SKILL.md").write_text("old", encoding="utf-8")
            self.receipt.write_text("shared lead", encoding="utf-8")
            self.observe(project)
            self.receipt.write_text("red " + project, encoding="utf-8")
            self.invoke("record", "--skill-dir", self.skill, "--project", project, "--case", "missing",
                        "--criteria", self.criteria, "--evidence", self.receipt, "--phase", "replay",
                        "--result", "fail")
            (self.skill / "SKILL.md").write_text("candidate", encoding="utf-8")
            self.receipt.write_text("green " + project, encoding="utf-8")
            self.submit(project, "replay")
        self.submit("alpha", "replay", case="other", fail=True)
        self.submit("alpha", "task", fail=True)
        self.receipt.write_bytes(b"first live")
        first = self.submit("alpha", "followup")
        self.assertEqual(first, self.submit("alpha", "followup"))
        self.submit("beta", "followup", fail=True)
        self.submit("alpha", "followup", case="other", fail=True)
        self.submit("beta", "task", fail=True)
        self.observe("gamma", "unknown", fail=True)
        self.assertEqual(self.invoke("stats"), {"groups": []})
        self.assertEqual(self.invoke("review", "--state", "needs_followup")["observations"][0]["project"],
                         "beta")
        self.receipt.write_bytes(b"independent live")
        self.submit("beta", "followup")
        self.assertEqual(len(self.invoke("review", "--state", "verified")["observations"]), 2)

    def test_tasks_and_observations_cannot_supply_each_others_receipts(self):
        self.observe("alpha", "unknown")
        self.submit("beta", "task", fail=True)
        self.submit("beta", "replay", fail=True)
        self.receipt.write_bytes(b"normal task")
        first = self.submit("beta", "task")
        self.assertEqual(first, self.submit("beta", "task"))
        self.submit("alpha", "task", fail=True)
        self.submit("alpha", "replay", fail=True)
        self.submit("alpha", "followup", fail=True)
        self.observe("gamma", "skill", fail=True)
        self.assertEqual(self.invoke("status"), {"cases": []})
