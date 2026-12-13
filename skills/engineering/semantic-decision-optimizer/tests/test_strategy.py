import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from strategy import plan


class StrategyTest(unittest.TestCase):
    def setUp(self):
        self.request = json.loads((ROOT / "assets/strategy.json").read_text(encoding="utf-8"))

    def test_shapes_and_limits(self):
        for shape, extra, strategy, calls, action in [
            ("binary", {}, "S01", 1, "decide_yes_no"),
            ("exclusive", {"count": 12}, "S02", 1, "responsibilities_with_other"),
            ("multi", {"count": 6}, "S03", 1, "route.step(spec, first_only=True)"),
            ("progress", {}, "S04", 1, "review_if_blocked"),
            ("ranking", {"count": 8}, "S09", 8, "shared_levels"),
        ]:
            with self.subTest(shape=shape):
                result = plan(dict(self.request, shape=shape, **extra))
                self.assertEqual(result["status"], "pilot")
                self.assertEqual(result["strategy"], strategy)
                self.assertEqual(result["max_calls"], calls)
                self.assertIn(action, result["steps"])
                self.assertEqual(result["fallback"], "original_review")

    def test_constraints_override_selection(self):
        validated = dict(scene="status-v1", shape="binary", strategy="S05")
        for change in [dict(explicit=True), dict(auto_allowed=False), dict(deterministic=True),
                       dict(external_allowed=False), dict(high_risk=True), dict(evidence="conflict"),
                       dict(evidence="missing"), dict(review="complaint"), dict(review="blocked"),
                       dict(review="low_confidence"), dict(review="other")]:
            with self.subTest(change=change):
                result = plan(dict(self.request, shape="binary", validated=validated, **change))
                self.assertEqual(result["status"], "local")
                self.assertEqual(result["max_calls"], 0)
                self.assertIsNone(result["strategy"])

    def test_no_repeat_collection(self):
        spec = dict(self.request, evidence="missing")
        self.assertNotIn("collect_once", plan(spec)["steps"])
        self.assertIn("collect_once", plan(dict(spec, collections=0))["steps"])
        for change in [dict(collections=1), dict(collections=0, high_risk=True),
                       dict(collections=0, review="complaint")]:
            self.assertNotIn("collect_once", plan(dict(spec, **change))["steps"])

    def test_validated_binary_only(self):
        spec = dict(self.request, shape="binary")
        for strategy, calls in [("S05", 3), ("S06", 2)]:
            choice = dict(scene="status-v1", shape="binary", strategy=strategy)
            result = plan(dict(spec, validated=choice))
            self.assertEqual(result["strategy"], strategy)
            self.assertEqual(result["max_calls"], calls)
            self.assertEqual(result["reason"], "validated")
            for change in [dict(scene="status-v2"), dict(shape="progress"), dict(strategy="S14"),
                           dict(strategy="S09"), dict(extra=True)]:
                with self.subTest(change=change), self.assertRaises(ValueError):
                    plan(dict(spec, validated=dict(choice, **change)))
            with self.assertRaises(ValueError):
                plan(dict(self.request, validated=dict(choice, shape="progress")))

    def test_input_contract(self):
        for key in self.request:
            with self.subTest(key=key), self.assertRaises(ValueError):
                plan({k: v for k, v in self.request.items() if k != key})
        for change in [dict(explicit=0), dict(external_allowed="true"), dict(review=None),
                       dict(shape="unknown"), dict(task="private"), dict(collections=False),
                       dict(shape="ranking", count=True), dict(shape="exclusive")]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                plan(dict(self.request, **change))
        for shape, count in [("ranking", 9), ("exclusive", 13), ("multi", 7), ("multi", 1)]:
            result = plan(dict(self.request, shape=shape, count=count))
            self.assertEqual(result["max_calls"], 0)


if __name__ == "__main__":
    unittest.main()
