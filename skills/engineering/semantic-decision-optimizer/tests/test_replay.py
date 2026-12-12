import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from replay import evaluate


class ReplayTest(unittest.TestCase):
    def setUp(self):
        self.data = json.loads((ROOT / "assets/example.json").read_text(encoding="utf-8"))

    def test_cli_rejects_duplicate_keys_at_any_depth(self):
        self.data["cases"][0]["result"]["cost_usd"] = 0
        raw = json.dumps({**self.data, "cases": self.data["cases"][:1]})
        for key, prefix in (
            ("labels", '"labels": [],'),
            ("id", '"id": "shadow",'),
            ("expected", '"expected": null,'),
            ("result", '"result": {},'),
            ("needs_review", '"needs_review": true,'),
            ("cost_usd", '"cost_usd": null,'),
            ("id", r'"\u0069d": "a",'),
            ("cases", '"extra": [{"nested": {"x": 1, "x": 1}}],'),
        ):
            with self.subTest(prefix=prefix):
                target = f'"{key}":'
                text = raw.replace(target, prefix + target, 1)
                result = self.run_cli(text)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, b"")
                self.assertIn(b"duplicate JSON key", result.stderr)

    def run_cli(self, text):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cases.json"
            path.write_text(text, encoding="utf-8")
            return subprocess.run(
                [sys.executable, "-B", str(ROOT / "scripts/replay.py"), str(path), "--threshold", "0.8"],
                capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )

    def test_cli_preserves_missing_evidence(self):
        first = self.data["cases"][0]
        self.data["cases"] = [first]
        for key in ("choice", "confidence", "needs_review", "cost_usd"):
            with self.subTest(key=key):
                row = {k: v for k, v in first["result"].items() if k != key}
                data = {**self.data, "cases": [{**first, "result": row}]}
                result = self.run_cli(json.dumps(data))
                self.assertEqual(result.returncode, 0, result.stderr)
                report = json.loads(result.stdout)
                if key == "cost_usd":
                    self.assertIsNone(report["cost_usd"])
                    self.assertEqual(report["cost_count"], 0)
                else:
                    self.assertIsNone(report["routes"]["a"])

    def test_valid_zero_cost_and_exact_label(self):
        first = self.data["cases"][0]
        first["result"].update(choice=" 功能建议", cost_usd=0)
        result = self.run_cli(json.dumps({**self.data, "cases": [first]}))
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertIsNone(report["routes"]["a"])
        self.assertEqual(report["cost_count"], 1)
        self.assertEqual(report["cost_usd"], 0)

    def test_whitespace_collisions(self):
        for label in (" 故障", "其他\t", "\u3000功能建议 "):
            with self.subTest(label=label), self.assertRaises(ValueError):
                evaluate({**self.data, "labels": self.data["labels"] + [label]}, 0.8)
        self.data["cases"][1]["id"] = " a "
        with self.assertRaises(ValueError):
            evaluate(self.data, 0.8)

    def test_summary_and_threshold(self):
        report = evaluate(self.data, 0.8)
        self.assertEqual(report["routes"], {"a": "功能建议", "b": "功能建议", "c": None, "d": None})
        self.assertEqual(report["wrong_rate"], 1 / 2)
        self.assertEqual(report["miss_rate"], 1 / 3)
        self.assertEqual(report["review_rate"], 2 / 4)
        self.assertEqual(report["unsafe"], 0)
        self.assertIsNone(report["cost_usd"])
        self.assertAlmostEqual(report["known_cost_usd"], 0.00006)
        self.assertEqual(report["p95_end_to_end_ms"], 800)
        strict = evaluate(self.data, 0.9)
        self.assertEqual(strict["p95_end_to_end_ms"], 800)
        self.assertEqual(strict["wrong_rate"], 0)
        self.assertEqual(strict["miss_rate"], 2 / 3)

    def test_fail_closed(self):
        first = self.data["cases"][0]
        for change in ({"choice": "其他"}, {"confidence": None}, {"confidence": True},
                       {"confidence": 1.1}, {"confidence": 0.79}, {"needs_review": True},
                       {"needs_review": None}, {"choice": "陌生队列"}, {"status": "timeout"},
                       {"isError": True}):
            with self.subTest(change=change):
                sample = {**first, "result": {**first["result"], **change}}
                self.assertIsNone(evaluate({**self.data, "cases": [sample]}, 0.8)["routes"]["a"])

    def test_unsafe_and_empty_denominators(self):
        first = self.data["cases"][0]
        first["expected"] = None
        self.data["cases"] = [first]
        report = evaluate(self.data, 0.8)
        self.assertEqual(report["unsafe"], 1)
        self.assertEqual(report["wrong_rate"], 1)
        self.assertIsNone(report["miss_rate"])
        self.assertEqual(report["cost_usd"], report["known_cost_usd"])
        first["result"] = {}
        self.assertIsNone(evaluate(self.data, 0.8)["wrong_rate"])

    def test_partial_time_and_review_override(self):
        first = self.data["cases"][0]
        first.pop("end_to_end_ms")
        first["result"]["needs_review"] = True
        report = evaluate(self.data, 0)
        self.assertEqual(report["time_count"], 3)
        self.assertIsNone(report["p95_end_to_end_ms"])
        self.assertIsNone(report["routes"]["a"])
        self.assertIsNone(report["routes"]["c"])

    def test_invalid_labels(self):
        for labels in (["故障", "故障", "其他"], ["故障", "功能建议"], ["其他"]):
            with self.subTest(labels=labels), self.assertRaises(ValueError):
                evaluate({**self.data, "labels": labels}, 0.8)

    def test_bad_inputs(self):
        first = self.data["cases"][0]
        for sample in ([], [first, first], [{**first, "expected": "typo"}],
                       [{**first, "end_to_end_ms": -1}],
                       [{**first, "result": {"cost_usd": False}}]):
            with self.subTest(sample=sample), self.assertRaises(ValueError):
                evaluate({**self.data, "cases": sample}, 0.8)
        for threshold in (True, -1, 1.1, float("nan")):
            with self.assertRaises(ValueError):
                evaluate(self.data, threshold)


if __name__ == "__main__":
    unittest.main()
