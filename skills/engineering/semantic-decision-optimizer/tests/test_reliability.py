import io
import itertools
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from reliability import evaluate, main


def case(name, outcomes):
    return dict(id=name, trials=[dict(id=f"{name}-{i}", ok=x, forbidden=False)
                                 for i, x in enumerate(outcomes)])


def scores(report):
    return [report[key] for key in ("pass_at_k", "at_least_m", "pass_all_k")]


class ReliabilityTest(unittest.TestCase):
    def test_two_of_three_and_equal_case_weight(self):
        data = dict(k=3, minimum=2, cases=[case("x", [True, False, True]),
                                          case("y", [False] * 6)])
        report = evaluate(data)
        self.assertEqual(report["basis"], "outcomes_only")
        self.assertEqual(scores(report["cases"][0]), [1, 1, 0])
        self.assertEqual(scores(report), [.5, .5, 0])

    def test_against_all_subsets(self):
        for n in range(1, 8):
            for c in range(n + 1):
                outcomes = [i < c for i in range(n)]
                for k in range(1, n + 1):
                    draws = list(map(sum, itertools.combinations(outcomes, k)))
                    for m in range(1, k + 1):
                        result = evaluate(dict(k=k, minimum=m, cases=[case("x", outcomes)]))
                        expected = [sum(x >= t for x in draws) / len(draws) for t in (1, m, k)]
                        self.assertEqual(scores(result), expected)

    def test_incomplete_and_forbidden(self):
        rows = [case("x", [True] * 3), case("y", []), case("z", [True, True, True, None])]
        for row in (rows[0], rows[2]):
            row["trials"][0]["forbidden"] = True
        result = evaluate(dict(k=3, minimum=2, cases=rows))
        self.assertEqual((result["total"], result["scored"]), (3, 1))
        self.assertEqual(result["forbidden_trials"], ["x-0", "z-0"])
        self.assertEqual([r["status"] for r in result["cases"]], ["scored", "insufficient", "unknown"])
        self.assertEqual(scores(result["cases"][0]), [1, 1, 0])
        for row in [result, *result["cases"][1:]]:
            self.assertEqual(scores(row), [None] * 3)

    def test_bad_input(self):
        sample = dict(k=1, minimum=1, cases=[case("x", [True])])
        for change in (dict(k=True), dict(minimum=False), dict(k=0), dict(minimum=2),
                       dict(cases=[]), dict(cases=[None]), dict(cases=[case("x", [1])]),
                       dict(cases=[case("x", []), case("x", [])])):
            with self.assertRaises(ValueError):
                evaluate(sample | change)
        for trial in (None, {}, dict(id="a", ok=True), dict(id="a", ok=True, forbidden=0),
                      dict(id="x-0", ok=True, forbidden=False)):
            with self.assertRaises(ValueError):
                evaluate(sample | dict(cases=sample["cases"] + [dict(id="y", trials=[trial])]))

    def test_cli(self):
        raw = json.dumps(dict(k=1, minimum=1, cases=[case("x", [True])]))
        with patch.object(sys, "argv", ["reliability.py", "input.json"]), patch.object(
                Path, "read_text", return_value=raw) as read, patch("sys.stdout", io.StringIO()) as output:
            main()
            self.assertEqual(scores(json.loads(output.getvalue())), [1, 1, 1])
            read.return_value = raw.replace('"ok": true', '"ok": false, "ok": true')
            with patch("sys.stderr", io.StringIO()), self.assertRaises(SystemExit) as error:
                main()
            self.assertEqual(error.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
