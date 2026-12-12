import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from observations import MAX_BYTES, parse_snapshot


TARGET = {"project": "org/tool", "branch": "main", "revision": "a" * 40}


def sample():
    return dict(TARGET, schema=1, observed_at="2025-01-02T03:04:05Z")


def job(**changes):
    return dict({"id": "j1", "event": "pr", "revision": "b" * 40, "outcome": "success",
                 "seconds": 8, "quality_s": 4, "install_s": 3}, **changes)


def parse(data):
    return parse_snapshot(json.dumps(data).encode(), TARGET)


class SnapshotTests(unittest.TestCase):
    def test_no_policy_is_unknown_not_an_exemption(self):
        report = parse(sample())
        self.assertIsNone(report["policy"]["approvals"])
        self.assertIsNone(report["policy"]["private_reporting"])
        self.assertIsNone(report["ci"])

    def test_optional_zeros_are_not_missing(self):
        report = parse(dict(sample(), policy={"approvals": 0, "strict": False}, jobs=[]))
        self.assertEqual(report["policy"]["approvals"], 0)
        self.assertIs(report["policy"]["strict"], False)
        self.assertEqual(report["ci"]["sample_size"], 0)
        self.assertIsNone(report["ci"]["job_seconds"])

    def test_target_bound_to_three_independent_identifiers(self):
        for field, value in (("branch", "dev"), ("project", "other/tool"), ("revision", "b" * 40)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                parse({**sample(), field: value})
        with self.assertRaises(ValueError):
            parse_snapshot(json.dumps(sample()).encode(), {})

    def test_bad_format_dates_and_unexpected_fields(self):
        for obj in ({"schema": True}, {"schema": 2}, {"observed_at": "2024-01-03"},
                    {"observed_at": "2024-02-31T00:00:00Z"}, {"observed_at": "9999-01-01T00:00:00Z"},
                    {"policy": []}, {"jobs": None}, {"extra": "redacted"}):
            with self.subTest(obj=obj), self.assertRaises(ValueError):
                parse({**sample(), **obj})

    def test_bad_counts_and_boolean_coercion_rejected(self):
        for key, value in [("writers", True), ("required_checks", -1), ("approvals", 1.0),
                           ("private_reporting", "false"), ("self_approval", 0), ("unknown", 5)]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                parse(dict(sample(), policy={key: value}))

    def test_reject_duplicate_keys_and_limit_input(self):
        raw = json.dumps(sample()).replace('"schema": 1', '"schema": 2, "schema": 1').encode()
        for invalid in (raw, b" " * (MAX_BYTES + 1), b"\xff", b"not-json", b"[" * 2500):
            with self.assertRaises(ValueError):
                parse_snapshot(invalid, TARGET)

    def test_include_failed_attempts_keep_events_separate(self):
        data = dict(sample(), jobs=[job(), job(id="j2", event="main", outcome="failure", seconds=10)])
        result = parse(data)["ci"]
        self.assertEqual(result["events"], {"pr": 1, "main": 1})
        self.assertEqual(result["outcomes"], {"success": 1, "failure": 1})
        self.assertEqual(result["job_seconds"], 18)
        self.assertEqual((result["install_s"], result["quality_s"]), (6, 8))

    def test_partial_timings_stay_unknown(self):
        second = job(id="j2", outcome="cancelled")
        del second["install_s"]
        result = parse(dict(sample(), jobs=[job(), second]))["ci"]
        self.assertEqual(result["job_seconds"], 16)
        self.assertIsNone(result["install_s"])
        self.assertEqual(result["quality_s"], 8)

    def test_repeated_jobs_and_unusable_samples(self):
        for jobs in ([job(), job()], [job(id="")], [job(revision="b123")], [job(outcome="waiting")],
                     [job(event="unknown")], [job(seconds=-1)], [job(install_s=True)],
                     [job(quality_s=7)], [job(seconds=1.5)], [job(extra=0)], [{}], [None] * 2001):
            with self.assertRaises(ValueError):
                parse(dict(sample(), jobs=jobs))


if __name__ == "__main__":
    unittest.main()
