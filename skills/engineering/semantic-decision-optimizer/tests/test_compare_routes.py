import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from compare_routes import compare, load_pairs


def case(**changes):
    return dict({"id": "one", "required": ["check", "draft"], "forbidden": ["send"],
                 "before": [["check", "draft"]], "baseline": ["draft"],
                 "candidate": ["check", "draft"]}, **changes)


class TestPairs(unittest.TestCase):
    def test_gains_and_losses_stay_separate(self):
        rows = [case(), case(id="two", baseline=["check", "draft"], candidate=["draft", "check"]),
                case(id="three", candidate=["check", "draft", "send"])]
        result = compare({"cases": rows})
        self.assertEqual(result["wins"], ["one"])
        self.assertEqual(result["losses"], ["two"])
        self.assertEqual(result["candidate"]["forbidden"], 1)
        self.assertEqual(result["candidate"]["out_of_order"], 1)
        self.assertEqual(result["candidate"]["correct"], 1)
        self.assertEqual(result["total"], 3)

    def test_abstention_is_not_no_skill(self):
        result = compare({"cases": [case(required=[], before=[], baseline=None, candidate=[])]})
        self.assertEqual(result["baseline"]["review"], 1)
        self.assertEqual(result["baseline"]["correct"], 0)
        self.assertEqual(result["candidate"]["correct"], 1)

    def test_unrequested_skill_and_missing_required(self):
        result = compare({"cases": [case(candidate=["check", "draft", "extra"])]})
        self.assertEqual(result["candidate"]["correct"], 0)
        self.assertEqual(result["baseline"]["missing"], 1)

    def test_invalid_inputs(self):
        for data in ({"cases": []}, {"cases": [case(), case()]}, {"cases": [case(before=[["check", "bad"]])]},
                     {"cases": [case(forbidden=["draft"])]}, {"cases": [case(candidate=["a", "a"])]},
                     {"cases": [case(before=[["check", "draft"], ["draft", "check"]])]},
                     {"cases": [case(candidate="check")]}, {"cases": [case(id=" ")]}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                compare(data)
        with self.assertRaises(ValueError):
            load_pairs('{"cases":[],"cases":[]}')
        with self.assertRaises(ValueError):
            compare(json.loads('{"cases":[{}]}'))
