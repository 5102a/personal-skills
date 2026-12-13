import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from coverage_eval import DATA, archive, evaluate, reference


class CoverageTest(unittest.TestCase):
    def test_frozen_results(self):
        cases, gold = archive()
        self.assertEqual(len(cases), 240)
        self.assertEqual(len({r["state"] for r in cases.values()}), 240)
        self.assertEqual(len(gold), 240)
        expected = {"System One": (224, 1, 71), "deepseek-v4.1-flash": (231, 7, 34),
                    "minimax-m4": (228, 10, 34), "claude-haiku-5.5": (228, 10, 34),
                    "gpt-6-luna": (229, 7, 37)}
        result = reference(cases, gold)
        self.assertEqual({m: (x["correct"], x["wrong"], x["review"])
                          for m, x in result.items()}, expected)
        self.assertEqual(result["System One"]["p50_ms"], 420.83)
        for key in json.loads((DATA / "tasks-spec.json").read_text(encoding="utf8")):
            subset, _ = archive(key)
            self.assertEqual([sum(r["level"] == n for r in subset.values())
                              for n in (1, 2, 3)], [10, 10, 10])

    def test_variants_are_not_extra_cases(self):
        cases, gold = archive(variants=True)
        self.assertEqual(len(cases), 72)
        self.assertFalse(any("gold" in row or "why" in row for row in cases.values()))
        r = reference(cases, gold)["System One"]
        self.assertEqual((r["groups"], r["majority_correct"], r["all_correct"]), (24, 22, 19))

    def test_bad_pairs_and_review(self):
        cases, gold = archive("skills")
        rows = [dict(id=k, label=gold[k], review="false", ms="5") for k in cases]
        result = evaluate(cases, gold, rows)
        self.assertEqual(result["correct"], 30)
        self.assertEqual(result["wrong"], 0)
        for invalid in (rows[:-1], rows + rows[:1], [dict(rows[0], id="unknown")] + rows[1:],
                        [rows[0] | {None: ["extra"]}] + rows[1:],
                        [dict(rows[0], ms="nan")] + rows[1:], [dict(rows[0], review="1")] + rows[1:]):
            with self.assertRaises(ValueError):
                evaluate(cases, gold, invalid)
        rows[0].update(label="bad")
        rows[1].update(review="true")
        result = evaluate(cases, gold, rows)
        self.assertEqual((result["correct"], result["review"], result["invalid"]), (29, 2, 1))


if __name__ == "__main__":
    unittest.main()
