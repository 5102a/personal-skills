import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from maintenance_shadow import compare
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_route import receipt


class ComparisonTest(unittest.TestCase):
    def setUp(self):
        self.data = dict(task="先诊断偶发故障再做测试先行的修复。", approved=True,
                         ordered_bundle=True, available=["test-first-developer", "bug-diagnostician"])

    def test_explicit_scope_and_unchanged_primary(self):
        self.assertEqual(compare(dict(self.data, approved=False))["requests"], [])
        self.assertEqual(len(compare(self.data)["requests"]), 1)
        self.assertEqual(compare(dict(self.data, ordered_bundle=False), shadow=True)["requests"], [])
        self.assertEqual(compare(dict(self.data, ordered_bundle=1), shadow=True)["requests"], [])
        requests = compare(self.data, shadow=True)["requests"]
        first = receipt(requests[0], True, True)
        choices = dict.fromkeys(self.data["available"], False)
        message = dict(content=json.dumps(choices))
        second = dict(model="gpt-6-luna", choices=[dict(finish_reason="stop", message=message)])
        replies = [dict(request=q, reply=dict(isError=False, structuredContent=r))
                   for q, r in zip(requests, [first, second])]
        result = compare(self.data, replies, shadow=True)
        self.assertEqual(result["primary"]["selected"], self.data["available"][::-1])
        self.assertEqual(result["shadow"], [])
        message["role"] = "user"
        self.assertIsNone(compare(self.data, replies, shadow=True)["shadow"])
        message["role"] = "assistant"
        first["needs_review"] = True
        message["content"] = json.dumps(dict.fromkeys(choices, True))
        self.assertEqual(compare(self.data, replies, shadow=True)["primary"]["status"], "review")
        self.assertEqual(compare(self.data, replies[::-1], shadow=True)["primary"]["status"], "review")
        self.assertIsNone(compare(dict(self.data, task="已更换"), replies, shadow=True)["shadow"])
        for bad in ['{}', '[]', '{"a":true,"a":false}', '{"a":1}', 'not json']:
            message["content"] = bad
            self.assertIsNone(compare(self.data, replies, shadow=True)["shadow"])


if __name__ == "__main__":
    unittest.main()
