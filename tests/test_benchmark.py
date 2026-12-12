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

    def test_sessions_validate_receipts_before_reporting_speedup(self):
        good = (b"# Active Session\n\n- session_id: probe\n- task: inspect fixture\n"
                b"- scope: README.md\n- conflicts: none\n- status: in_progress\n"
                b"- next_step: check result\n- lease_seconds: 21600\n"
                b"- created_at_epoch: 100\n- updated_at_epoch: 100\n- expires_at_epoch: 21700\n")
        listing = b"project_slug: bench\nstatus: empty\n"
        argv = ["benchmark.py", "--baseline", "old", "--sessions", "0", "--runs", "1", "--progress"]

        def fake(tree, sandbox, args):
            probe = sandbox / "project-context/bench/active-sessions/probe.md"
            if "list_active_sessions.sh" in args[3]:
                return 1, listing
            if "upsert_active_session.sh" in args[3]:
                probe.write_bytes(saved if tree == benchmark.ROOT else good)
            else:
                probe.unlink()
            return 1, b"project_slug: bench\nstatus: ok\n" + (extra if tree == benchmark.ROOT else b"")

        extra = b""
        with patch.object(sys, "argv", argv), patch("benchmark.time.time", return_value=100.9), \
                patch("benchmark.invoke", side_effect=fake), \
                patch("gate.resolve_bash_runner", return_value=("bash", "native")), \
                patch("builtins.print") as output:
            for saved in (good.replace(b"21600", b"216000"), good + b"- lease_seconds: 21600\n",
                          good + b"- task: something else\n", good.replace(b"- scope:", b"- other_scope:"),
                          good.replace(b"probe", b"probe-other"),
                          good.replace(b"README.md", b"README.md-other"),
                          good.replace(b"in_progress", b"in_progress_wrong"),
                          good.replace(b"21700", b"4102444800"),
                          good.replace(b": 100\n", b": 86500\n").replace(b"21700", b"108100"),
                          good.replace(b"- updated_at_epoch: 100\n", b""),
                          good.replace(b"created_at_epoch: 100", b"created_at_epoch: 99"),
                          good.replace(b"21700", b"21700x"),
                          good + b"- updated_at_epoch: 100\n"):
                with self.subTest(saved=saved):
                    with self.assertRaises(RuntimeError):
                        benchmark.main()
                    output.assert_not_called()
            saved = good
            extra = b"message: changed\n"
            with self.assertRaisesRegex(RuntimeError, "observable results differ"):
                benchmark.main()
            output.assert_not_called()
            extra = b""
            benchmark.main()
            self.assertIn('"ratio"', output.call_args.args[0])

    def test_sessions_reject_invalid_listing(self):
        with tempfile.TemporaryDirectory() as td:
            for result in (b"status: ok\ncount: 1\ncount: 1\n",
                           b"status: ok\nwrong_count: 1\n", b"status: empty\ncount: 1\n"):
                output = b"project_slug: bench\n" + result
                with self.subTest(result=result), patch.object(benchmark, "invoke", return_value=(1, output)):
                    with self.assertRaisesRegex(RuntimeError, "listing"):
                        benchmark.sessions(benchmark.ROOT, Path(td), "bash", 1, 1)
