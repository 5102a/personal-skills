import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import skills_trace

FIXTURE = ROOT / "tests/fixtures/skills_trace/example.jsonl"


def base_event(**overrides):
    record = {
        "event_id": "evt-001",
        "device": "device-a",
        "client": "client-a",
        "agent": "agent-a",
        "role": "role-a",
        "project": "project-a",
        "task": "task-001",
        "attempt": 1,
        "skill": "skill-demo",
        "skill_version": "v1",
        "time": "2026-12-20T10:00:00Z",
        "trigger": "auto",
        "auto_eligible": True,
        "manual_only": False,
        "applicability": "applicable",
        "applicability_criteria": "synthetic criterion",
        "discovery": "found",
        "load": "loaded",
        "execution": "executed",
        "observability": "observable",
        "failure_stage": "none",
        "rework_rounds": 0,
        "interventions": 0,
        "elapsed_ms": 1000,
        "tokens": {"input": 100, "output": 50},
        "acceptance": "pass",
        "actions": ["read-skill", "run-step"],
        "artifacts": ["receipt-001"],
    }
    record.update(overrides)
    return record


def entry_record(**overrides):
    record = {
        "record_type": "entry",
        "entry_id": "entry-001",
        "device": "device-a",
        "client": "client-a",
        "role": "role-a",
        "skill": "skill-demo",
        "target_version": "v1",
        "runtime_version": "v1",
        "status": "effective",
        "time": "2026-12-20T10:00:00Z",
    }
    record.update(overrides)
    return record


def improvement_record(**overrides):
    record = {
        "record_type": "improvement",
        "improvement_id": "imp-001",
        "skill": "skill-demo",
        "version": "v1",
        "status": "passed",
        "recurrence_count": 0,
        "observation_hours": 24,
        "time": "2026-12-20T12:00:00Z",
    }
    record.update(overrides)
    return record


class SkillsTraceTests(unittest.TestCase):
    def test_recompute_sample_twenty_tasks(self):
        records = []
        for index in range(1, 21):
            common = {
                "event_id": f"evt-{index:03d}",
                "task": f"task-{index:03d}",
                "time": f"2026-12-20T10:{index:02d}:00Z",
            }
            if index <= 8:
                records.append(base_event(**common))
            elif index <= 10:
                records.append(base_event(
                    **common, trigger="none", auto_eligible=False, load="not_loaded",
                    execution="not_executed", failure_stage="selection", acceptance="unknown",
                ))
            elif index <= 12:
                records.append(base_event(
                    **common, trigger="unknown", auto_eligible=False, discovery="unknown", load="unknown",
                    execution="unknown", observability="unobservable",
                    unobservable_reason="collector_disabled", acceptance="unknown",
                ))
            elif index == 13:
                records.append(base_event(
                    **common, applicability="not_applicable", trigger="auto", auto_eligible=True,
                    acceptance="unknown",
                ))
            elif index <= 18:
                records.append(base_event(
                    **common, applicability="not_applicable", trigger="none", auto_eligible=False,
                    load="not_loaded", execution="not_executed", failure_stage="selection",
                    acceptance="unknown",
                ))
            else:
                records.append(base_event(
                    **common, applicability="unknown", applicability_criteria="insufficient evidence",
                    trigger="none", auto_eligible=False, load="not_loaded", execution="not_executed",
                    failure_stage="selection", acceptance="unknown",
                ))
        report = skills_trace.summary_report(records)
        self.assertEqual(report["task_skill_pairs"], 20)
        self.assertEqual(report["unique_tasks"], 20)
        self.assertEqual(report["attempts"], 20)
        coverage = report["metrics"]["usage_coverage"]
        self.assertEqual(coverage["applicable_total"], 12)
        self.assertEqual(coverage["numerator"], 8)
        self.assertEqual(coverage["denominator"], 10)
        self.assertAlmostEqual(coverage["value"], 0.8)
        self.assertIn("8/10", coverage["display"])
        self.assertIn("80.0%", coverage["display"])
        self.assertEqual(coverage["unobserved"], 2)
        self.assertEqual(coverage["unobservable_reasons"], {"collector_disabled": 2})
        self.assertEqual(coverage["unknown_applicability"], 2)
        self.assertEqual(coverage["decided_not_used"], 2)
        self.assertNotAlmostEqual(coverage["value"], 8 / 20)
        misuse = report["metrics"]["misuse_rate"]
        self.assertEqual(misuse["not_applicable_total"], 6)
        self.assertEqual(misuse["numerator"], 1)
        self.assertEqual(misuse["denominator"], 6)
        self.assertAlmostEqual(misuse["value"], 1 / 6)
        self.assertIn("1/6", misuse["display"])
        self.assertIn("16.7%", misuse["display"])
        self.assertEqual(misuse["wrong_selection_not_executed"], 0)
        self.assertEqual(report["classification"]["categories"], {
            "correct_use": 8,
            "missed_selection": 2,
            "not_installed": 0,
            "load_failure": 0,
            "wrong_selection_not_executed": 0,
            "misuse": 1,
            "not_applicable_unused": 5,
            "unobservable": 2,
            "unknown_applicability": 2,
        })

    def test_dedup_retry_cross_device_out_of_order_and_new_task(self):
        attempt_one = base_event(
            event_id="evt-1", task="task-001", attempt=1, device="device-a",
            time="2026-12-20T10:00:00Z", trigger="auto", load="not_loaded",
            execution="not_executed", failure_stage="acceptance", acceptance="fail",
        )
        attempt_two = base_event(
            event_id="evt-2", task="task-001", attempt=2, device="device-b", client="client-b",
            time="2026-12-20T09:50:00Z", trigger="explicit", acceptance="pass",
        )
        new_task = base_event(
            event_id="evt-3", task="task-002", attempt=1, device="device-a",
            time="2026-12-20T10:05:00Z", trigger="auto", load="not_loaded",
            execution="not_executed", failure_stage="acceptance", acceptance="fail",
        )
        records = [attempt_two, attempt_one, dict(attempt_one), new_task]
        report = skills_trace.summary_report(records)
        self.assertEqual(report["records"]["events"], 3)
        self.assertEqual(report["records"]["duplicate_events"], 1)
        self.assertEqual(report["task_skill_pairs"], 2)
        self.assertEqual(report["unique_tasks"], 2)
        self.assertEqual(report["attempts"], 3)
        timeline = skills_trace.timeline_report(records)
        tasks = {row["task"]: row for row in timeline["tasks"]}
        self.assertEqual([a["attempt"] for a in tasks["task-001"]["attempts"]], [1, 2])
        self.assertEqual(tasks["task-001"]["devices"], ["device-a", "device-b"])
        self.assertEqual(tasks["task-001"]["attempt_count"], 2)
        self.assertEqual(tasks["task-001"]["missing_attempts"], [])
        self.assertEqual(tasks["task-002"]["attempt_count"], 1)
        self.assertEqual(tasks["task-001"]["attempts"][0]["acceptance"], "fail")
        first_pass = report["metrics"]["first_pass_acceptance"]
        self.assertEqual(first_pass["numerator"], 0)
        self.assertEqual(first_pass["denominator"], 2)
        self.assertEqual(first_pass["failed"], 2)
        reordered = skills_trace.summary_report(list(reversed(records)))
        self.assertEqual(report, reordered)

    def test_window_counts_task_once_and_keeps_attempt_detail(self):
        attempt_one = base_event(
            event_id="evt-1", task="task-001", attempt=1, time="2026-12-20T10:00:00Z",
            load="not_loaded", execution="not_executed", acceptance="unknown",
        )
        attempt_two = base_event(
            event_id="evt-2", task="task-001", attempt=2, device="device-b",
            time="2026-12-20T10:05:00Z",
        )
        records = [attempt_two, attempt_one, dict(attempt_one)]
        report = skills_trace.summary_report(
            records, window_start="2026-12-20T10:00:00Z", window_end="2026-12-20T10:10:00Z",
        )
        self.assertEqual(report["task_skill_pairs"], 1)
        self.assertEqual(report["attempts"], 2)
        self.assertEqual(report["metrics"]["usage_coverage"]["numerator"], 1)
        timeline = skills_trace.timeline_report(
            records, window_start="2026-12-20T10:00:00Z", window_end="2026-12-20T10:10:00Z",
        )
        self.assertEqual(timeline["tasks"][0]["attempt_count"], 2)
        outside = skills_trace.summary_report(
            records, window_start="2026-12-20T10:04:00Z", window_end="2026-12-20T10:10:00Z",
        )
        self.assertEqual(outside["task_skill_pairs"], 1)
        self.assertEqual(outside["attempts"], 1)
        self.assertEqual(outside["metrics"]["usage_coverage"]["numerator"], 1)

    def test_zero_denominators_show_no_sample(self):
        report = skills_trace.summary_report([])
        metrics = report["metrics"]
        for name in (
            "usage_coverage", "auto_hit_rate", "misuse_rate", "version_effectiveness",
            "first_pass_acceptance", "closure_recurrence",
        ):
            with self.subTest(metric=name):
                self.assertEqual(metrics[name]["status"], "no_sample")
                self.assertEqual(metrics[name]["display"], "无样本")
                self.assertIsNone(metrics[name]["value"])
                self.assertEqual(metrics[name]["denominator"], 0)
        self.assertEqual(metrics["rework_and_cost"]["status"], "no_sample")
        self.assertEqual(metrics["rework_and_cost"]["display"], "无样本")
        unknown_only = skills_trace.summary_report([
            base_event(
                applicability="unknown", applicability_criteria="insufficient evidence",
                trigger="none", auto_eligible=False, load="not_loaded", execution="not_executed",
                acceptance="unknown",
            ),
        ])
        self.assertEqual(unknown_only["metrics"]["usage_coverage"]["status"], "no_sample")
        self.assertEqual(unknown_only["metrics"]["misuse_rate"]["status"], "no_sample")
        self.assertEqual(unknown_only["metrics"]["auto_hit_rate"]["status"], "no_sample")
        self.assertEqual(unknown_only["metrics"]["first_pass_acceptance"]["status"], "no_sample")

    def test_misuse_is_separate_from_wrong_selection_not_executed(self):
        records = [
            base_event(
                event_id="evt-1", task="task-001", applicability="not_applicable",
                execution="executed", acceptance="unknown",
            ),
            base_event(
                event_id="evt-2", task="task-002", applicability="not_applicable",
                execution="read_only", load="loaded", acceptance="unknown",
            ),
            base_event(
                event_id="evt-3", task="task-003", applicability="not_applicable",
                trigger="none", auto_eligible=False, load="not_loaded", execution="not_executed",
                failure_stage="selection", acceptance="unknown",
            ),
        ]
        report = skills_trace.summary_report(records)
        misuse = report["metrics"]["misuse_rate"]
        self.assertEqual(misuse["not_applicable_total"], 3)
        self.assertEqual(misuse["numerator"], 1)
        self.assertEqual(misuse["denominator"], 3)
        self.assertAlmostEqual(misuse["value"], 1 / 3)
        self.assertEqual(misuse["wrong_selection_not_executed"], 1)
        self.assertEqual(misuse["not_applicable_unused"], 1)
        self.assertEqual(misuse["unobservable_not_applicable"], 0)
        self.assertEqual(report["classification"]["categories"]["misuse"], 1)
        self.assertEqual(report["classification"]["categories"]["wrong_selection_not_executed"], 1)
        self.assertEqual(report["classification"]["wrong_selection"], {
            "total": 2, "executed": 1, "not_executed": 1,
        })

    def test_unobservable_and_unknown_are_not_merged_into_decided(self):
        records = [
            base_event(
                event_id="evt-1", task="task-001", execution="unknown", observability="unobservable",
                unobservable_reason="collector_disabled", discovery="unknown", load="unknown",
                trigger="unknown", auto_eligible=False, failure_stage="none", acceptance="unknown",
            ),
            base_event(
                event_id="evt-2", task="task-002", trigger="none", auto_eligible=False,
                load="not_loaded", execution="not_executed", failure_stage="selection",
                acceptance="unknown",
            ),
            base_event(
                event_id="evt-3", task="task-003", applicability="unknown",
                applicability_criteria="insufficient evidence", execution="executed",
            ),
        ]
        report = skills_trace.summary_report(records)
        coverage = report["metrics"]["usage_coverage"]
        self.assertEqual(coverage["applicable_total"], 2)
        self.assertEqual(coverage["unobserved"], 1)
        self.assertEqual(coverage["unobservable_reasons"], {"collector_disabled": 1})
        self.assertEqual(coverage["numerator"], 0)
        self.assertEqual(coverage["denominator"], 1)
        self.assertEqual(coverage["decided_not_used"], 1)
        self.assertEqual(coverage["unknown_applicability"], 1)
        self.assertEqual(report["metrics"]["misuse_rate"]["status"], "no_sample")
        categories = report["classification"]["categories"]
        self.assertEqual(categories["unobservable"], 1)
        self.assertEqual(categories["missed_selection"], 1)
        self.assertEqual(categories["unknown_applicability"], 1)
        self.assertEqual(report["classification"]["unobservable_detail"], {"applicable": 1, "not_applicable": 0})
        self.assertEqual(report["classification"]["unknown_applicability_detail"], {
            "used": 1, "not_used": 0, "unobservable": 0,
        })

    def test_auto_hit_rate_lists_explicit_and_manual_only(self):
        records = [
            base_event(event_id="evt-1", task="task-001", trigger="auto"),
            base_event(event_id="evt-2", task="task-002", trigger="auto"),
            base_event(
                event_id="evt-3", task="task-003", trigger="none", load="not_loaded",
                execution="not_executed", failure_stage="selection", acceptance="unknown",
            ),
            base_event(event_id="evt-4", task="task-004", trigger="explicit"),
            base_event(event_id="evt-5", task="task-005", trigger="explicit", manual_only=True),
            base_event(
                event_id="evt-6", task="task-006", trigger="unknown", discovery="unknown",
                load="unknown", execution="unknown", observability="unobservable",
                unobservable_reason="collector_disabled", acceptance="unknown",
            ),
            base_event(
                event_id="evt-7", task="task-007", trigger="auto", load="failed",
                execution="not_executed", failure_stage="load", acceptance="unknown",
            ),
        ]
        report = skills_trace.summary_report(records)
        auto = report["metrics"]["auto_hit_rate"]
        self.assertEqual(auto["numerator"], 2)
        self.assertEqual(auto["denominator"], 4)
        self.assertAlmostEqual(auto["value"], 0.5)
        self.assertEqual(auto["auto_eligible_total"], 7)
        self.assertEqual(auto["explicit_invoked"], 2)
        self.assertEqual(auto["manual_only"], 1)
        self.assertEqual(auto["excluded_explicit"], 1)
        self.assertEqual(auto["excluded_unobservable"], 1)

    def test_version_effectiveness_keeps_reasons_in_denominator(self):
        records = [
            entry_record(entry_id="entry-001", device="device-a", runtime_version="v2", target_version="v2"),
            entry_record(entry_id="entry-002", device="device-b", runtime_version="v2", target_version="v2"),
            entry_record(entry_id="entry-003", device="device-c", status="offline"),
            entry_record(entry_id="entry-004", device="device-d", status="pending_reload"),
            entry_record(entry_id="entry-005", device="device-e", status="unobservable"),
            entry_record(entry_id="entry-006", device="device-f", target_version="v2", runtime_version="v1",
                         status="outdated"),
            entry_record(entry_id="entry-001", device="device-a", runtime_version="v2", target_version="v2"),
        ]
        report = skills_trace.summary_report(records)
        version = report["metrics"]["version_effectiveness"]
        self.assertEqual(version["numerator"], 2)
        self.assertEqual(version["denominator"], 6)
        self.assertAlmostEqual(version["value"], 1 / 3)
        self.assertEqual(version["reasons"], {
            "outdated": 1, "offline": 1, "pending_reload": 1, "unobservable": 1,
        })
        self.assertEqual(report["records"]["duplicate_entries"], 1)
        update = skills_trace.summary_report([
            entry_record(entry_id="entry-011", time="2026-12-20T11:00:00Z", target_version="v2",
                         runtime_version="v1", status="outdated"),
            entry_record(entry_id="entry-010", time="2026-12-20T10:00:00Z", target_version="v2",
                         runtime_version="v2"),
        ])
        updated = update["metrics"]["version_effectiveness"]
        self.assertEqual(updated["numerator"], 0)
        self.assertEqual(updated["denominator"], 1)
        self.assertEqual(updated["reasons"]["outdated"], 1)

    def test_first_pass_acceptance_and_rework_cost(self):
        records = [
            base_event(
                event_id="evt-1", task="task-001", skill_version="v2", acceptance="pass",
                elapsed_ms=1000, tokens={"input": 100, "output": 50},
            ),
            base_event(
                event_id="evt-2", task="task-002", attempt=1, time="2026-12-20T10:00:00Z",
                failure_stage="acceptance", acceptance="fail", elapsed_ms=1000,
                tokens={"input": 100, "output": 50},
            ),
            base_event(
                event_id="evt-3", task="task-002", attempt=2, time="2026-12-20T09:55:00Z",
                rework_rounds=1, interventions=2, elapsed_ms=500,
                tokens={"input": 50, "output": 25}, acceptance="pass",
            ),
            base_event(
                event_id="evt-4", task="task-003", acceptance="pass", rework_rounds=1,
                interventions=1, elapsed_ms=300, tokens={"input": 30, "output": 10}, scope_changed=True,
            ),
            base_event(
                event_id="evt-5", task="task-004", acceptance="unknown", elapsed_ms=200,
                tokens={"input": 20, "output": 10},
            ),
        ]
        report = skills_trace.summary_report(records)
        first_pass = report["metrics"]["first_pass_acceptance"]
        self.assertEqual(first_pass["numerator"], 1)
        self.assertEqual(first_pass["denominator"], 2)
        self.assertAlmostEqual(first_pass["value"], 0.5)
        self.assertEqual(first_pass["failed"], 1)
        self.assertEqual(first_pass["unknown"], 1)
        self.assertEqual(first_pass["needs_rework"], 1)
        self.assertEqual(first_pass["scope_changed"], 1)
        cost = report["metrics"]["rework_and_cost"]
        self.assertEqual(cost["status"], "ok")
        self.assertEqual(cost["units"], 4)
        self.assertEqual(cost["unique_tasks"], 4)
        self.assertEqual(cost["attempts"], 5)
        self.assertEqual(cost["retry_attempts"], 1)
        self.assertEqual(cost["failed_attempts"], 1)
        self.assertEqual(cost["totals"], {
            "rework_rounds": 2,
            "interventions": 3,
            "elapsed_ms": 3000,
            "tokens": {"input": 300, "output": 145},
        })
        self.assertEqual(cost["retry_totals"], {
            "rework_rounds": 1,
            "interventions": 2,
            "elapsed_ms": 500,
            "tokens": {"input": 50, "output": 25},
        })
        self.assertAlmostEqual(cost["per_task_average"]["rework_rounds"], 0.5)
        self.assertAlmostEqual(cost["per_task_average"]["interventions"], 0.75)
        self.assertAlmostEqual(cost["per_task_average"]["elapsed_ms"], 750)
        self.assertAlmostEqual(cost["per_task_average"]["tokens"]["input"], 75)
        self.assertAlmostEqual(cost["per_task_average"]["tokens"]["output"], 36.25)
        self.assertEqual(cost["by_version"]["v2"]["tasks"], 1)
        self.assertEqual(cost["by_version"]["v1"]["tasks"], 3)
        self.assertEqual(cost["by_version"]["v1"]["attempts"], 4)
        per_task = {row["task"]: row for row in cost["per_task"]}
        self.assertEqual(per_task["task-002"]["attempts"], 2)
        self.assertEqual(per_task["task-002"]["rework_rounds"], 1)
        self.assertEqual(per_task["task-002"]["tokens"], {"input": 150, "output": 75})

    def test_closure_and_recurrence(self):
        records = [
            improvement_record(improvement_id="imp-001", status="passed", recurrence_count=0, observation_hours=24),
            improvement_record(improvement_id="imp-002", status="passed", recurrence_count=1, observation_hours=48),
            improvement_record(improvement_id="imp-003", status="failed", recurrence_count=0, observation_hours=12),
            improvement_record(improvement_id="imp-004", status="passed", observation_hours=30,
                              time="2026-12-20T11:00:00Z"),
            improvement_record(improvement_id="imp-004", status="pending", pending_reason="low_frequency",
                              observation_hours=6, time="2026-12-20T10:00:00Z"),
            improvement_record(improvement_id="imp-005", status="pending", pending_reason="insufficient_window",
                              observation_hours=2),
            improvement_record(improvement_id="imp-006", status="not_applicable", observation_hours=0),
            improvement_record(improvement_id="imp-001", status="passed", recurrence_count=0, observation_hours=24),
        ]
        report = skills_trace.summary_report(records)
        closure = report["metrics"]["closure_recurrence"]
        self.assertEqual(closure["numerator"], 3)
        self.assertEqual(closure["denominator"], 5)
        self.assertAlmostEqual(closure["value"], 0.6)
        self.assertEqual(closure["failed"], 1)
        self.assertEqual(closure["pending"], 1)
        self.assertEqual(closure["pending_reasons"], {"insufficient_window": 1})
        self.assertEqual(closure["not_tracked"], 1)
        self.assertEqual(closure["recurrence_total"], 1)
        self.assertEqual(closure["observation_hours_total"], 116)
        self.assertEqual(closure["recurrences"], [{
            "improvement_id": "imp-002",
            "skill": "skill-demo",
            "version": "v1",
            "status": "passed",
            "recurrence_count": 1,
            "observation_hours": 48,
        }])
        self.assertEqual(report["records"]["duplicate_improvements"], 1)

    def test_timeline_modes_and_missing_attempts(self):
        records = [
            base_event(
                event_id="evt-1", task="task-001", attempt=1, device="device-a",
                time="2026-12-20T10:00:00Z", trigger="auto", candidates=["skill-demo", "skill-other"],
                selection_reason="auto matched", actions=["read-skill", "apply"], artifacts=["receipt-1"],
            ),
            base_event(
                event_id="evt-2", task="task-001", attempt=2, device="device-b", client="client-b",
                time="2026-12-20T09:40:00Z", trigger="explicit", parent_event="evt-1",
                selection_reason="explicit request",
            ),
            base_event(
                event_id="evt-3", task="task-002", trigger="explicit", load="loaded",
                execution="read_only", acceptance="unknown", actions=["read-skill"],
            ),
            base_event(
                event_id="evt-4", task="task-003", trigger="auto", load="loaded",
                execution="not_executed", acceptance="unknown",
            ),
            base_event(
                event_id="evt-5", task="task-004", trigger="unknown", discovery="unknown", load="unknown",
                execution="unknown", observability="unobservable", unobservable_reason="collector_disabled",
                acceptance="unknown",
            ),
            base_event(
                event_id="evt-6", task="task-005", trigger="none", auto_eligible=False,
                load="not_loaded", execution="not_executed", failure_stage="selection",
                acceptance="unknown",
            ),
            base_event(event_id="evt-7", task="task-006", attempt=1, acceptance="unknown"),
            base_event(event_id="evt-8", task="task-006", attempt=3, acceptance="unknown"),
        ]
        timeline = skills_trace.timeline_report(records)
        tasks = {row["task"]: row for row in timeline["tasks"]}
        first = tasks["task-001"]
        self.assertEqual([attempt["attempt"] for attempt in first["attempts"]], [1, 2])
        self.assertEqual(first["devices"], ["device-a", "device-b"])
        self.assertEqual(first["attempts"][0]["mode"], "auto_used")
        self.assertEqual(first["attempts"][1]["mode"], "explicit_used")
        self.assertEqual(first["attempts"][0]["candidates"], ["skill-demo", "skill-other"])
        self.assertEqual(first["attempts"][0]["selection_reason"], "auto matched")
        self.assertEqual(first["attempts"][0]["actions"], ["read-skill", "apply"])
        self.assertEqual(first["attempts"][0]["artifacts"], ["receipt-1"])
        self.assertEqual(first["attempts"][1]["parent_event"], "evt-1")
        self.assertEqual(first["modes"], {"auto_used": 1, "explicit_used": 1})
        self.assertEqual(tasks["task-002"]["attempts"][0]["mode"], "read_only")
        self.assertEqual(tasks["task-003"]["attempts"][0]["mode"], "loaded_not_executed")
        self.assertEqual(tasks["task-004"]["attempts"][0]["mode"], "unobservable")
        self.assertEqual(tasks["task-005"]["attempts"][0]["mode"], "not_used")
        self.assertEqual(tasks["task-006"]["missing_attempts"], [2])
        self.assertTrue(tasks["task-006"]["missing_attempts"])
        filtered = skills_trace.timeline_report(records, filters={"task": ["task-001"]})
        self.assertEqual([row["task"] for row in filtered["tasks"]], ["task-001"])

    def test_classification_breakdowns_and_filters(self):
        records = [
            base_event(event_id="evt-1", task="task-001", time="2026-12-20T10:01:00Z",
                       device="device-a", role="role-a", project="project-a", client="client-a",
                       skill_version="v1"),
            base_event(event_id="evt-2", task="task-002", time="2026-12-20T10:02:00Z",
                       device="device-b", role="role-b", project="project-a", client="client-b",
                       skill_version="v1", trigger="none", auto_eligible=False, load="not_loaded",
                       execution="not_executed", failure_stage="selection", acceptance="unknown"),
            base_event(event_id="evt-3", task="task-003", time="2026-12-20T10:03:00Z",
                       device="device-a", role="role-a", project="project-a", client="client-a",
                       skill_version="v1", discovery="not_installed", trigger="none",
                       auto_eligible=False, load="not_loaded", execution="not_executed",
                       failure_stage="discovery", acceptance="unknown"),
            base_event(event_id="evt-4", task="task-004", time="2026-12-20T10:04:00Z",
                       device="device-a", role="role-b", project="project-b", client="client-a",
                       skill_version="v2", load="failed", trigger="auto", auto_eligible=True,
                       execution="not_executed", failure_stage="load", acceptance="unknown"),
            base_event(event_id="evt-5", task="task-005", time="2026-12-20T10:05:00Z",
                       device="device-b", role="role-a", project="project-b", client="client-b",
                       skill_version="v2", applicability="not_applicable", load="loaded",
                       execution="read_only", acceptance="unknown"),
            base_event(event_id="evt-6", task="task-006", time="2026-12-20T10:06:00Z",
                       device="device-b", role="role-a", project="project-a", client="client-b",
                       skill_version="v2", applicability="not_applicable", execution="executed",
                       acceptance="unknown"),
            base_event(event_id="evt-7", task="task-007", time="2026-12-20T10:07:00Z",
                       device="device-a", role="role-a", project="project-a", client="client-a",
                       skill_version="v1", trigger="unknown", auto_eligible=False, discovery="unknown",
                       load="unknown", execution="unknown", observability="unobservable",
                       unobservable_reason="collector_disabled", acceptance="unknown"),
            base_event(event_id="evt-8", task="task-008", time="2026-12-20T10:08:00Z",
                       device="device-a", role="role-a", project="project-a", client="client-a",
                       skill_version="v1", applicability="unknown",
                       applicability_criteria="insufficient evidence", trigger="none",
                       auto_eligible=False, load="not_loaded", execution="not_executed",
                       failure_stage="selection", acceptance="unknown"),
        ]
        report = skills_trace.classify_report(records)
        self.assertEqual(report["task_skill_pairs"], 8)
        self.assertEqual(report["categories"], {
            "correct_use": 1,
            "missed_selection": 1,
            "not_installed": 1,
            "load_failure": 1,
            "wrong_selection_not_executed": 1,
            "misuse": 1,
            "not_applicable_unused": 0,
            "unobservable": 1,
            "unknown_applicability": 1,
        })
        self.assertEqual(report["missed_causes"], {"not_selected": 1, "read_only_not_executed": 0})
        self.assertEqual(report["breakdowns"]["device"]["device-a"]["tasks"], 5)
        self.assertEqual(report["breakdowns"]["device"]["device-b"]["tasks"], 3)
        self.assertEqual(report["breakdowns"]["role"]["role-a"]["tasks"], 6)
        self.assertEqual(report["breakdowns"]["project"]["project-a"]["tasks"], 6)
        self.assertEqual(report["breakdowns"]["client"]["client-a"]["tasks"], 5)
        self.assertEqual(report["breakdowns"]["skill"]["skill-demo"]["tasks"], 8)
        self.assertEqual(report["breakdowns"]["version"]["v1"]["tasks"], 5)
        self.assertEqual(report["breakdowns"]["version"]["v2"]["tasks"], 3)
        filtered = skills_trace.classify_report(records, filters={"device": ["device-b"]})
        self.assertEqual(filtered["task_skill_pairs"], 3)
        self.assertEqual(filtered["categories"]["missed_selection"], 1)
        self.assertEqual(filtered["categories"]["wrong_selection_not_executed"], 1)
        self.assertEqual(filtered["categories"]["misuse"], 1)
        windowed = skills_trace.classify_report(
            records, window_start="2026-12-20T10:01:00Z", window_end="2026-12-20T10:04:00Z",
        )
        self.assertEqual(windowed["task_skill_pairs"], 4)

    def test_validation_rejects_invalid_records(self):
        cases = [
            ("missing field", lambda: {k: v for k, v in base_event().items() if k != "time"}, "time"),
            ("unknown field", lambda: base_event(extra="x"), "unknown field"),
            ("bad trigger", lambda: base_event(trigger="magic"), "trigger"),
            ("naive time", lambda: base_event(time="2026-12-20T10:00:00"), "timezone"),
            ("negative rework", lambda: base_event(rework_rounds=-1), "rework_rounds"),
            ("bad tokens", lambda: base_event(tokens={"input": 1}), "tokens"),
            ("attempt zero", lambda: base_event(attempt=0), "attempt"),
            ("bad acceptance", lambda: base_event(acceptance="maybe"), "acceptance"),
            ("bad boolean", lambda: base_event(auto_eligible="yes"), "auto_eligible"),
            ("unobservable executed", lambda: base_event(observability="unobservable", execution="executed"), "observability"),
            ("long alias", lambda: base_event(device="a" * 65), "device"),
            ("long skill alias", lambda: base_event(skill="a" * 65), "skill"),
            ("long action", lambda: base_event(actions=["x" * 201]), "actions"),
        ]
        for label, build, pattern in cases:
            with self.subTest(case=label):
                with self.assertRaisesRegex(skills_trace.TraceError, pattern):
                    skills_trace.summary_report([build()])
        with self.assertRaisesRegex(skills_trace.TraceError, "conflicting"):
            skills_trace.summary_report([
                base_event(event_id="evt-1", task="task-001"),
                base_event(event_id="evt-1", task="task-002"),
            ])
        with self.assertRaisesRegex(skills_trace.TraceError, "duplicate attempt"):
            skills_trace.summary_report([
                base_event(event_id="evt-1", task="task-001", attempt=1),
                base_event(event_id="evt-2", task="task-001", attempt=1),
            ])
        with self.assertRaisesRegex(skills_trace.TraceError, "applicability"):
            skills_trace.summary_report([
                base_event(event_id="evt-1", task="task-001", attempt=1),
                base_event(event_id="evt-2", task="task-001", attempt=2, applicability="not_applicable"),
            ])
        with self.assertRaisesRegex(skills_trace.TraceError, "runtime_version"):
            skills_trace.summary_report([
                entry_record(runtime_version="v1", target_version="v2"),
            ])
        with self.assertRaisesRegex(skills_trace.TraceError, "pending_reason"):
            skills_trace.summary_report([
                improvement_record(status="pending"),
            ])
        with self.assertRaisesRegex(skills_trace.TraceError, "conflicting"):
            skills_trace.summary_report([
                improvement_record(improvement_id="imp-001", status="passed"),
                improvement_record(improvement_id="imp-001", status="failed"),
            ])
        with self.assertRaisesRegex(skills_trace.TraceError, "window"):
            skills_trace.summary_report(
                [], window_start="2026-12-20T11:00:00Z", window_end="2026-12-20T10:00:00Z",
            )
        with self.assertRaisesRegex(skills_trace.TraceError, "filter"):
            skills_trace.summary_report([], filters={"unknown": ["x"]})
        with self.assertRaisesRegex(skills_trace.TraceError, "filter"):
            skills_trace.summary_report([], filters={"device": ["BAD VALUE"]})
        with self.assertRaisesRegex(skills_trace.TraceError, "filter"):
            skills_trace.summary_report([], filters={"version": ["bad version"]})
        with self.assertRaisesRegex(skills_trace.TraceError, "filter"):
            skills_trace.summary_report([], filters={"skill": ["Bad-Skill"]})

    def test_load_files_rejects_malformed_jsonl_and_missing_file(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            good = folder / "good.jsonl"
            good.write_text(json.dumps(base_event()) + "\n", encoding="utf-8")
            self.assertEqual(len(skills_trace.load_files([good])), 1)
            bad = folder / "bad.jsonl"
            bad.write_text("{not json}\n", encoding="utf-8")
            with self.assertRaisesRegex(skills_trace.TraceError, "bad.jsonl:1"):
                skills_trace.load_files([bad])
            with self.assertRaisesRegex(skills_trace.TraceError, "missing"):
                skills_trace.load_files([folder / "missing.jsonl"])
            bundle = folder / "bundle.json"
            bundle.write_text(json.dumps({
                "schema": 1,
                "events": [base_event()],
                "entries": [entry_record()],
                "improvements": [improvement_record()],
            }), encoding="utf-8")
            records = skills_trace.load_files([bundle])
            self.assertEqual(len(records), 3)
            self.assertEqual(skills_trace.validate_only(records)["valid"], True)

    def test_fixture_is_synthetic_and_valid(self):
        text = FIXTURE.read_text(encoding="utf-8")
        self.assertNotRegex(text, r"(?i)users")
        self.assertNotIn("http", text.lower())
        self.assertNotRegex(text, r"[A-Za-z]:[\\/]")
        self.assertNotIn("\\", text)
        records = skills_trace.load_files([FIXTURE])
        stats = skills_trace.validate_only(records)
        self.assertEqual(stats["valid"], True)
        self.assertEqual(stats["records_read"], 9)
        self.assertEqual(stats["events"], 4)
        self.assertEqual(stats["duplicate_events"], 1)
        self.assertEqual(stats["entries"], 2)
        self.assertEqual(stats["improvement_rows"], 2)
        self.assertEqual(stats["improvements"], 2)
        self.assertEqual(stats["task_skill_pairs"], 3)

    def test_cli_end_to_end_json_human_and_errors(self):
        summary = self.run_cli("summary", str(FIXTURE), "--json")
        self.assertEqual(summary.returncode, 0, summary.stderr)
        report = json.loads(summary.stdout)
        self.assertEqual(report["records"]["events"], 4)
        self.assertEqual(report["records"]["duplicate_events"], 1)
        self.assertEqual(report["task_skill_pairs"], 3)
        self.assertEqual(report["metrics"]["usage_coverage"]["numerator"], 1)
        self.assertEqual(report["metrics"]["usage_coverage"]["denominator"], 1)
        self.assertEqual(report["metrics"]["misuse_rate"]["denominator"], 1)
        self.assertEqual(report["metrics"]["misuse_rate"]["numerator"], 0)
        self.assertEqual(report["metrics"]["version_effectiveness"]["numerator"], 1)
        self.assertEqual(report["metrics"]["version_effectiveness"]["denominator"], 2)
        self.assertEqual(report["metrics"]["closure_recurrence"]["numerator"], 1)
        self.assertEqual(report["metrics"]["closure_recurrence"]["denominator"], 2)
        self.assertEqual(report["metrics"]["rework_and_cost"]["attempts"], 4)
        human = self.run_cli("summary", str(FIXTURE))
        self.assertEqual(human.returncode, 0, human.stderr)
        self.assertIn("实际使用覆盖率", human.stdout)
        self.assertIn("1/1", human.stdout)
        timeline = self.run_cli("timeline", str(FIXTURE), "--task", "task-001", "--json")
        self.assertEqual(timeline.returncode, 0, timeline.stderr)
        timeline_data = json.loads(timeline.stdout)
        self.assertEqual(len(timeline_data["tasks"]), 1)
        self.assertEqual([a["attempt"] for a in timeline_data["tasks"][0]["attempts"]], [1, 2])
        classify = self.run_cli("classify", str(FIXTURE), "--json")
        self.assertEqual(classify.returncode, 0, classify.stderr)
        classify_data = json.loads(classify.stdout)
        self.assertEqual(classify_data["categories"]["correct_use"], 1)
        self.assertEqual(classify_data["categories"]["wrong_selection_not_executed"], 1)
        self.assertEqual(classify_data["categories"]["unknown_applicability"], 1)
        validate = self.run_cli("validate", str(FIXTURE), "--json")
        self.assertEqual(validate.returncode, 0, validate.stderr)
        self.assertEqual(json.loads(validate.stdout)["valid"], True)
        human_validate = self.run_cli("validate", str(FIXTURE))
        self.assertEqual(human_validate.returncode, 0, human_validate.stderr)
        self.assertEqual(
            human_validate.stdout.strip(),
            "valid: records_read=9 events=4 duplicate_events=1 entries=2 "
            "improvement_rows=2 improvements=2 task_skill_pairs=3",
        )
        empty = self.run_cli("summary", "--json")
        self.assertEqual(empty.returncode, 2)
        with tempfile.TemporaryDirectory() as directory:
            empty_file = Path(directory) / "empty.jsonl"
            empty_file.write_text("", encoding="utf-8")
            no_sample = self.run_cli("summary", str(empty_file))
            self.assertEqual(no_sample.returncode, 0, no_sample.stderr)
            self.assertIn("无样本", no_sample.stdout)
            invalid = Path(directory) / "invalid.jsonl"
            invalid.write_text(json.dumps(base_event(trigger="magic")) + "\n", encoding="utf-8")
            failed = self.run_cli("summary", str(invalid), "--json")
            self.assertEqual(failed.returncode, 2)
            self.assertIn("error", failed.stderr)
            bad_validate = self.run_cli("validate", str(invalid))
            self.assertEqual(bad_validate.returncode, 2)
        help_result = self.run_cli("--help")
        self.assertEqual(help_result.returncode, 0, help_result.stderr)

    def test_scope_changed_failures_are_excluded_from_first_pass_and_failed_attempts(self):
        records = [
            base_event(
                event_id="evt-1", task="task-001", acceptance="fail",
                failure_stage="acceptance", scope_changed=True, rework_rounds=1,
            ),
            base_event(event_id="evt-2", task="task-002", acceptance="pass"),
            base_event(
                event_id="evt-3", task="task-003", acceptance="fail",
                failure_stage="acceptance", scope_changed=False,
            ),
        ]
        report = skills_trace.summary_report(records)
        first_pass = report["metrics"]["first_pass_acceptance"]
        self.assertEqual(first_pass["numerator"], 1)
        self.assertEqual(first_pass["denominator"], 2)
        self.assertAlmostEqual(first_pass["value"], 0.5)
        self.assertEqual(first_pass["failed"], 1)
        self.assertEqual(first_pass["unknown"], 0)
        self.assertEqual(first_pass["needs_rework"], 0)
        self.assertEqual(first_pass["scope_changed"], 1)
        cost = report["metrics"]["rework_and_cost"]
        self.assertEqual(cost["units"], 3)
        self.assertEqual(cost["failed_attempts"], 1)

    def test_unobservable_reason_default_is_canonicalized(self):
        missing = base_event(
            event_id="evt-1", task="task-001", observability="unobservable", execution="unknown",
        )
        explicit = base_event(
            event_id="evt-1", task="task-001", observability="unobservable", execution="unknown",
            unobservable_reason="unspecified",
        )
        report = skills_trace.summary_report([missing, explicit])
        self.assertEqual(report["records"]["events"], 1)
        self.assertEqual(report["records"]["duplicate_events"], 1)
        coverage = report["metrics"]["usage_coverage"]
        self.assertEqual(coverage["unobserved"], 1)
        self.assertEqual(coverage["unobservable_reasons"], {"unspecified": 1})
        timeline = skills_trace.timeline_report([missing])
        attempt = timeline["tasks"][0]["attempts"][0]
        self.assertEqual(attempt["unobservable_reason"], "unspecified")

    def test_filter_scope_applies_to_entries_improvements_and_records(self):
        records = [
            base_event(event_id="evt-1", task="task-001", device="device-a"),
            base_event(event_id="evt-2", task="task-002", device="device-b"),
            entry_record(
                entry_id="entry-1", device="device-a", status="effective",
                time="2026-12-20T10:00:00Z",
            ),
            entry_record(
                entry_id="entry-2", device="device-b", status="offline",
                time="2026-12-20T10:00:00Z",
            ),
            improvement_record(
                improvement_id="imp-1", skill="skill-demo", version="v1", status="passed",
            ),
        ]
        task_report = skills_trace.summary_report(records, filters={"task": ["task-001"]})
        self.assertEqual(task_report["records"]["events"], 1)
        self.assertEqual(task_report["records"]["entries"], 0)
        self.assertEqual(task_report["records"]["improvements"], 0)
        self.assertEqual(task_report["records"]["improvement_rows"], 0)
        self.assertEqual(task_report["records"]["records_read"], 1)
        version = task_report["metrics"]["version_effectiveness"]
        self.assertEqual(version["status"], "no_sample")
        self.assertEqual(version["denominator"], 0)
        self.assertEqual(version["not_applicable_filters"], ["task"])
        closure = task_report["metrics"]["closure_recurrence"]
        self.assertEqual(closure["status"], "no_sample")
        self.assertEqual(closure["not_applicable_filters"], ["task"])

        device_report = skills_trace.summary_report(records, filters={"device": ["device-a"]})
        self.assertEqual(device_report["records"]["events"], 1)
        self.assertEqual(device_report["records"]["entries"], 1)
        self.assertEqual(device_report["records"]["improvements"], 0)
        self.assertEqual(device_report["records"]["records_read"], 2)
        device_version = device_report["metrics"]["version_effectiveness"]
        self.assertEqual(device_version["numerator"], 1)
        self.assertEqual(device_version["denominator"], 1)
        self.assertEqual(device_version["not_applicable_filters"], [])
        device_closure = device_report["metrics"]["closure_recurrence"]
        self.assertEqual(device_closure["status"], "no_sample")
        self.assertEqual(device_closure["not_applicable_filters"], ["device"])

        skill_report = skills_trace.summary_report(records, filters={"skill": ["skill-demo"]})
        self.assertEqual(skill_report["records"]["events"], 2)
        self.assertEqual(skill_report["records"]["entries"], 2)
        self.assertEqual(skill_report["records"]["entries_latest"], 2)
        self.assertEqual(skill_report["records"]["improvement_rows"], 1)
        self.assertEqual(skill_report["records"]["improvements"], 1)
        self.assertEqual(skill_report["records"]["records_read"], 5)
        self.assertEqual(skill_report["metrics"]["version_effectiveness"]["numerator"], 1)
        self.assertEqual(skill_report["metrics"]["version_effectiveness"]["denominator"], 2)
        self.assertEqual(skill_report["metrics"]["closure_recurrence"]["denominator"], 1)

    def test_window_selects_latest_entry_and_improvement_within_window(self):
        records = [
            entry_record(
                entry_id="entry-1", time="2026-12-20T10:00:00Z", status="effective",
            ),
            entry_record(
                entry_id="entry-2", time="2026-12-20T11:00:00Z", status="offline",
            ),
            improvement_record(
                improvement_id="imp-1", time="2026-12-20T10:00:00Z", status="passed",
            ),
            improvement_record(
                improvement_id="imp-1", time="2026-12-20T11:00:00Z", status="failed",
            ),
        ]
        windowed = skills_trace.summary_report(
            records,
            window_start="2026-12-20T09:00:00Z",
            window_end="2026-12-20T10:30:00Z",
        )
        version = windowed["metrics"]["version_effectiveness"]
        self.assertEqual(version["numerator"], 1)
        self.assertEqual(version["denominator"], 1)
        self.assertEqual(version["reasons"]["offline"], 0)
        closure = windowed["metrics"]["closure_recurrence"]
        self.assertEqual(closure["numerator"], 1)
        self.assertEqual(closure["denominator"], 1)
        self.assertEqual(closure["failed"], 0)
        self.assertEqual(windowed["records"]["entries"], 1)
        self.assertEqual(windowed["records"]["entries_latest"], 1)
        self.assertEqual(windowed["records"]["improvement_rows"], 1)
        self.assertEqual(windowed["records"]["improvements"], 1)

        full = skills_trace.summary_report(records)
        full_version = full["metrics"]["version_effectiveness"]
        self.assertEqual(full_version["numerator"], 0)
        self.assertEqual(full_version["denominator"], 1)
        self.assertEqual(full_version["reasons"]["offline"], 1)
        full_closure = full["metrics"]["closure_recurrence"]
        self.assertEqual(full_closure["numerator"], 0)
        self.assertEqual(full_closure["denominator"], 1)
        self.assertEqual(full_closure["failed"], 1)

    def test_cli_rejects_invalid_utf8_filters_and_unobservable_contradiction(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            invalid_utf8 = folder / "invalid-utf8.jsonl"
            invalid_utf8.write_bytes(b"\xff\xfe\n")
            with self.assertRaisesRegex(skills_trace.TraceError, "UTF-8"):
                skills_trace.load_files([invalid_utf8])
            utf8_result = self.run_cli("summary", str(invalid_utf8), "--json")
            self.assertEqual(utf8_result.returncode, 2)
            self.assertIn("error", utf8_result.stderr)
            self.assertIn("UTF-8", utf8_result.stderr)
            self.assertNotIn("Traceback", utf8_result.stderr)
            contradiction = folder / "contradiction.jsonl"
            contradiction.write_text(
                json.dumps(base_event(
                    observability="unobservable", execution="executed",
                )) + "\n",
                encoding="utf-8",
            )
            contradiction_result = self.run_cli("summary", str(contradiction), "--json")
            self.assertEqual(contradiction_result.returncode, 2)
            self.assertIn("error", contradiction_result.stderr)
            self.assertIn("observability", contradiction_result.stderr)
            self.assertIn("execution", contradiction_result.stderr)
        filter_result = self.run_cli("summary", str(FIXTURE), "--device", "BAD VALUE", "--json")
        self.assertEqual(filter_result.returncode, 2)
        self.assertIn("error", filter_result.stderr)
        self.assertIn("filter", filter_result.stderr)

    def test_human_summary_includes_companion_fields(self):
        result = self.run_cli("summary", str(FIXTURE))
        self.assertEqual(result.returncode, 0, result.stderr)
        for token in (
            "records_read=", "unobservable_reasons=", "decided_not_used=",
            "auto_eligible_total=", "excluded_explicit=", "not_applicable_total=",
            "not_applicable_unused=", "scope_changed=", "failed_attempts=",
            "retry_totals=", "per_task_average=", "by_version=",
            "pending_reasons=", "observation_hours_total=", "recurrences=",
            "per_task=", "not_applicable_filters=",
        ):
            self.assertIn(token, result.stdout)

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-B", str(ROOT / "scripts/skills_trace.py"), *args],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )


if __name__ == "__main__":
    unittest.main()
