import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/skills_lifecycle.py"


def digest(label):
    return hashlib.sha256(label.encode("utf-8")).hexdigest()


def run_cli(*args, env=None, stdin=None):
    merged = dict(os.environ)
    if env:
        for key, value in env.items():
            if value is None:
                merged.pop(key, None)
            else:
                merged[key] = value
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPT), *args],
        input=stdin,
        capture_output=True,
        env=merged,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


class LifecycleFixture(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tmp = Path(directory.name)
        self.state = self.tmp / "state.json"
        self.counter = 0

    def input_file(self, payload):
        self.counter += 1
        return write_json(self.tmp / f"input-{self.counter}.json", payload)

    def invoke(self, command, payload, stateful=True, extra=()):
        args = [command]
        if stateful:
            args += ["--state", str(self.state)]
        args += ["--input", str(self.input_file(payload)), "--json", *extra]
        result = run_cli(*args)
        stdout = result.stdout.decode("utf-8")
        stderr = result.stderr.decode("utf-8")
        parsed = json.loads(stdout) if stdout.strip() else None
        return result.returncode, parsed, stdout, stderr

    def read_state(self):
        return json.loads(self.state.read_text(encoding="utf-8"))

    def state_bytes(self):
        return self.state.read_bytes()

    def register_payload(self, name="demo-skill", version="1.0.0", owner="team-alpha"):
        return {
            "action": "register",
            "name": name,
            "owner": owner,
            "trigger_boundary": {
                "trigger": "when a synthetic task needs the demo workflow",
                "do_not_trigger": "when the task is unrelated to the demo workflow",
            },
            "positive_examples": ["synthetic positive case"],
            "negative_examples": ["synthetic negative case"],
            "review_cycle_days": 30,
            "invalidation_conditions": ["synthetic dependency is removed"],
            "executable_validation": "python -B scripts/demo_check.py",
            "initial_version": {"version": version, "fingerprint": digest("v1")},
        }

    def register(self, name="demo-skill", version="1.0.0", owner="team-alpha"):
        rc, payload, _, stderr = self.invoke("lifecycle", self.register_payload(name, version, owner))
        self.assertEqual(rc, 0, stderr)
        self.assertTrue(payload["ok"])
        return payload

    def sample(self, sample_id, kind, base, candidate):
        return {"id": sample_id, "kind": kind, "base": base, "candidate": candidate}

    def evaluate_payload(self, samples=None, version="1.1.0", review_result="pass", skill="demo-skill"):
        if samples is None:
            samples = [
                self.sample("F1", "original_failure", "fail", "pass"),
                self.sample("E1", "existing", "pass", "pass"),
                self.sample("N1", "neighbor", "pass", "pass"),
            ]
        return {
            "skill": skill,
            "samples_version": "suite-1",
            "samples": samples,
            "review": {"result": review_result, "reviewer": "independent-reviewer"},
            "candidate": {"version": version, "fingerprint": digest(version)},
        }

    def conditions(self):
        return {
            "task": "synthetic task",
            "acceptance_criteria": "synthetic acceptance criteria",
            "client": "synthetic-client",
            "model": "synthetic-model",
            "permissions": "read-only synthetic sandbox",
            "initial_data": "synthetic fixture data",
            "irreversible": False,
        }

    def compare_payload(self, base=None, candidate=None, samples=None, base_conditions=None,
                        candidate_conditions=None, isolated=True, review_result="pass"):
        conditions = self.conditions()
        if base is None:
            base = {"F1": "fail", "E1": "pass", "N1": "pass"}
        if candidate is None:
            candidate = {"F1": "pass", "E1": "pass", "N1": "pass"}
        if samples is None:
            samples = [
                {"id": "F1", "kind": "original_failure"},
                {"id": "E1", "kind": "existing"},
                {"id": "N1", "kind": "neighbor"},
            ]
        return {
            "skill": "demo-skill",
            "samples_version": "suite-1",
            "conditions": conditions,
            "isolated": isolated,
            "base": {
                "version": "1.0.0",
                "conditions": base_conditions if base_conditions is not None else dict(conditions),
                "results": base,
            },
            "candidate": {
                "version": "1.1.0",
                "conditions": candidate_conditions if candidate_conditions is not None else dict(conditions),
                "results": candidate,
            },
            "samples": samples,
            "review": {"result": review_result, "reviewer": "independent-reviewer"},
        }

    def approve_candidate(self, version="1.1.0"):
        self.register()
        rc, payload, _, stderr = self.invoke("evaluate", self.evaluate_payload(version=version))
        self.assertEqual(rc, 0, stderr)
        self.assertEqual(payload["verdict"], "approved")
        return payload

    def distribute_payload(self, field_verification=None, targets=None):
        payload = {
            "skill": "demo-skill",
            "version": "1.1.0",
            "fingerprint": digest("1.1.0"),
            "targets": targets if targets is not None else [
                {"device": "device-a", "client": "synthetic-client", "authorized": True}
            ],
        }
        if field_verification is not None:
            payload["field_verification"] = field_verification
        return payload

    def regress_payload(self, problem_version="1.1.0", sample_id="F1", reverify=None, skill="demo-skill"):
        payload = {
            "skill": skill,
            "problem_version": problem_version,
            "sample_id": sample_id,
            "evidence": "synthetic recurrence observed on a later task",
            "date": "2026-01-10",
        }
        if reverify is not None:
            payload["reverify"] = reverify
        return payload

    def review_payload(self, proposed="keep", calls=5, overlap=None, **extra):
        payload = {
            "action": "review",
            "skill": "demo-skill",
            "date": "2026-01-15",
            "usage": {"calls": calls, "window_days": 90},
            "overlap_with": overlap if overlap is not None else [],
            "proposed": proposed,
        }
        payload.update(extra)
        return payload


class Admit03Test(LifecycleFixture):
    def test_regression_blocks_candidate_and_records_versions(self):
        self.register()
        before = self.state_bytes()
        payload = self.evaluate_payload(samples=[
            self.sample("F1", "original_failure", "fail", "pass"),
            self.sample("E1", "existing", "pass", "pass"),
            self.sample("N1", "neighbor", "pass", "fail"),
        ])
        rc, result, _, stderr = self.invoke("evaluate", payload)
        self.assertEqual(rc, 1, stderr)
        self.assertFalse(result["ok"])
        self.assertEqual(result["verdict"], "blocked")
        self.assertEqual(result["effective_version"], "1.0.0")
        self.assertIn("N1", [item["sample"] for item in result["regressions"]])
        self.assertEqual(result["regressions"][0]["reason"], "neighbor_misused")
        self.assertIn("neighbor_misused", [item["code"] for item in result["violations"]])
        state = self.read_state()
        self.assertNotEqual(before, self.state_bytes())
        skill = state["skills"]["demo-skill"]
        self.assertEqual(skill["effective_version"], "1.0.0")
        self.assertNotIn("1.1.0", skill["versions"])
        record = state["evaluations"][-1]
        self.assertEqual(record["result"], "blocked")
        self.assertEqual(record["base_version"], "1.0.0")
        self.assertEqual(record["candidate_version"], "1.1.0")
        self.assertEqual(record["samples_version"], "suite-1")
        self.assertEqual(record["review"]["result"], "pass")
        self.assertEqual(record["effective_version_after"], "1.0.0")
        self.assertEqual(record["regressions"][0]["sample"], "N1")

    def test_existing_regression_is_named(self):
        self.register()
        payload = self.evaluate_payload(samples=[
            self.sample("F1", "original_failure", "fail", "pass"),
            self.sample("E1", "existing", "pass", "fail"),
        ])
        rc, result, _, _ = self.invoke("evaluate", payload)
        self.assertEqual(rc, 1)
        self.assertEqual(result["regressions"][0]["reason"], "existing_regression")
        self.assertEqual(result["regressions"][0]["sample"], "E1")

    def test_unfixed_unobserved_and_failed_review_are_blocked(self):
        self.register()
        cases = [
            ([self.sample("F1", "original_failure", "fail", "fail")], "pass", "original_failure_not_fixed"),
            ([self.sample("F1", "original_failure", "fail", "unknown")], "pass", "unobserved_sample"),
            ([self.sample("F1", "original_failure", "fail", "pass")], "fail", "review_not_passed"),
            ([self.sample("E1", "existing", "pass", "pass")], "pass", "no_original_failure_fixed"),
        ]
        for samples, review_result, expected in cases:
            with self.subTest(expected=expected):
                rc, result, _, _ = self.invoke(
                    "evaluate", self.evaluate_payload(samples=samples, review_result=review_result)
                )
                self.assertEqual(rc, 1)
                self.assertEqual(result["verdict"], "blocked")
                self.assertIn(expected, [item["code"] for item in result["violations"]])
                self.assertEqual(self.read_state()["skills"]["demo-skill"]["effective_version"], "1.0.0")

    def test_clean_candidate_is_promoted_with_version_history(self):
        self.register()
        rc, result, _, stderr = self.invoke("evaluate", self.evaluate_payload())
        self.assertEqual(rc, 0, stderr)
        self.assertTrue(result["ok"])
        self.assertEqual(result["verdict"], "approved")
        self.assertEqual(result["previous_effective_version"], "1.0.0")
        self.assertEqual(result["effective_version"], "1.1.0")
        state = self.read_state()
        skill = state["skills"]["demo-skill"]
        self.assertEqual(skill["effective_version"], "1.1.0")
        self.assertEqual(skill["verified_version"], "1.1.0")
        self.assertEqual(skill["versions"]["1.0.0"]["status"], "superseded")
        self.assertEqual(skill["versions"]["1.1.0"]["status"], "verified")
        self.assertEqual(skill["versions"]["1.1.0"]["fingerprint"], digest("1.1.0"))
        record = state["evaluations"][-1]
        self.assertEqual(record["result"], "approved")
        self.assertEqual(record["fixed_samples"], ["F1"])
        self.assertEqual(record["effective_version_after"], "1.1.0")

    def test_fixed_candidate_passes_the_same_suite_after_block(self):
        self.register()
        bad = self.evaluate_payload(samples=[
            self.sample("F1", "original_failure", "fail", "pass"),
            self.sample("E1", "existing", "pass", "fail"),
        ])
        rc, _, _, _ = self.invoke("evaluate", bad)
        self.assertEqual(rc, 1)
        fixed = self.evaluate_payload(samples=[
            self.sample("F1", "original_failure", "fail", "pass"),
            self.sample("E1", "existing", "pass", "pass"),
        ])
        rc, result, _, stderr = self.invoke("evaluate", fixed)
        self.assertEqual(rc, 0, stderr)
        self.assertEqual(result["verdict"], "approved")
        state = self.read_state()
        self.assertEqual([entry["result"] for entry in state["evaluations"]], ["blocked", "approved"])
        self.assertEqual(state["skills"]["demo-skill"]["effective_version"], "1.1.0")

    def test_evaluate_rejects_unknown_skill_and_same_version_conflict(self):
        self.register()
        before = self.state_bytes()
        rc, result, _, _ = self.invoke("evaluate", self.evaluate_payload(skill="missing-skill"))
        self.assertEqual(rc, 1)
        self.assertEqual(result["code"], "unknown_skill")
        self.assertEqual(before, self.state_bytes())
        rc, result, _, _ = self.invoke("evaluate", self.evaluate_payload(version="1.0.0"))
        self.assertEqual(rc, 1)
        self.assertEqual(result["code"], "candidate_version_conflict")
        self.assertEqual(before, self.state_bytes())


class Loop02CompareTest(LifecycleFixture):
    def test_isolated_comparison_passes_with_fixed_conditions(self):
        rc, result, _, stderr = self.invoke("compare", self.compare_payload(), stateful=False)
        self.assertEqual(rc, 0, stderr)
        self.assertTrue(result["ok"])
        self.assertEqual(result["verdict"], "improved")
        self.assertEqual(result["violations"], [])
        self.assertEqual(result["base_failed"], ["F1"])
        self.assertEqual(result["fixed"], ["F1"])
        self.assertEqual(result["preserved"], ["E1", "N1"])
        self.assertRegex(result["conditions_fingerprint"], r"^[0-9a-f]{64}$")
        self.assertEqual(result["base_version"], "1.0.0")
        self.assertEqual(result["candidate_version"], "1.1.0")

    def test_changed_acceptance_criteria_is_fail_closed(self):
        payload = self.compare_payload()
        payload["candidate"]["conditions"]["acceptance_criteria"] = "relaxed criteria"
        rc, result, _, _ = self.invoke("compare", payload, stateful=False)
        self.assertEqual(rc, 1)
        self.assertEqual(result["verdict"], "blocked")
        violation = next(v for v in result["violations"] if v["code"] == "standard_changed")
        self.assertEqual(violation["side"], "candidate")
        self.assertIn("acceptance_criteria", violation["keys"])

    def test_omitted_failed_sample_and_missing_sample_are_blocked(self):
        payload = self.compare_payload(
            samples=[{"id": "E1", "kind": "existing"}, {"id": "N1", "kind": "neighbor"}]
        )
        rc, result, _, _ = self.invoke("compare", payload, stateful=False)
        self.assertEqual(rc, 1)
        codes = [v["code"] for v in result["violations"]]
        self.assertIn("omitted_failed_sample", codes)
        self.assertIn("undeclared_sample", codes)

        payload = self.compare_payload()
        del payload["candidate"]["results"]["E1"]
        rc, result, _, _ = self.invoke("compare", payload, stateful=False)
        self.assertEqual(rc, 1)
        self.assertIn("missing_sample", [v["code"] for v in result["violations"]])

    def test_regression_neighbor_misuse_and_unobserved_are_blocked(self):
        payload = self.compare_payload()
        payload["candidate"]["results"]["E1"] = "fail"
        payload["candidate"]["results"]["N1"] = "fail"
        rc, result, _, _ = self.invoke("compare", payload, stateful=False)
        self.assertEqual(rc, 1)
        codes = [v["code"] for v in result["violations"]]
        self.assertIn("existing_regression", codes)
        self.assertIn("neighbor_misused", codes)

        payload = self.compare_payload()
        payload["candidate"]["results"]["F1"] = "unknown"
        rc, result, _, _ = self.invoke("compare", payload, stateful=False)
        self.assertEqual(rc, 1)
        self.assertIn("unobserved_sample", [v["code"] for v in result["violations"]])

    def test_base_must_reproduce_and_irreversible_needs_isolation(self):
        payload = self.compare_payload(
            base={"F1": "pass", "E1": "pass", "N1": "pass"},
        )
        rc, result, _, _ = self.invoke("compare", payload, stateful=False)
        self.assertEqual(rc, 1)
        self.assertIn("base_not_reproduced", [v["code"] for v in result["violations"]])

        payload = self.compare_payload(isolated=False)
        payload["conditions"]["irreversible"] = True
        payload["base"]["conditions"]["irreversible"] = True
        payload["candidate"]["conditions"]["irreversible"] = True
        rc, result, _, _ = self.invoke("compare", payload, stateful=False)
        self.assertEqual(rc, 1)
        self.assertIn("isolation_required", [v["code"] for v in result["violations"]])

    def test_compare_validation_errors_exit_two(self):
        payload = self.compare_payload()
        del payload["conditions"]["client"]
        rc, result, _, stderr = self.invoke("compare", payload, stateful=False)
        self.assertEqual(rc, 2)
        self.assertFalse(result["ok"])
        self.assertEqual(result["exit_code"], 2)
        self.assertEqual(result["error"]["code"], "missing_field")
        self.assertTrue(stderr.startswith("error:"))
        payload = self.compare_payload()
        payload["candidate"]["results"]["F1"] = "maybe"
        rc, _, _, stderr = self.invoke("compare", payload, stateful=False)
        self.assertEqual(rc, 2)
        self.assertTrue(stderr.startswith("error:"))


class Loop03DistributeTest(LifecycleFixture):
    def test_offline_replay_stays_pending_field_verify(self):
        self.approve_candidate()
        rc, result, _, stderr = self.invoke("distribute", self.distribute_payload(
            field_verification={"mode": "offline_replay", "observed_real_task": True, "result": "pass"}
        ))
        self.assertEqual(rc, 0, stderr)
        self.assertTrue(result["ok"])
        self.assertEqual(result["field_status"], "pending_field_verify")
        self.assertFalse(result["closed"])
        self.assertIn("observed_real_task", result["ignored_claims"])
        state = self.read_state()
        entry = state["distributions"][-1]
        self.assertEqual(entry["version"], "1.1.0")
        self.assertEqual(entry["fingerprint"], digest("1.1.0"))
        self.assertEqual(entry["field_status"], "pending_field_verify")
        self.assertFalse(entry["closed"])
        self.assertEqual(state["skills"]["demo-skill"]["effective_version"], "1.1.0")

    def test_distribution_requires_effective_version_authorization_and_fingerprint(self):
        self.approve_candidate()
        before = self.state_bytes()
        payload = self.distribute_payload(targets=[
            {"device": "device-a", "client": "synthetic-client", "authorized": False}
        ])
        rc, result, _, _ = self.invoke("distribute", payload)
        self.assertEqual(rc, 1)
        self.assertEqual(result["code"], "unauthorized_target")
        self.assertEqual(before, self.state_bytes())

        payload = self.distribute_payload()
        payload["version"] = "1.0.0"
        rc, result, _, _ = self.invoke("distribute", payload)
        self.assertEqual(rc, 1)
        self.assertEqual(result["code"], "version_not_effective")

        payload = self.distribute_payload()
        payload["fingerprint"] = digest("other")
        rc, result, _, _ = self.invoke("distribute", payload)
        self.assertEqual(rc, 1)
        self.assertEqual(result["code"], "fingerprint_mismatch")
        self.assertEqual(before, self.state_bytes())

    def test_field_verification_requires_complete_real_observations(self):
        self.approve_candidate()
        incomplete = {
            "mode": "field",
            "observations": [
                {
                    "device": "device-b",
                    "client": "synthetic-client",
                    "new_session": True,
                    "no_original_context": True,
                    "real_task": True,
                    "different_device": True,
                    "loaded_fingerprint": digest("1.1.0"),
                    "task_result": "fail",
                }
            ],
        }
        rc, result, _, _ = self.invoke("distribute", self.distribute_payload(field_verification=incomplete))
        self.assertEqual(rc, 0)
        self.assertEqual(result["field_status"], "pending_field_verify")
        self.assertFalse(result["closed"])
        self.assertTrue(result["unmet"])

        complete = {
            "mode": "field",
            "observations": [
                {
                    "device": "device-b",
                    "client": "synthetic-client",
                    "new_session": True,
                    "no_original_context": True,
                    "real_task": True,
                    "different_device": True,
                    "loaded_fingerprint": digest("1.1.0"),
                    "task_result": "pass",
                }
            ],
        }
        rc, result, _, _ = self.invoke("distribute", self.distribute_payload(field_verification=complete))
        self.assertEqual(rc, 0)
        self.assertEqual(result["field_status"], "verified")
        self.assertTrue(result["closed"])


class Loop04RegressTest(LifecycleFixture):
    def test_recurrence_reopens_issue_pauses_and_restores_verified_version(self):
        self.approve_candidate()
        rc, result, _, stderr = self.invoke("regress", self.regress_payload())
        self.assertEqual(rc, 0, stderr)
        self.assertTrue(result["ok"])
        self.assertEqual(result["issue_id"], "issue-1")
        self.assertFalse(result["reopened"])
        self.assertEqual(result["paused_version"], "1.1.0")
        self.assertEqual(result["restored_version"], "1.0.0")
        self.assertEqual(result["effective_version"], "1.0.0")
        state = self.read_state()
        self.assertEqual(len(state["skills"]), 1)
        skill = state["skills"]["demo-skill"]
        self.assertEqual(skill["effective_version"], "1.0.0")
        self.assertEqual(skill["verified_version"], "1.0.0")
        self.assertEqual(skill["status"], "active")
        self.assertEqual(skill["versions"]["1.1.0"]["status"], "paused")
        self.assertEqual(skill["versions"]["1.0.0"]["status"], "verified")
        issue = state["issues"][0]
        self.assertEqual(issue["status"], "open")
        self.assertEqual(issue["sample_id"], "F1")
        self.assertEqual(issue["recurrences"], ["rec-1"])
        self.assertEqual(state["recurrences"][-1]["evidence"], "synthetic recurrence observed on a later task")

    def test_second_recurrence_reopens_same_issue_without_duplicate_skill(self):
        self.approve_candidate()
        rc, first, _, _ = self.invoke(
            "regress", self.regress_payload(reverify={"result": "pass", "keep_change": True, "note": "synthetic reverify"})
        )
        self.assertEqual(rc, 0)
        state = self.read_state()
        self.assertEqual(state["issues"][0]["status"], "closed")
        self.assertEqual(state["recurrences"][-1]["reverify"]["keep_change"], True)
        rc, second, _, stderr = self.invoke("regress", self.regress_payload())
        self.assertEqual(rc, 0, stderr)
        self.assertTrue(second["reopened"])
        self.assertEqual(second["issue_id"], first["issue_id"])
        state = self.read_state()
        self.assertEqual(len(state["issues"]), 1)
        self.assertEqual(len(state["skills"]), 1)
        self.assertEqual(state["issues"][0]["status"], "open")
        self.assertEqual(state["issues"][0]["recurrences"], ["rec-1", "rec-2"])
        self.assertGreaterEqual(state["issues"][0]["reopened_count"], 1)

    def test_reverify_keep_change_false_retires_problem_version(self):
        self.approve_candidate()
        rc, result, _, _ = self.invoke(
            "regress", self.regress_payload(reverify={"result": "pass", "keep_change": False, "note": "synthetic rollback"})
        )
        self.assertEqual(rc, 0)
        self.assertEqual(result["reverify"]["keep_change"], False)
        state = self.read_state()
        skill = state["skills"]["demo-skill"]
        self.assertEqual(skill["versions"]["1.1.0"]["status"], "retired")
        self.assertEqual(skill["effective_version"], "1.0.0")
        self.assertEqual(state["issues"][0]["status"], "closed")

    def test_recurrence_for_unknown_skill_or_version_is_rejected_without_writes(self):
        self.register()
        before = self.state_bytes()
        rc, result, _, _ = self.invoke("regress", self.regress_payload(skill="unknown-skill"))
        self.assertEqual(rc, 1)
        self.assertEqual(result["code"], "unknown_skill")
        self.assertEqual(before, self.state_bytes())
        self.assertEqual(list(self.read_state()["skills"]), ["demo-skill"])
        rc, result, _, _ = self.invoke("regress", self.regress_payload(problem_version="9.9.9"))
        self.assertEqual(rc, 1)
        self.assertEqual(result["code"], "unknown_version")
        self.assertEqual(before, self.state_bytes())


class LifecycleGovernanceTest(LifecycleFixture):
    def test_register_requires_owner_boundary_examples_cycle_validation_and_invalidation(self):
        required = [
            "owner", "trigger_boundary", "positive_examples", "negative_examples",
            "review_cycle_days", "invalidation_conditions", "executable_validation",
        ]
        for field in required:
            with self.subTest(field=field):
                payload = self.register_payload()
                del payload[field]
                rc, _, _, stderr = self.invoke("lifecycle", payload)
                self.assertEqual(rc, 2)
                self.assertTrue(stderr.startswith("error:"))
                self.assertFalse(self.state.exists())
        payload = self.register_payload()
        payload["positive_examples"] = []
        rc, _, _, stderr = self.invoke("lifecycle", payload)
        self.assertEqual(rc, 2)
        self.assertTrue(stderr.startswith("error:"))
        self.assertFalse(self.state.exists())

    def test_register_persists_lifecycle_fields_and_rejects_duplicates(self):
        result = self.register(owner="示例团队")
        self.assertEqual(result["skill"]["owner"], "示例团队")
        state = self.read_state()
        skill = state["skills"]["demo-skill"]
        self.assertEqual(skill["review_cycle_days"], 30)
        self.assertEqual(skill["invalidation_conditions"], ["synthetic dependency is removed"])
        self.assertEqual(skill["executable_validation"], "python -B scripts/demo_check.py")
        self.assertEqual(skill["versions"]["1.0.0"]["status"], "verified")
        before = self.state_bytes()
        rc, result, _, _ = self.invoke("lifecycle", self.register_payload())
        self.assertEqual(rc, 1)
        self.assertEqual(result["code"], "duplicate_skill")
        self.assertEqual(before, self.state_bytes())

    def test_low_usage_alone_cannot_retire_or_merge(self):
        self.register()
        before = self.state_bytes()
        rc, result, _, _ = self.invoke("lifecycle", self.review_payload(proposed="retire", calls=0))
        self.assertEqual(rc, 1)
        self.assertEqual(result["code"], "low_usage_alone_insufficient")
        self.assertEqual(before, self.state_bytes())
        rc, result, _, _ = self.invoke("lifecycle", self.review_payload(proposed="merge", calls=0))
        self.assertEqual(rc, 1)
        self.assertEqual(result["code"], "low_usage_alone_insufficient")
        self.assertEqual(before, self.state_bytes())
        state = self.read_state()
        self.assertEqual(state["skills"]["demo-skill"]["status"], "active")

    def test_low_usage_review_records_next_due_date(self):
        self.register()
        rc, result, _, stderr = self.invoke("lifecycle", self.review_payload(proposed="keep", calls=0, overlap=["demo-skill"]))
        self.assertEqual(rc, 2)
        self.assertTrue(stderr.startswith("error:"))
        rc, result, _, stderr = self.invoke("lifecycle", self.review_payload(proposed="keep", calls=0))
        self.assertEqual(rc, 0, stderr)
        self.assertTrue(result["low_usage"])
        state = self.read_state()
        skill = state["skills"]["demo-skill"]
        self.assertEqual(skill["last_reviewed"], "2026-01-15")
        self.assertEqual(skill["next_review_due"], "2026-02-14")
        self.assertEqual(state["decisions"][-1]["action"], "review")
        self.assertEqual(state["decisions"][-1]["reason"], "low_usage_review_only")
        self.assertEqual(state["decisions"][-1]["next_review_due"], "2026-02-14")
        self.assertEqual(state["decisions"][-1]["next_review_due"], skill["next_review_due"])

    def test_retire_with_ineffective_evidence_records_reason(self):
        self.register()
        rc, result, _, stderr = self.invoke("lifecycle", self.review_payload(
            proposed="retire", calls=0, reason_kind="ineffective", evidence="synthetic failure after invalidation"
        ))
        self.assertEqual(rc, 0, stderr)
        state = self.read_state()
        skill = state["skills"]["demo-skill"]
        self.assertEqual(skill["status"], "retired")
        self.assertIsNone(skill["effective_version"])
        self.assertEqual(skill["retired_reason"]["kind"], "ineffective")
        self.assertEqual(state["decisions"][-1]["action"], "retire")
        self.assertEqual(state["decisions"][-1]["reason_kind"], "ineffective")
        self.assertEqual(state["decisions"][-1]["evidence"], "synthetic failure after invalidation")
        self.assertEqual(state["decisions"][-1]["next_review_due"], "2026-02-14")
        self.assertEqual(state["decisions"][-1]["next_review_due"], skill["next_review_due"])

    def test_merge_with_duplicate_evidence_records_target_and_reason(self):
        self.register(name="demo-skill")
        self.register(name="merged-skill")
        rc, result, _, stderr = self.invoke("lifecycle", {
            "action": "review",
            "skill": "demo-skill",
            "date": "2026-01-15",
            "usage": {"calls": 0, "window_days": 90},
            "overlap_with": ["merged-skill"],
            "proposed": "merge",
            "duplicate_of": "merged-skill",
            "evidence": "synthetic duplicate behavior confirmed",
        })
        self.assertEqual(rc, 0, stderr)
        state = self.read_state()
        skill = state["skills"]["demo-skill"]
        self.assertEqual(skill["status"], "merged")
        self.assertEqual(skill["merge_target"], "merged-skill")
        self.assertEqual(skill["retired_reason"]["kind"], "duplicate")
        decision = state["decisions"][-1]
        self.assertEqual(decision["action"], "merge")
        self.assertEqual(decision["target"], "merged-skill")
        self.assertEqual(decision["evidence"], "synthetic duplicate behavior confirmed")
        self.assertEqual(decision["next_review_due"], "2026-02-14")
        self.assertEqual(decision["next_review_due"], skill["next_review_due"])

    def test_retire_requires_valid_reason_kind(self):
        self.register()
        before = self.state_bytes()
        rc, _, _, stderr = self.invoke("lifecycle", self.review_payload(
            proposed="retire", calls=5, reason_kind="unknown", evidence="synthetic evidence"
        ))
        self.assertEqual(rc, 2)
        self.assertTrue(stderr.startswith("error:"))
        self.assertEqual(before, self.state_bytes())

    def test_update_metadata_validates_required_fields(self):
        self.register()
        rc, result, _, stderr = self.invoke("lifecycle", {
            "action": "update",
            "skill": "demo-skill",
            "owner": "team-beta",
            "review_cycle_days": 45,
        })
        self.assertEqual(rc, 0, stderr)
        state = self.read_state()
        self.assertEqual(state["skills"]["demo-skill"]["owner"], "team-beta")
        self.assertEqual(state["skills"]["demo-skill"]["review_cycle_days"], 45)
        before = self.state_bytes()
        rc, _, _, stderr = self.invoke("lifecycle", {
            "action": "update",
            "skill": "demo-skill",
            "invalidation_conditions": [],
        })
        self.assertEqual(rc, 2)
        self.assertTrue(stderr.startswith("error:"))
        self.assertEqual(before, self.state_bytes())


class StatusCliPrivacyTest(LifecycleFixture):
    def test_status_is_read_only_and_reports_pending_field_verify(self):
        self.approve_candidate()
        self.invoke("distribute", self.distribute_payload())
        before = self.state_bytes()
        result = run_cli("status", "--state", str(self.state), "--json")
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8"))
        payload = json.loads(result.stdout.decode("utf-8"))
        self.assertEqual(payload["skill_count"], 1)
        self.assertEqual(payload["pending_field_verify"], 1)
        skill = payload["skills"][0]
        self.assertEqual(skill["name"], "demo-skill")
        self.assertEqual(skill["effective_version"], "1.1.0")
        self.assertEqual(skill["last_distribution"]["field_status"], "pending_field_verify")
        self.assertFalse(skill["last_distribution"]["closed"])
        self.assertTrue(skill["lifecycle_complete"])
        self.assertEqual(before, self.state_bytes())
        result = run_cli("status", "--state", str(self.state), "--skill", "missing-skill", "--json")
        self.assertEqual(result.returncode, 2)
        self.assertTrue(result.stderr.decode("utf-8").startswith("error:"))

    def test_sensitive_markers_are_rejected_without_echo_or_write(self):
        self.register()
        before = self.state_bytes()
        marker = "sample@example.invalid"
        payload = self.review_payload(proposed="keep")
        payload["evidence"] = f"contact {marker} for details"
        rc, result, stdout, stderr = self.invoke("lifecycle", payload)
        self.assertEqual(rc, 2)
        self.assertTrue(stderr.startswith("error:"))
        self.assertNotIn(marker, stdout)
        self.assertNotIn(marker, stderr)
        self.assertEqual(before, self.state_bytes())
        payload = self.compare_payload()
        payload["review"]["note"] = "token=demo-secret-value"
        rc, result, stdout, stderr = self.invoke("compare", payload, stateful=False)
        self.assertEqual(rc, 2)
        self.assertNotIn("demo-secret-value", stdout)
        self.assertNotIn("demo-secret-value", stderr)
        self.assertEqual(before, self.state_bytes())
        payload = self.register_payload(name="other-skill")
        payload["owner"] = "-----BEGIN " + "PRIVATE KEY-----"
        rc, result, stdout, stderr = self.invoke("lifecycle", payload)
        self.assertEqual(rc, 2)
        self.assertNotIn("PRIVATE KEY", stdout)
        self.assertNotIn("PRIVATE KEY", stderr)

    def test_home_paths_and_bearer_are_rejected_without_echo(self):
        self.register()
        before = self.state_bytes()
        markers = [
            "C:\\Users\\alice\\project\\secret.txt",
            "C:\\Users\\alice",
            "D:\\Users\\Bob\\notes",
            "C:/Users/alice/project/file.txt",
            "/home/alice/notes",
            "/Users/alice",
            "%USERPROFILE%\\notes",
            "$HOME/notes",
            "${HOME}/notes",
            "${HOME}",
            "~/notes",
            "~\\notes",
            "路径：~/notes",
            "路径：~\\notes",
            "中文~/notes",
            "Bearer abcdef123456",
        ]
        for marker in markers:
            with self.subTest(marker=marker):
                payload = self.review_payload(proposed="keep")
                payload["evidence"] = f"synthetic details: {marker}"
                rc, result, stdout, stderr = self.invoke("lifecycle", payload)
                self.assertEqual(rc, 2)
                self.assertEqual(result["error"]["code"], "sensitive_marker")
                self.assertTrue(stderr.startswith("error:"))
                self.assertNotIn(marker, stdout)
                self.assertNotIn(marker, stderr)
                self.assertEqual(before, self.state_bytes())
        for text in ("synthetic prefix C:\\Users", "approximate ~10 samples", "~10", "路径：~10"):
            with self.subTest(negative=text):
                payload = self.compare_payload()
                payload["review"]["note"] = text
                rc, result, stdout, stderr = self.invoke("compare", payload, stateful=False)
                self.assertEqual(rc, 0, stderr)
                self.assertEqual(result["verdict"], "improved")

    def test_sensitive_json_keys_are_rejected_without_echo(self):
        self.register()
        before = self.state_bytes()
        marker = "key@example.invalid"
        payload = self.compare_payload()
        payload["base"]["results"][marker] = "fail"
        rc, result, stdout, stderr = self.invoke("compare", payload, stateful=False)
        self.assertEqual(rc, 2)
        self.assertEqual(result["error"]["code"], "sensitive_marker")
        self.assertTrue(stderr.startswith("error:"))
        self.assertIn("<key#", result["error"]["message"])
        self.assertNotIn(marker, stdout)
        self.assertNotIn(marker, stderr)
        payload = self.register_payload(name="other-skill")
        payload[marker] = "synthetic value"
        rc, result, stdout, stderr = self.invoke("lifecycle", payload)
        self.assertEqual(rc, 2)
        self.assertEqual(result["error"]["code"], "sensitive_marker")
        self.assertTrue(stderr.startswith("error:"))
        self.assertIn("<key#", result["error"]["message"])
        self.assertNotIn(marker, stdout)
        self.assertNotIn(marker, stderr)
        self.assertEqual(before, self.state_bytes())

    def test_stdin_is_decoded_as_utf8_and_invalid_bytes_fail_closed(self):
        payload = self.register_payload(owner="示例团队")
        stdin_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        environments = [
            {"PYTHONUTF8": None, "PYTHONIOENCODING": None},
            {"PYTHONUTF8": None, "PYTHONIOENCODING": "gbk"},
            {"PYTHONUTF8": None, "PYTHONIOENCODING": "gbk:strict"},
        ]
        for index, env in enumerate(environments):
            with self.subTest(env=env):
                state = self.tmp / f"stdin-{index}.json"
                result = run_cli(
                    "lifecycle",
                    "--state",
                    str(state),
                    "--input",
                    "-",
                    "--json",
                    env=env,
                    stdin=stdin_bytes,
                )
                self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", errors="replace"))
                text = result.stdout.decode("utf-8")
                self.assertIn("示例团队", text)
                written = json.loads(state.read_text(encoding="utf-8"))
                self.assertEqual(written["skills"]["demo-skill"]["owner"], "示例团队")
        bad_state = self.tmp / "stdin-bad.json"
        result = run_cli(
            "lifecycle",
            "--state",
            str(bad_state),
            "--input",
            "-",
            "--json",
            env={"PYTHONUTF8": None, "PYTHONIOENCODING": None},
            stdin=b'{"action":"register","owner":"\xff"}',
        )
        self.assertEqual(result.returncode, 2)
        self.assertTrue(result.stderr.decode("utf-8").startswith("error:"))
        error = json.loads(result.stdout.decode("utf-8"))
        self.assertFalse(error["ok"])
        self.assertEqual(error["exit_code"], 2)
        self.assertEqual(error["error"]["code"], "input_unreadable")
        self.assertFalse(bad_state.exists())

    def test_cli_exit_codes_errors_and_utf8_output(self):
        bad = self.tmp / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        result = run_cli("lifecycle", "--state", str(self.state), "--input", str(bad), "--json")
        self.assertEqual(result.returncode, 2)
        stderr = result.stderr.decode("utf-8")
        self.assertTrue(stderr.startswith("error:"))
        payload = json.loads(result.stdout.decode("utf-8"))
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["exit_code"], 2)
        self.assertFalse(self.state.exists())
        result = run_cli("unknown-command")
        self.assertEqual(result.returncode, 2)
        self.assertTrue(result.stderr.decode("utf-8").startswith("error:"))
        result = run_cli("--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("evaluate", result.stdout.decode("utf-8"))
        payload = self.register_payload(owner="示例团队")
        input_path = self.input_file(payload)
        result = run_cli(
            "lifecycle", "--state", str(self.state), "--input", str(input_path), "--json",
            env={"PYTHONIOENCODING": "gbk:strict"},
        )
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", errors="replace"))
        text = result.stdout.decode("utf-8")
        self.assertIn("示例团队", text)

    def test_operations_are_deterministic(self):
        outputs = []
        states = []
        for index in range(2):
            state = self.tmp / f"deterministic-{index}.json"
            commands = [
                ("lifecycle", self.register_payload()),
                ("evaluate", self.evaluate_payload()),
                ("distribute", self.distribute_payload(field_verification={"mode": "offline_replay"})),
            ]
            collected = []
            for command, payload in commands:
                path = write_json(self.tmp / f"det-{index}-{command}.json", payload)
                result = run_cli(command, "--state", str(state), "--input", str(path), "--json")
                self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8"))
                collected.append(result.stdout.decode("utf-8"))
            status = run_cli("status", "--state", str(state), "--json")
            self.assertEqual(status.returncode, 0)
            collected.append(status.stdout.decode("utf-8"))
            outputs.append(collected)
            states.append(state.read_bytes())
        self.assertEqual(outputs[0], outputs[1])
        self.assertEqual(states[0], states[1])

    def test_module_is_offline_and_self_contained(self):
        source = SCRIPT.read_text(encoding="utf-8")
        for token in ("urllib", "socket", "requests", "http.client", "subprocess", "expanduser", "Path.home"):
            self.assertNotIn(token, source)


if __name__ == "__main__":
    unittest.main()
