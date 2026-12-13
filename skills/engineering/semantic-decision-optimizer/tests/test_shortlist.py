import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from strategy import plan
from shortlist import summarize


def spec(weights, **overrides):
    labels = list("ABCDE")
    request = json.loads((ROOT / "assets/strategy.json").read_text(encoding="utf-8"))
    request.update(shape="exclusive", count=5, downstream="advisory")
    reply = dict(choice="A", probabilities=dict(zip(labels, weights, strict=True)),
                 model="test", cost_usd=0, elapsed_ms=1, confidence=.91, needs_review=False)
    reply.update(overrides)
    return dict(request=request, options=labels, reply=reply, limit=2, other=None)


class SelectionTest(unittest.TestCase):
    def test_consumer_controls_target_not_call_budget(self):
        request = spec([.2]*5)["request"]
        for key, minimum in [("verified_search", 1), ("advisory", 2), ("gate", 3)]:
            result = plan(dict(request, downstream=key))
            self.assertEqual(result["evaluation"]["minimum"], minimum)
            self.assertEqual(result["evaluation"]["k"], 3)
            self.assertEqual(result["evaluation"]["unit"],
                             "local_check" if key == "gate" else "distinct_variant")
            self.assertEqual(result["max_calls"], 0 if key == "gate" else 1)
        self.assertEqual(plan(dict(request, trials=5, allowed_failures=1))["evaluation"]["minimum"], 4)
        for extra in [dict(trials=True), dict(allowed_failures=3), dict(downstream="guess"),
                      dict(downstream="gate", allowed_failures=1)]:
            with self.assertRaises(ValueError):
                plan(dict(request, **extra))

    def test_no_implicit_tolerance_for_legacy_requests(self):
        data = spec([.91,.03,.02,.02,.02])
        del data["request"]["downstream"]
        self.assertNotIn("evaluation", plan(data["request"]))
        self.assertEqual(summarize(data)["reason"], "missing_downstream")
        with self.assertRaises(ValueError):
            plan(dict(data["request"], trials=3))

    def test_local_only_overrides_any_distribution(self):
        for patch in [dict(high_risk=True), dict(downstream="gate"), dict(external_allowed=False),
                      dict(explicit=True), dict(deterministic=True), dict(evidence="conflict")]:
            data = spec([1, 0, 0, 0, 0])
            data["request"].update(patch)
            self.assertEqual(summarize(data)["candidates"], [])
            self.assertEqual(plan(data["request"])["max_calls"], 0)
        req = dict(data["request"], downstream="verified_search", high_risk=True)
        self.assertEqual(plan(req)["evaluation"]["minimum"], 3)

    def test_two_peaks_keep_review_and_both_scores(self):
        data = spec([.45, .42, .06, .04, .03], confidence=.53, needs_review=True)
        result = summarize(data)
        self.assertEqual(result["status"], "review")
        self.assertEqual(result["candidates"], ["A", "B"])
        self.assertAlmostEqual(result["mass"], .87)
        self.assertAlmostEqual(result["boundary_gap"], .36)
        self.assertEqual(result["confidence"], .53)
        self.assertEqual(result["ranked"][1]["probability"], .42)

    def test_other_and_zero_failure_tolerance(self):
        data = spec([.91,.03,.02,.02,.02])
        data["other"] = "A"
        r = summarize(data)
        self.assertEqual(r["status"], "review")
        self.assertEqual(r["candidates"], [])
        self.assertEqual(plan(dict(data["request"], allowed_failures=0))["max_calls"], 0)

    def test_no_artificial_winner(self):
        for probs in [[.2]*5, [.42, .29, .25, .02, .02], [.39,.39,.15,.04,.03]]:
            r = summarize(spec(probs))
            self.assertEqual(r["candidates"], [])
            self.assertEqual(r["status"], "review")
        r = summarize(spec([.45,.45,.06,.03,.01]))
        self.assertEqual(r["status"], "review")
        self.assertEqual(r["candidates"], ["A","B"])
        data = spec([.91,.03,.02,.02,.02])
        self.assertEqual(summarize(data)["candidates"], ["A"])
        self.assertEqual(summarize(data)["status"], "preview")

    def test_rejects_malformed_or_incomplete(self):
        for patch in [dict(probabilities=None), dict(probabilities={"A": 1}),
                      dict(choice="E"), dict(needs_review=0), dict(cost_usd=None),
                      dict(probabilities=dict(A=float("nan"),B=0,C=0,D=0,E=0))]:
            r = summarize(spec([.9,.1,0,0,0], **patch))
            self.assertEqual(r["status"], "review")
            self.assertEqual(r["candidates"], [])
        for limit in (0, 6, True):
            with self.assertRaises(ValueError):
                summarize(dict(spec([1,0,0,0,0]), limit=limit))

    def test_score_scale_is_not_probability(self):
        data = spec([1,0,0,0,0])
        data["request"]["shape"] = "ranking"
        del data["other"]
        data["levels"] = ["low", "medium", "high"]
        data["min_score"] = 1.5
        data["min_gap"] = .3
        data["reply"] = {x:dict(model="m", cost_usd=0, elapsed_ms=1, score=s, levels=data["levels"],
                                confidence=.9, needs_review=False)
                         for x,s in zip(data["options"], [1.9,1.8,1.1,.6,.1])}
        result = summarize(data)
        self.assertEqual(result["candidates"], ["A", "B"])
        self.assertNotIn("mass", result)
        data["min_score"] = 1.3
        data["reply"]["B"]["score"] = 1.4
        self.assertEqual(summarize(data)["candidates"], ["A", "B"])
        data["reply"]["B"]["score"] = 1.8
        data["reply"]["C"]["score"] = 1.8
        self.assertEqual(summarize(data)["candidates"], [])
        data["reply"]["B"]["levels"] = ["x","y","z"]
        self.assertEqual(summarize(data)["status"], "review")


if __name__ == "__main__":
    unittest.main()
