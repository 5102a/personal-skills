import io
import json
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/check_pr_runs.py"
EXAMPLE = ROOT / "assets/examples/pr-runs.json"


class PrRunsTest(unittest.TestCase):
    def setUp(self):
        self.row = json.loads(EXAMPLE.read_bytes())[0]
        self.analyze = runpy.run_path(str(SCRIPT))["analyze"]

    def test_report_without_a_decision(self):
        result = self.analyze([self.row])
        self.assertEqual(result["samples"], 1)
        self.assertEqual(result["effective"], 0)
        self.assertEqual(result["extra_wait_seconds"]["median"], 5)
        self.assertEqual(result["business_to_merge_seconds"]["median"], 57)
        self.assertEqual(result["rows"][0]["review"], "pending")
        self.assertEqual(result["retries"]["known"], 1)
        self.assertEqual(result["retries"]["total"], 0)
        self.assertIsNone(result["cost_nanousd"]["total"])

    def test_only_decisions_for_the_expected_combination_are_effective(self):
        review = self.row["review"]
        for result in ("clear", "findings"):
            review["result"] = result
            self.assertEqual(self.analyze([self.row])["effective"], 1)
        for key in ("head", "version"):
            original = review.pop(key)
            self.assertEqual(self.analyze([self.row])["effective"], 0)
            review[key] = "old"
            stale = self.analyze([self.row])
            self.assertEqual(stale["effective"], 0)
            self.assertEqual(stale["extra_wait_seconds"]["missing"], 1)
            self.assertIsNone(stale["retries"]["total"])
            review[key] = original
        del self.row["version"]
        unverified = self.analyze([self.row])
        self.assertEqual(unverified["effective"], 0)
        self.assertEqual(unverified["rows"][0]["review_match"], "head_only")
        self.assertEqual(unverified["extra_wait_seconds"]["median"], 5)

    def test_partial_samples_and_retries(self):
        earlier = dict(self.row, pr="example/2", merged=None,
                       review=dict(self.row["review"], finished="2026-01-02T02:02:01+01:00",
                                   retries=2, cost_nanousd=44058))
        ongoing = dict(self.row, pr="example/3", review={"head": "h1", "result": "running"})
        result = self.analyze([self.row, earlier, ongoing])
        self.assertEqual(result["extra_wait_seconds"], {"known": 2, "missing": 1, "median": 2.5, "max": 5})
        self.assertEqual(result["business_to_merge_seconds"]["known"], 2)
        self.assertEqual(result["retries"]["known"], 2)
        self.assertEqual(result["retries"]["total"], 2)
        self.assertEqual(result["cost_nanousd"]["known"], 1)
        self.assertEqual(result["cost_nanousd"]["total"], 44058)

    def test_modes_and_business_results_stay_independent(self):
        self.row["review"]["result"] = "clear"
        self.row["business"]["result"] = "failure"
        self.row["mode"] = "advisory"
        result = self.analyze([self.row])
        self.assertEqual(result["rows"][0]["business"], "failure")
        self.assertEqual(result["effective"], 1)
        self.assertIsNone(result["extra_wait_seconds"]["median"])
        self.assertIsNone(result["business_to_merge_seconds"]["median"])
        paused = self.analyze([dict(self.row, mode="paused", review=None)])
        self.assertEqual(paused["effective"], 0)
        self.assertEqual(paused["active"], 0)
        self.assertIsNone(paused["extra_wait_seconds"]["median"])
        self.assertIsNone(paused["retries"]["total"])

    def test_unmatched_business_or_conflicting_versions(self):
        self.row["business"]["head"] = "other"
        result = self.analyze([self.row])
        self.assertEqual(result["business_to_merge_seconds"]["missing"], 1)
        self.assertEqual(result["extra_wait_seconds"]["missing"], 1)
        self.row["business"].update(head="h1", version="v2")
        del self.row["version"]
        self.assertIsNone(self.analyze([self.row])["extra_wait_seconds"]["median"])

    def test_reject_malformed_or_duplicate_observations(self):
        for records in ([], {}, [None], [self.row, self.row], [dict(self.row, mode="optional")],
                        [dict(self.row, version="")], [dict(self.row, head=None)],
                        [dict(self.row, pr=" ")], [dict(self.row, typo=True)],
                        [dict(self.row, business=[])], [dict(self.row, review=0)]):
            with self.subTest(records=records), self.assertRaises(ValueError):
                self.analyze(records)
        for fields in ({"result": "success"}, {"result": "running"}, {"head": True},
                       {"retries": False}, {"retries": -1}, {"cost_nanousd": 1.5}, {"cost_nanousd": -1},
                       {"finished": "2026-01-01"}, {"finished": "2026-01-01T00:00:00"},
                       {"finished": 1234}, {"finish": "2026-01-01T01:01:01Z"}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.analyze([dict(self.row, review=dict(self.row["review"], **fields))])

    def test_stdin_cli_and_duplicate_json_keys(self):
        import contextlib
        import io
        from unittest.mock import patch

        main = runpy.run_path(str(SCRIPT))["main"]
        with patch("sys.argv", [str(SCRIPT), "-"]):
            stdout = io.StringIO()
            with patch("sys.stdin", io.StringIO(json.dumps([self.row]))), contextlib.redirect_stdout(stdout):
                main()
            self.assertEqual(json.loads(stdout.getvalue()), self.analyze([self.row]))
            bad = json.dumps([self.row]).replace('"pending"', '"pending", "result": "clear"')
            with patch("sys.stdin", io.StringIO(bad)), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as caught:
                    main()
                self.assertEqual(caught.exception.code, 2)

    def test_unknown_identity_cannot_bind_or_split_observations(self):
        for key in ("head", "version"):
            for marker in ("unknown", "N/A", "未知", "None", "-", "TBD", "pending"):
                with self.subTest(key=key, marker=marker), self.assertRaises(ValueError):
                    self.analyze([dict(self.row, **{key: marker})])
        ambiguous = dict(self.row, version=None)
        for rows in ([ambiguous, self.row], [self.row, ambiguous]):
            with self.assertRaises(ValueError):
                self.analyze(rows)

    def test_other_modes_do_not_count_as_active_or_as_zero_cost(self):
        self.row["review"]["result"] = "clear"
        for mode in ("paused", "unknown"):
            result = self.analyze([dict(self.row, mode=mode)])
            self.assertEqual(result["active"], 0)
            self.assertEqual(result["effective"], 0)
            self.assertIsNone(result["extra_wait_seconds"]["median"])
            self.assertIsNone(result["retries"]["total"])
            self.assertEqual(result["business_to_merge_seconds"]["median"], 57)

    def test_same_head_distinct_combinations_and_missing_versions(self):
        self.row["review"].update(result="clear", cost_nanousd=0)
        other = dict(self.row, version="v2")
        stale = self.analyze([self.row, other])
        self.assertEqual(stale["samples"], 2)
        self.assertEqual(stale["effective"], 1)
        self.assertEqual(stale["extra_wait_seconds"]["known"], 1)
        self.assertEqual(stale["business_to_merge_seconds"]["known"], 1)
        self.assertEqual(stale["cost_nanousd"]["known"], 1)
        self.assertEqual(stale["cost_nanousd"]["total"], 0)
        other["business"] = dict(other["business"], version="v2")
        other["review"] = dict(other["review"], version="v2")
        self.assertEqual(self.analyze([self.row, other])["effective"], 2)
        other["review"]["version"] = None
        unbound = self.analyze([self.row, other])
        self.assertEqual(unbound["effective"], 1)
        self.assertEqual(unbound["extra_wait_seconds"]["known"], 1)
        self.assertEqual(unbound["cost_nanousd"]["known"], 1)
        other["business"]["version"] = None
        self.assertEqual(self.analyze([other])["business_to_merge_seconds"]["known"], 0)

    def test_utf8_pipe_ignores_console_encoding(self):
        self.row["version"] = self.row["review"]["version"] = "未知"
        self.row["review"]["result"] = "clear"
        raw = json.dumps([self.row], ensure_ascii=False).encode("utf-8")
        with io.TextIOWrapper(io.BytesIO(raw), encoding="cp1252") as stream:
            with patch("sys.stdin", stream), patch("sys.argv", ["check_pr_runs", "-"]), \
                    patch("sys.stderr", io.StringIO()), patch("sys.stdout", io.StringIO()):
                with self.assertRaises(SystemExit) as stopped:
                    runpy.run_path(str(SCRIPT))["main"]()
                self.assertEqual(stopped.exception.code, 2)

    def test_bad_time_offsets_and_missing_mode(self):
        for offset in ("+00:60", "-15:00", "+14:01", "+24:00", "-00:00"):
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                self.analyze([dict(self.row, merged="2026-01-02T01:03:00" + offset)])
        self.row["review"]["result"] = "clear"
        del self.row["mode"]
        with self.assertRaises(ValueError):
            self.analyze([self.row])


if __name__ == "__main__":
    unittest.main()
