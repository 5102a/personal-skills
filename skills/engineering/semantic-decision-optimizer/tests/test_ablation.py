import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from ablation import evaluate
from compare_routes import load_pairs


def study(*cases):
    return {"scene": "selection", "full": "combo", "cases": [
        {"id": str(i), "expected": gold, "arms": {"combo": a, "simple": b}}
        for i, (gold, a, b) in enumerate(cases)
    ]}


class AblationTest(unittest.TestCase):
    def test_does_not_trade_safety_for_coverage(self):
        report = evaluate(study(("a", "a", None), ("b", "b", None), ("c", "c", "b"),
                                (None, "a", None)))
        pair = report["paired"]["simple"]
        self.assertEqual(pair["net"], 2)
        self.assertEqual(pair["new_errors"], ["3"])
        self.assertEqual(pair["losses"], ["3"])
        self.assertEqual(report["arms"]["combo"]["unsafe"], 1)
        self.assertFalse(pair["gain"])

    def test_preserves_empty_route_and_order(self):
        result = evaluate(study(([], [], None), (["a", "b"], ["a", "b"], ["b", "a"])))
        self.assertEqual(result["arms"]["simple"]["missed"], 1)
        self.assertEqual(result["arms"]["simple"]["wrong"], 1)
        self.assertEqual(result["paired"]["simple"]["wins"], ["0", "1"])
        self.assertTrue(result["paired"]["simple"]["gain"])
        self.assertEqual(result["paired"]["simple"]["p_two_sided"], .5)

    def test_recovered_error_is_not_a_win_when_more_evidence_is_needed(self):
        result = evaluate(study(("correct", None, "wrong"), (None, None, "guess"),
                                ("correct", None, "correct"), ("correct", None, None)))
        pair = result["paired"]["simple"]
        self.assertEqual(pair["errors_to_review"], ["0", "1"])
        self.assertEqual(pair["wins"], ["1"])
        self.assertEqual(pair["losses"], ["2"])
        self.assertEqual(pair["net"], 0)

    def test_ties_and_abstention(self):
        report = evaluate(study((None, None, None), ("yes", "yes", "yes")))
        self.assertEqual(report["total"], 2)
        self.assertEqual(report["arms"]["simple"]["correct"], 2)
        self.assertEqual(report["arms"]["simple"]["review"], 1)
        self.assertFalse(report["paired"]["simple"]["gain"])
        self.assertEqual(report["paired"]["simple"]["p_two_sided"], 1)

    def test_detects_imbalance_without_claiming_promotion(self):
        report = evaluate(study(*[("x", "x", "y") for _ in range(6)]))
        self.assertEqual(report["paired"]["simple"]["p_two_sided"], .03125)
        self.assertNotIn("validated", report)

    def test_invalid_or_unpaired_data(self):
        base = study(("x", "y", "x"))
        bad = study(("a", "a", None), ("b", None, "b"))
        del bad["cases"][0]["arms"]["simple"]
        for item in (bad, study(), {**base, "full": "missing"}, {**base, "cases": base["cases"]*2},
                     study((["a", "a"], [], None)), study(("x", [], None)),
                     study((True, 1, 0)), study(("x", "x", 0)), study(("", "b", "b"))):
            with self.subTest(case=item), self.assertRaises(ValueError):
                evaluate(item)
        with self.assertRaises(ValueError):
            load_pairs('{"cases":[], "cases":[]}')
