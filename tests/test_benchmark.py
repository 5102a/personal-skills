import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import benchmark


class BenchmarkTests(unittest.TestCase):
    def test_tail_requires_thirty_pairs_and_uses_nearest_rank(self):
        rows = [{"ms": i} for i in range(30, 0, -1)]
        self.assertIsNone(benchmark.aggregate(rows[:-1])["ms"]["p95"])
        self.assertEqual(benchmark.aggregate(rows)["ms"], {"median": 15.5, "p95": 29})

    def test_different_results_abort_before_reporting_speedup(self):
        argv = ["benchmark.py", "--baseline", "old", "--workload", "ui", "--runs", "1"]
        results = [({"total_ms": 500}, "first"), ({"total_ms": 2}, "changed")]
        with patch.object(sys, "argv", argv), patch.object(benchmark, "make_pair"), \
                patch.object(benchmark, "screenshot", side_effect=results), patch("builtins.print") as output:
            with self.assertRaisesRegex(RuntimeError, "observable results differ"):
                benchmark.main()
            output.assert_not_called()

    def test_query_must_preserve_other_sessions(self):
        with tempfile.TemporaryDirectory() as td:
            fixture = Path(td)

            def broken_list(*_):
                victim = next(fixture.rglob("*.md"))
                victim.write_bytes(b"unexpected change")
                return 0.1, b"count: 1\n"

            with patch.object(benchmark, "invoke", side_effect=broken_list):
                with self.assertRaisesRegex(RuntimeError, "session changed"):
                    benchmark.sessions(benchmark.ROOT, fixture, "bash", 1, 1)
