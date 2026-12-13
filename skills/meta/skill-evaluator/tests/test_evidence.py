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

    def test_interleaved_candidates_and_filtered_summary(self):
        baseline = self.record("observe", "fail", "defect")["version"]
        self.record("replay", "fail", "baseline red")
        self.version("B")
        b = self.record("replay", "pass", "B green")["version"]
        self.version("C")
        c = self.record("replay", "pass", "C green")["version"]
        self.version("B")
        live = self.record("followup", "pass", "B live")
        self.record("observe", "unknown", "other case", project="other")
        args = ("--project", "demo", "--case", "case-1", "--skill", "example-skill",
                "--criteria-hash", live["criteria"], "--version", b)
        group, = self.invoke("status", *args)["cases"]
        self.assertEqual(len(group["records"]), 5)
        self.assertEqual(group["candidates"], {
            b: {"state": "verified", "baseline": baseline},
            c: {"state": "needs_followup", "baseline": baseline},
        })
        self.assertEqual((group["candidate"], group["state"]), (c, "needs_followup"))
        group.pop("records")
        self.assertEqual(self.invoke("status", "--summary", *args)["cases"], [group])
        for flag in ("--version", "--criteria-hash"):
            self.assertEqual(self.invoke("status", flag, "0" * 64)["cases"], [])
            self.invoke("status", flag, "invalid", ok=False)
        self.record("followup", "fail", "B regression")
        self.record("followup", "pass", "B retry without replay")
        self.version("C")
        self.record("followup", "pass", "C live")
        case, = self.invoke("status", *args)["cases"]
        self.assertEqual(case["candidates"][b]["state"], "needs_change")
        self.assertEqual(case["candidates"][c]["state"], "verified")
        self.assertEqual(case["state"], "needs_change")

    def test_baseline_pass_invalidates_all_dependent_replays(self):
        self.record("observe", "fail", "defect")
        self.record("replay", "fail", "baseline red")
        for body in ("B", "C"):
            self.version(body)
            self.record("replay", "pass", f"{body} green")
        self.version("original")
        self.record("replay", "pass", "not reproducible")
        self.version("B")
        self.record("followup", "pass", "invalid green")
        group, = self.status()
        self.assertFalse(group["baseline_reproduced"])
        self.assertEqual({c["state"] for c in group["candidates"].values()}, {"needs_change"})

    def task(self, arm, task, result, receipt, *metrics, ok=True):
        path = self.root / "task-private.txt"
        path.write_text(receipt, encoding="utf-8")
        source = ("--skill", "example-skill") if arm == "none" else ("--skill-dir", self.skill)
        return self.invoke("task", *source, "--project", "demo", "--criteria", self.criteria,
                           "--arm", arm, "--task", task, "--result", result, "--evidence", path,
                           *metrics, ok=ok)

    def test_task_denominator_pairing_coverage_and_privacy(self):
        self.assertEqual(self.invoke("stats"), {"groups": []})
        self.assertFalse(self.context.exists())
        self.task("none", "t1", "fail", "no skill")
        self.task("baseline", "t1", "unknown", "old")
        self.version("new")
        args = ("candidate", "t1", "pass", "private material", "--corrections", "0",
                "--tokens", "230", "--elapsed-ms", "50", "--tool-calls", "2")
        row = self.task(*args)
        self.assertEqual(self.task(*args), row)
        self.task("candidate", "t1", "fail", "different result", ok=False)
        self.task("candidate", "t2", "pass", "private material", ok=False)
        self.task("candidate", "t2", "unknown", "missing data")
        self.assertEqual(self.status(), [])
        self.record("observe", "fail", "defect only")
        groups = self.invoke("stats", "--skill", "example-skill", "--project", "demo",
                             "--criteria-hash", row["criteria"])["groups"]
        self.assertEqual(len(groups), 3)
        by_arm = {g["arm"]: g for g in groups}
        self.assertEqual(by_arm["none"]["fail"], 1)
        self.assertEqual(by_arm["baseline"]["unknown"], 1)
        candidate = by_arm["candidate"]
        self.assertEqual([candidate[k] for k in ("total", "pass", "fail", "unknown", "paired")],
                         [2, 1, 0, 1, 1])
        for key, value in (("tokens", 230), ("tool_calls", 2), ("elapsed_ms", 50), ("corrections", 0)):
            self.assertEqual(candidate[key], {"count": 1, "sum": value})
            self.assertEqual(by_arm["none"][key], {"count": 0, "sum": None})
        self.assertEqual(self.invoke("stats", "--project", "other"), {"groups": []})
        self.assertEqual(self.invoke("stats", "--criteria-hash", "0" * 64), {"groups": []})
        for path in self.context.rglob("*"):
            if path.is_file():
                self.assertNotIn(b"private material", path.read_bytes())
                self.assertNotIn(b"task-private.txt", path.read_bytes())

    def test_task_rejects_mislabeled_arm_or_invalid_metrics(self):
        for value in ("-1", "1.5", str(2**63)):
            self.task("none", "t1", "pass", "receipt", "--tokens", value, ok=False)
        receipt = self.root / "valid.txt"
        receipt.write_text("actual receipt", encoding="utf-8")
        for arm, option, source in (("none", "--skill-dir", self.skill), ("baseline", "--skill", "example-skill")):
            self.invoke("task", option, source, "--project", "demo", "--criteria", self.criteria,
                        "--arm", arm, "--task", "t1", "--result", "pass", "--evidence", receipt,
                        ok=False)
        self.assertFalse(self.context.exists())

    def test_paired_controls_are_not_pooled_across_versions(self):
        for task in ("t1", "t2", "t3"):
            self.task("none", task, "fail", f"{task} without")
            self.version("baseline")
            self.task("baseline", task, "pass", f"{task} old")
            if task != "t3":
                self.version(f"candidate {task}")
                self.task("candidate", task, "pass", f"{task} new")
        groups = self.invoke("stats", "--paired-only")["groups"]
        self.assertEqual(len(groups), 6)
        self.assertEqual(len({g["candidate_version"] for g in groups}), 2)
        self.assertEqual(len({g["baseline_version"] for g in groups}), 1)
        self.assertTrue(all(g["total"] == g["paired"] == 1 for g in groups))

    def test_reopened_baseline_cannot_reuse_a_previous_live_pass(self):
        self.record("observe", "fail", "first observation")
        self.record("replay", "fail", "first reproduction")
        self.version("B")
        self.record("replay", "pass", "first candidate")
        self.record("followup", "pass", "first live")
        self.assertEqual(self.state(), "verified")
        self.version("original")
        self.record("observe", "fail", "second observation")
        self.record("replay", "fail", "second reproduction")
        self.version("B")
        self.record("replay", "pass", "second candidate")
        self.assertEqual(self.state(), "needs_followup")
        self.record("followup", "pass", "second live")
        self.assertEqual(self.state(), "verified")

    def test_single_candidate_replay_regression_requires_another_live_receipt(self):
        self.record("observe", "fail", "original defect")
        self.record("replay", "fail", "red")
        self.assertEqual(self.invoke("stats"), {"groups": []})
        self.version("candidate")
        self.record("replay", "pass", "green")
        self.record("followup", "pass", "live")
        self.record("replay", "fail", "regression")
        self.record("followup", "pass", "too early")
        self.assertEqual(self.state(), "needs_change")
        self.record("replay", "pass", "green again")
        self.assertEqual(self.state(), "needs_followup")
        self.record("followup", "pass", "live again")
        self.assertEqual(self.state(), "verified")

    def test_historical_baseline_pass_cancels_only_its_own_round(self):
        self.record("observe", "fail", "A observed")
        self.record("replay", "fail", "A red")
        self.version("C")
        c = self.record("replay", "pass", "C green")["version"]
        self.version("D")
        d = self.record("replay", "pass", "D green")["version"]
        self.record("followup", "pass", "D live")
        self.version("B")
        self.record("observe", "fail", "B observed")
        self.version("original")
        self.record("replay", "pass", "A no longer red")
        self.version("C")
        self.record("followup", "pass", "C delayed")
        group, = self.status()
        self.assertEqual(group["candidates"][c]["state"], "needs_change")
        self.assertEqual(group["candidates"][d]["state"], "needs_change")
        self.assertEqual(group["state"], "needs_change")
        self.assertFalse(group["baseline_reproduced"])

    def test_old_red_cannot_be_used_as_a_new_candidate_in_the_same_receipt(self):
        a = self.record("observe", "fail", "A fails")["version"]
        self.record("replay", "fail", "A red")
        self.version("C")
        c = self.record("replay", "pass", "C green")["version"]
        self.version("B")
        b = self.record("observe", "fail", "B fails")["version"]
        self.record("replay", "fail", "B red")
        self.version("D")
        d = self.record("replay", "pass", "D green")["version"]
        self.version("original")
        self.record("replay", "pass", "A recovered")
        self.record("followup", "pass", "late A")
        group, = self.invoke("status", "--summary")["cases"]
        self.assertNotIn(a, group["candidates"])
        self.assertEqual(group["candidates"][c]["state"], "needs_change")
        self.assertEqual((group["candidate"], group["baseline"]), (d, b))
        self.assertEqual(group["state"], "needs_followup")
        self.record("replay", "pass", "A as a candidate against B")
        self.record("followup", "pass", "new A live")
        group, = self.status()
        self.assertEqual(group["candidates"][a], {"state": "verified", "baseline": b})
        self.assertEqual(group["candidates"][d]["state"], "needs_followup")
        self.assertEqual(group["candidates"][c]["state"], "needs_change")

    def test_metric_intersections_require_same_trial_and_versions(self):
        for task, old, new, version in (("t1", 100, None, "B"), ("t2", None, 10, "B"),
                                         ("t3", 0, 3, "C"), ("t4", 5, 0, "C")):
            self.task("none", task, "pass", task + " control", "--corrections", "0")
            for arm, value, body in (("baseline", old, "A"), ("candidate", new, version)):
                self.version(body)
                tokens = () if value is None else ("--tokens", str(value))
                self.task(arm, task, "pass", task + arm, "--corrections", "0", *tokens)
        rows = self.invoke("stats", "--paired-only")["groups"]
        old, = [r for r in rows if r["arm"] == "baseline" and r["tokens"]["sum"] == 100]
        new, = [r for r in rows if r["arm"] == "candidate" and r["tokens"]["sum"] == 10]
        self.assertEqual(old["candidate_version"], new["candidate_version"])
        for row in (old, new):
            self.assertEqual(row["paired"], 2)
            self.assertEqual(row["tokens"]["count"], 1)
            self.assertEqual(row["matched"]["tokens"], {"count": 0, "sum": None})
        pair = [r for r in rows if r["candidate_version"] != old["candidate_version"]]
        self.assertEqual(len(pair), 3)
        for row in pair:
            self.assertEqual(row["matched"]["corrections"], {"count": 2, "sum": 0})
            self.assertEqual(row["matched"]["tokens"], {"count": 0, "sum": None})
            if row["arm"] != "none":
                self.assertEqual(row["matched_versions"]["tokens"],
                                 {"count": 2, "sum": 5 if row["arm"] == "baseline" else 3})
        for row in (old, new):
            self.assertEqual(row["matched_versions"]["tokens"], {"count": 0, "sum": None})

    def test_efficiency_is_matched_per_measure_and_task(self):
        for task in ("a", "b", "c"):
            self.task("none", task, "pass", task + " control")
            self.version("old")
            costs = ("--cost-nanousd", "44058") if task == "a" else ()
            self.task("baseline", task, "pass", task + " old", "--corrections", "1",
                      "--interventions", "1", "--rework-rounds", "2", *costs)
            self.version("new")
            costs = ("--cost-nanousd", "0") if task == "b" else ()
            self.task("candidate", task, "unknown" if task == "b" else "pass", task + " new",
                      "--interventions", "0", "--rework-rounds", "0", *costs)
        groups = {g["arm"]: g for g in self.invoke("stats", "--paired-only")["groups"]}
        old, new = groups["baseline"], groups["candidate"]
        missing = {"count": 0, "sum": None}
        self.assertEqual(old["cost_nanousd"], {"count": 1, "sum": 44058})
        self.assertEqual(new["cost_nanousd"], {"count": 1, "sum": 0})
        for group in (old, new):
            self.assertEqual(group["matched_versions"]["cost_nanousd"], missing)
            self.assertEqual(group["matched"]["rework_rounds"], missing)
        for group, rework, successes in ((old, 6, 0), (new, 0, 2)):
            self.assertEqual(group["matched_versions"]["rework_rounds"], {"count": 3, "sum": rework})
            self.assertEqual(group["matched_versions"]["unattended_pass"], {"count": 2, "sum": successes})
        self.assertEqual(groups["none"]["unattended_pass"], missing)

    def test_efficiency_legacy_read_retry_and_privacy(self):
        old = ("baseline", "first", "pass", "old receipt", "--corrections", "0")
        row = self.task(*old)
        path = self.context / "skill-evolution" / "evidence.sqlite3"
        before = path.read_bytes()
        legacy, = self.invoke("stats")["groups"]
        self.assertEqual(legacy["cost_nanousd"], {"count": 0, "sum": None})
        self.assertEqual(legacy["unattended_pass"], {"count": 0, "sum": None})
        self.assertEqual(path.read_bytes(), before)
        args = ("candidate", "second", "pass", "private scope change", "--scope-changes", "1",
                "--interventions", "1", "--cost-nanousd", "70")
        added = self.task(*args)
        self.assertEqual(self.task(*args), added)
        self.task(*args[:-1], "71", ok=False)
        self.assertEqual(self.task(*old), row)
        groups = {g["arm"]: g for g in self.invoke("stats")["groups"]}
        self.assertEqual(groups["baseline"], legacy)
        new = groups["candidate"]
        self.assertEqual(new["scope_changes"], {"count": 1, "sum": 1})
        self.assertEqual(new["unattended_pass"], {"count": 1, "sum": 0})
        self.assertEqual(new["cost_nanousd"], {"count": 1, "sum": 70})
        self.assertEqual((new["fail"], new["corrections"]["sum"], new["rework_rounds"]["sum"]),
                         (0, None, None))
        self.assertFalse(self.status())
        self.assertNotIn(b"private scope change", path.read_bytes())

    def test_efficiency_rejects_inconsistent_counts_and_version_drift(self):
        for flag in ("--corrections", "--scope-changes"):
            self.task("none", "trial", "pass", "control", "--interventions", "0", flag, "1", ok=False)
        for bad in ("-1", "0.1", str(2**63)):
            self.task("none", "trial", "pass", "control", "--cost-nanousd", bad, ok=False)
        self.task("none", "trial", "pass", "control", "--expected-version", "0" * 64, ok=False)
        self.assertFalse(self.context.exists())
        version = self.task("baseline", "a", "pass", "old")["version"]
        self.task("baseline", "b", "pass", "still old", "--expected-version", version)
        (self.skill / "references").mkdir()
        (self.skill / "references" / "rule.md").write_bytes(b"new rule")
        self.task("baseline", "c", "pass", "unexpected", "--expected-version", version, ok=False)
        group, = self.invoke("stats")["groups"]
        self.assertEqual(group["total"], 2)

    def test_field_recurrence_requires_verified_version_and_new_field_evidence(self):
        self.record("observe", "fail", "issue")
        self.record("replay", "fail", "old red")
        self.version("B")
        version = self.record("replay", "pass", "green")["version"]
        self.version("C")
        self.record("followup", "pass", "another version")
        self.version("B")
        self.record("followup", "pass", "green", ok=False)
        self.assertEqual(self.status()[0]["field"], {})
        self.record("followup", "unknown", "blocked")
        self.record("followup", "pass", "fixed")
        self.record("replay", "pass", "another replay")
        self.record("followup", "pass", "still fixed")
        self.record("observe", "fail", "recurred")
        self.record("observe", "fail", "another failure before next fix")
        case, = self.invoke("status", "--summary")["cases"]
        self.assertEqual(case["state"], "needs_change")
        self.assertEqual(case["field"], {version: {
            "pass": 2, "fail": 1, "unknown": 1, "rechecks": 2, "recurrences": 1,
        }})
