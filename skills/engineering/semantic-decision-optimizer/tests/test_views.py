import itertools
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from views import decide


def receipt(spec, votes):
    batch = decide(spec)["arguments"]
    data = dict(calls=3, cost_usd=0, known_cost_usd=0, elapsed_ms=14, needs_review=False, items=[])
    for i, (item, vote) in enumerate(zip(batch["items"], votes, strict=True)):
        r = dict(id="vote", status="ok", needs_review=False, model="example", wave=1, confidence=.9)
        if i < 2:
            answer = vote != spec["views"][i]["invert"]
            r.update(answer=answer, p_yes=.9 if answer else .1)
        else:
            r["choice"] = spec["views"][2][{True:"yes", False:"no", None:"unknown"}[vote]]
        data["items"].append(dict(id=item["id"], results=[r], status="ok", advice="assist",
                                  needs_review=False, receipts=[dict(wave=1, status="ok", elapsed_ms=9, cost_usd=0)]))
    return data


class ViewsTest(unittest.TestCase):
    def setUp(self):
        self.spec = json.loads((ROOT / "assets/views.json").read_text(encoding="utf-8"))

    def test_majority_and_abstention(self):
        for a, b, c in itertools.product((False, True), (False, True), (False, True, None)):
            votes = [a, b, c]
            reply = receipt(self.spec, votes)
            reply["items"].reverse()
            out = decide(self.spec, reply)
            expect = a if a == b else c
            self.assertIs(out["answer"], expect)
            self.assertEqual(out["votes"], votes)
            self.assertEqual(out["status"], "review" if expect is None else "majority")
            self.assertEqual(out["agreement"], max(votes.count(True), votes.count(False))/3)
            self.assertEqual(out["evidence_groups"], 1)

    def test_model_review_keeps_only_advisory_majority(self):
        reply = receipt(self.spec, [True, True, False])
        reply["items"][2]["results"][0]["needs_review"] = True
        reply["needs_review"] = True
        out = decide(self.spec, reply)
        self.assertEqual(out["status"], "review")
        self.assertEqual(out["votes"], [True, True, None])
        self.assertIs(out["answer"], True)
        self.assertIsNone(out["min_confidence"])

    def test_source_overlap_and_minimum_disclosure(self):
        for i, (name, body) in enumerate([("local-alpha", "one"), ("local-alpha", "two"), ("local-beta", "two")]):
            self.spec["views"][i]["evidence"] = {"source":name, "text":body}
        out = decide(self.spec)
        self.assertNotIn("local-alpha", str(out["arguments"]))
        self.assertEqual([i["state"] for i in out["arguments"]["items"]], ["one", "two", "two"])
        self.assertEqual(decide(self.spec, receipt(self.spec, [True]*3))["evidence_groups"], 1)

    def test_close_choice_cannot_swing_tied_votes(self):
        reply = receipt(self.spec, [True, False, True])
        labels = self.spec["views"][2]
        reply["items"][2]["results"][0]["probabilities"] = {
            labels["yes"]: .34, labels["no"]: .33, labels["unknown"]: .33}
        result = decide(self.spec, reply)
        self.assertEqual(result["status"], "review")
        self.assertEqual(result["votes"], [True, False, None])
        self.assertIsNone(result["answer"])

    def test_explicit_abstention_and_inverted_options(self):
        self.spec["views"][2]["order"].reverse()
        reply = receipt(self.spec, [True, True, None])
        self.assertEqual(decide(self.spec, reply)["status"], "majority")
        self.assertEqual(decide(self.spec, reply)["agreement"], 2/3)

    def test_stale_or_invalid(self):
        for mutate in (lambda d: d.update(calls=2), lambda d: d.update(cost_usd=None),
                       lambda d: d["items"][0]["results"][0].update(model="unexpected"),
                       lambda d: d["items"][1].update(id=d["items"][0]["id"]),
                       lambda d: d["items"][2]["results"][0].update(choice="wrong"),
                       lambda d: d["items"][0]["results"][0].update(p_yes=.1),
                       lambda d: d["items"][0]["receipts"][0].update(status="timeout")):
            r = receipt(self.spec, [True]*3)
            mutate(r)
            self.assertEqual(decide(self.spec, r)["status"], "review")
        reply = receipt(self.spec, [False, True, True])
        self.spec["views"][2]["order"].reverse()
        self.assertEqual(decide(self.spec, reply)["status"], "review")
        self.spec["views"][1]["proposition"] = self.spec["views"][0]["proposition"]
        with self.assertRaises(ValueError):
            decide(self.spec)


if __name__ == "__main__":
    unittest.main()
