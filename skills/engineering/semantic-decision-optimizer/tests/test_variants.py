import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from variants import prepare, tally


def spec():
    return dict(claim="首查对象", state="材料", views=[
        dict(angle="直接", question="查哪里", options=[["a", "逻辑"], ["b", "测试"]]),
        dict(angle="修复", question="先修什么", options=[["b", "断言"], ["a", "计算"]]),
        dict(angle="证据", question="哪项能确认", options=[["a", "结果"], ["b", "用例"]])])


def replies(data, choices):
    rows = []
    for args, label in zip(prepare(data), choices, strict=True):
        probs = {v: .9 if v == label else .1 for v in args["options"]}
        row = dict(choice=label, probabilities=probs, confidence=.9, needs_review=False,
                   cost_usd=0, elapsed_ms=1, model="fixed")
        rows.append(dict(receipt_id=str(len(rows)), args=args, response=row,
                         error=False, tool="choose_one"))
    return rows


class VariantsTest(unittest.TestCase):
    def test_each_dimension_must_change(self):
        for change in (dict(question="查 哪 里？"), dict(angle="直接！"),
                       dict(options=[["a", "逻辑"], ["b", "测试"]]),
                       dict(options=[["a", "测试"], ["b", "逻辑"]]),
                       dict(options=[["a", "计算"], ["c", "断言"]]),
                       dict(options=[["a", "计算"], ["b", "计算。"]])):
            data = spec()
            data["views"][1].update(change)
            with self.assertRaises(ValueError):
                prepare(data)

    def test_reorder_and_dissent(self):
        data = spec()
        rows = replies(data, ["逻辑", "计算", "用例"])
        result = tally(data, rows)
        self.assertEqual(result["votes"], ["a", "a", "b"])
        self.assertEqual(result["majority"], "a")
        self.assertTrue(result["review"])
        self.assertEqual(result["rankings"][1][0], dict(label="a", probability=.9))
        rows[0]["response"]["needs_review"] = True
        self.assertIsNone(tally(data, rows)["majority"])

    def test_reused_receipt_after_reordering(self):
        data = spec()
        data["views"][1]["options"] = data["views"][0]["options"][::-1]
        rows = replies(data, ["逻辑", "逻辑", "结果"])
        self.assertEqual(tally(data, rows)["majority"], "a")
        rows[1]["receipt_id"] = rows[0]["receipt_id"]
        with self.assertRaises(ValueError):
            tally(data, rows)

    def test_receipt_binding(self):
        data = spec()
        rows = replies(data, ["逻辑", "计算", "结果"])
        self.assertFalse(tally(data, rows)["review"])
        for damaged in (rows[:2], [rows[0]] * 3, rows[::-1], copy.deepcopy(rows)):
            if damaged == rows:
                damaged[2]["response"]["model"] = "other"
            with self.assertRaises(ValueError):
                tally(data, damaged)
