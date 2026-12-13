import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from route import maintenance, step


def receipt(plan, *answers):
    item, = plan["arguments"]["items"]
    results = [
        {"id": question["id"], "answer": answer, "p_yes": 0.97 if answer else 0.03,
         "confidence": 0.94, "model": "example", "status": "ok", "wave": 1, "needs_review": False}
        for question, answer in zip(item["questions"], answers, strict=True)
    ]
    return {"calls": 1, "cost_usd": 0, "known_cost_usd": 0, "elapsed_ms": 10, "needs_review": False,
            "items": [{"id": item["id"], "status": "ok", "advice": "assist", "needs_review": False,
                       "receipts": [{"wave": 1, "status": "ok", "cost_usd": 0, "elapsed_ms": 9}],
                       "results": results}]}


class MaintenanceTest(unittest.TestCase):
    def setUp(self):
        self.data = dict(task="查清偶发重复后先补失败测试再修复。", approved=True,
                         ordered_bundle=True, available=["test-first-developer", "bug-diagnostician"])

    def test_scoped_single_batch(self):
        plan = maintenance(self.data)
        self.assertEqual(plan["status"], "ask")
        item, = plan["arguments"]["items"]
        self.assertEqual(len(item["questions"]), 2)
        self.assertEqual(item["state"], self.data["task"])
        first = receipt(plan, True, True)
        result = maintenance(self.data, [first])
        self.assertEqual(result, dict(status="preview", reason="first_only",
                                      selected=["bug-diagnostician", "test-first-developer"]))
        self.assertEqual(maintenance(self.data, [first, first])["status"], "review")
        self.assertEqual(maintenance(dict(self.data, task="新需求"), [first])["status"], "review")
        first["needs_review"] = True
        self.assertEqual(maintenance(self.data, [first])["status"], "review")

    def test_skip_ineligible_or_ambiguous_scope(self):
        for change in [dict(approved=1), dict(ordered_bundle=False), dict(available=[]),
                       dict(available=["design-reviewer"]), dict(available=["x", "y"]),
                       dict(available=["design-reviewer"] * 2), dict(task=""), dict(extra=True)]:
            result = maintenance(dict(self.data, **change))
            self.assertEqual(result["status"], "review")
            self.assertNotIn("arguments", result)
        plan = maintenance(self.data)
        for votes in [(False, False), (True, False)]:
            self.assertEqual(maintenance(self.data, [receipt(plan, *votes)])["status"], "review")


class RouteTest(unittest.TestCase):
    def setUp(self):
        self.spec = json.loads((ROOT / "assets/routing.json").read_text(encoding="utf-8"))
        self.candidates = self.spec["candidates"]
        self.plan = step(self.spec)
        self.first = receipt(self.plan, True, True)
        self.check = step(self.spec, [self.first])
        self.second = receipt(self.check, False, False)

    def test_first_round_preview_never_requests_a_second_call(self):
        result = step(self.spec, [self.first], first_only=True)
        self.assertEqual(result, {"status": "preview", "reason": "first_only",
                                  "selected": ["diagnosis", "tests"]})
        self.assertEqual(step(self.spec, [self.first, self.second], first_only=True)["status"], "review")
        self.assertEqual(step(self.spec, [receipt(self.plan, True, False)], first_only=True)["status"], "review")
        self.first["needs_review"] = True
        self.assertEqual(step(self.spec, [self.first], first_only=True)["status"], "review")

    def test_order_and_scope(self):
        self.assertNotIn("准备发布说明", str(self.plan))
        self.assertNotIn(self.candidates[0]["counterexample"], str(self.plan))
        self.assertIn(self.candidates[0]["counterexample"], str(self.check))
        self.second["items"][0]["results"].reverse()
        result = step(self.spec, [{"structuredContent": self.first}, self.second])
        self.assertEqual(result["status"], "suggest")
        self.assertEqual(result["selected"], ["diagnosis", "tests"])
        self.assertNotIn("arguments", result)

    def test_stop_and_review(self):
        for answers, status in [((False, False), "stop"), ((True, False), "review")]:
            self.assertEqual(step(self.spec, [receipt(self.plan, *answers)])["status"], status)
        self.assertEqual(step(self.spec, [self.first, receipt(self.check, True, False)])["status"], "review")
        self.assertEqual(step(self.spec, [self.first, self.first])["status"], "review")
        self.assertEqual(step(self.spec, [self.first, self.second, self.second])["status"], "review")
        self.candidates[0]["counterexample"] = self.spec["task"]
        self.assertEqual(step(self.spec, [receipt(step(self.spec), True, True)])["status"], "stop")

    def test_changed_task_and_cycle(self):
        self.spec["task"] += "只输出摘要。"
        self.assertEqual(step(self.spec, [self.first])["status"], "review")
        self.candidates[1]["after"] = ["tests"]
        self.assertEqual(step(self.spec, [receipt(step(self.spec), True, True)])["status"], "review")

    def test_partial_selection(self):
        first = receipt(self.plan, False, True)
        check = step(self.spec, [first])
        self.assertEqual(check["selected"], ["diagnosis"])
        self.assertNotIn(self.candidates[0]["counterexample"], str(check))
        self.assertEqual(step(self.spec, [first, receipt(check, False)])["status"], "suggest")
        self.assertEqual(step(self.spec, [first, self.second])["status"], "review")

    def test_optional_order_and_forbidden_dependency(self):
        self.candidates[0]["after"] = self.candidates[0].pop("requires")
        plan = step(self.spec)
        self.assertEqual(step(self.spec, [receipt(plan, True, False)])["selected"], ["tests"])
        self.assertEqual(step(self.spec, [receipt(plan, True, True)])["selected"], ["diagnosis", "tests"])
        self.candidates[0]["requires"] = ["release"]
        plan = step(self.spec)
        self.assertEqual(step(self.spec, [receipt(plan, True, True)])["reason"], "dependency_conflict")

    def test_local_exhaustion(self):
        for candidates in ([], [self.candidates[-1]]):
            result = step({**self.spec, "candidates": candidates})
            self.assertEqual(result["status"], "stop")
            self.assertNotIn("arguments", result)
        del self.candidates[1]["counterexample"]
        plan = step(self.spec)
        result = step(self.spec, [receipt(plan, False, True)])
        self.assertEqual(result["reason"], "no_new_evidence")
        self.assertNotIn("arguments", result)

    def test_bad_spec(self):
        for changes in [{"threshold": True}, {"threshold": 0.79}, {"task": " "}, {"forbidden": []},
                        {"candidates": self.candidates * 2},
                        {"candidates": [{"id": str(i), "description": "skill"} for i in range(7)]}]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                step({**self.spec, **changes})
        for changes in [{"allowed": None}, {"id": " tests"}, {"requires": ["unknown"]},
                        {"after": "tests"}, {"description": ""}, {"allow": False}]:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                step({**self.spec, "candidates": [{**self.candidates[1], **changes}]})

    def test_model_drift(self):
        for result in self.second["items"][0]["results"]:
            result["model"] = "unexpected"
        self.assertEqual(step(self.spec, [self.first, self.second])["status"], "review")

    def test_receipts_fail_closed(self):
        for path, changes in [
            ([], {"isError": True}), ([], {"elapsed_ms": None}),
            (["items", 0, "receipts", 0], {"http_status": 500}),
            (["items", 0, "receipts", 0], {"elapsed_ms": -1}),
            (["items", 0, "results", 0], {"model": "unexpected"}),
            (["items", 0, "results", 0], {"p_yes": 10**400}),
            ([], {"needs_review": True}), ([], {"calls": True}),
            ([], {"cost_usd": None}), ([], {"known_cost_usd": 0.02}),
            (["items", 0], {"status": "failed"}), (["items", 0], {"needs_review": True}),
            (["items", 0], {"advice": "human_review"}), (["items", 0], {"receipts": []}),
            (["items", 0, "receipts", 0], {"status": "timeout"}),
            (["items", 0, "receipts", 0], {"cost_usd": False}),
            (["items", 0, "receipts", 0], {"wave": True}),
            (["items", 0], {"results": []}),
            *[(["items", 0, "results", 0], change) for change in (
                {"confidence": 0.79}, {"confidence": None}, {"confidence": True},
                {"id": "q1"}, {"id": "unknown"}, {"needs_review": True}, {"model": ""},
                {"wave": True}, {"status": "blocked"}, {"answer": None}, {"answer": 1},
                {"p_yes": 0.51}, {"p_yes": 0.5}, {"p_yes": 0.1}, {"p_yes": float("nan")})]
        ]:
            with self.subTest(path=path, changes=changes):
                first = receipt(self.plan, True, True)
                target = first
                for key in path:
                    target = target[key]
                target.update(changes)
                result = step(self.spec, [first])
                self.assertEqual(result["status"], "review")
                self.assertNotIn("arguments", result)


if __name__ == "__main__":
    unittest.main()
