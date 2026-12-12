from __future__ import annotations

import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import compare_ui
import check_prerequisites


class CliSummaryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.image = self.root / "input.png"
        image = np.full((96, 160, 3), 246, np.uint8)
        cv2.rectangle(image, (16, 16), (144, 80), (54, 60, 68), 2)
        cv2.putText(image, "UI", (32, 54), cv2.FONT_HERSHEY_SIMPLEX, .65, (24, 28, 34), 1)
        self.assertTrue(cv2.imwrite(str(self.image), image))

    def invoke(self, name, *args, expected=0):
        output = self.root / name
        stdout = io.StringIO()
        argv = ["compare_ui.py", *map(str, args), "-o", str(output)]
        with patch.object(sys, "argv", argv), redirect_stdout(stdout):
            self.assertEqual(compare_ui.main(), expected)
        path = output / "report.json"
        raw = path.read_bytes()
        full = json.loads(raw)
        receipt = json.loads(stdout.getvalue())
        if "--summary" in args:
            self.assertEqual(len(stdout.getvalue().splitlines()), 1)
            self.assertEqual(receipt["status"], full["execution"]["status"])
            self.assertEqual(Path(receipt["report_path"]), path.resolve())
            self.assertEqual(receipt["report_sha256"], hashlib.sha256(raw).hexdigest())
            if expected:
                self.assertIsNone(receipt["overall_verdict"])
                self.assertIsNone(receipt["issue_count"])
                self.assertEqual(receipt["category_summary"], {})
                self.assertTrue(receipt["errors"][0]["message"])
                for key in ("code", "gate", "message"):
                    self.assertEqual(receipt["errors"][0][key], full["execution"]["errors"][0][key])
        else:
            self.assertEqual(receipt, full)
        return receipt, full, len(stdout.getvalue())

    def test_summary_preserves_atomic_report_and_artifacts(self):
        actual = self.root / "actual.png"
        image = cv2.imread(str(self.image))
        image[25:40, 80:110] = 0
        self.assertTrue(cv2.imwrite(str(actual), image))
        args = (self.image, actual, "--responsive-actual", actual)
        _, original, size = self.invoke("default", *args)
        receipt, full, short_size = self.invoke("summary", *args, "--summary")
        self.assertEqual(original, full)
        self.assertLess(short_size, size // 5)
        self.assertEqual(receipt["overall_verdict"], full["overall_verdict"])
        self.assertEqual(receipt["category_summary"], {k: v["verdict"] for k, v in full["category_summary"].items()})
        self.assertEqual(receipt["limitations"], [item["code"] for item in full["limitations"]])
        for verdict in ("warn", "fail", "not_evaluated"):
            self.assertEqual(receipt[verdict + "_count"], sum(atom["verdict"] == verdict for atom in full["atoms"]))
        self.assertEqual(receipt["issue_count"], receipt["warn_count"] + receipt["fail_count"])
        self.assertEqual(receipt["risks"]["responsive_status"], "not_evaluated")
        self.assertEqual(receipt["risks"]["fidelity_capture"], full["extensions"]["fidelity_capture"]["status"])
        for filename in full["artifacts"].values():
            self.assertTrue((self.root / "summary" / filename).is_file())

    def test_cli_thread_default_respects_host_and_explicit_limits(self):
        configure = check_prerequisites.configure_cli_threads
        with patch.object(sys, "platform", "win32"):
            with patch.dict(os.environ, {}, clear=True):
                configure()
                self.assertEqual(os.environ["OPENBLAS_NUM_THREADS"], "1")
            for name in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "GOTO_NUM_THREADS", "OPENBLAS_DEFAULT_NUM_THREADS"):
                with patch.dict(os.environ, {name: "3"}, clear=True):
                    configure()
                    self.assertEqual(dict(os.environ), {name: "3"})
        with patch.object(sys, "platform", "linux"), patch.dict(os.environ, {}, clear=True):
            configure()
            self.assertNotIn("OPENBLAS_NUM_THREADS", os.environ)

    def test_missing_inputs_and_conflicting_legacy_option(self):
        blocked, _, _ = self.invoke("missing", "--summary", expected=2)
        self.assertEqual(blocked["status"], "blocked")
        self.assertEqual(blocked["errors"][0]["code"], "required_input_missing")
        error, _, _ = self.invoke("legacy", self.image, self.image, "--legacy", "--summary", expected=2)
        self.assertEqual(error["status"], "error")
        self.assertEqual(error["errors"][0]["message"], "summary_is_only_for_atomic_mode")

    def test_dense_dividers_block_instead_of_execution_error(self):
        image = np.full((288, 512, 3), 255, np.uint8)
        image[100:261:5, 32:210] = 0
        self.assertTrue(cv2.imwrite(str(self.image), image))
        receipt, report, _ = self.invoke("dense", self.image, self.image, "--summary", expected=2)
        self.assertEqual(receipt["status"], "blocked")
        self.assertEqual(receipt["errors"][0]["code"], "entity_candidate_gate_exceeded")
        details = report["execution"]["errors"][0]["details"]
        self.assertGreater(details["count"], details["limit"])
        self.assertEqual(details["limit"], 32)

    def test_count_and_total_limits(self):
        # Inject test budgets only after production profile validation.
        original = compare_ui._load_atomic_context
        for code, settings in (
            ("entity_count_gate_exceeded", {"max_entities_per_side": 1}),
            ("candidate_complexity_gate_exceeded", {"max_candidates_per_entity": 64}),
        ):
            def context(*args):
                profile, metadata, color = original(*args)
                profile.atomic_acceptance["entity_contract"].update(settings)
                return profile, metadata, color

            image = np.full((288, 512, 3), 255, np.uint8)
            image[40:241:5, 32:210] = 0
            self.assertTrue(cv2.imwrite(str(self.image), image))
            with self.subTest(code=code), patch.object(compare_ui, "_load_atomic_context", context):
                receipt, _, _ = self.invoke(code, self.image, self.image, "--summary", expected=2)
                self.assertEqual(receipt["status"], "blocked")
                self.assertEqual(receipt["errors"][0]["gate"], "atomic_evidence")
                self.assertEqual(receipt["errors"][0]["code"], code)

    def test_unrelated_value_error_stays_error_even_with_matching_message(self):
        with patch.object(compare_ui, "evaluate_atomic", side_effect=ValueError("entity_candidate_gate_exceeded")):
            receipt, _, _ = self.invoke("error", self.image, self.image, "--summary", expected=2)
        self.assertEqual(receipt["status"], "error")
        self.assertEqual(receipt["errors"][0]["code"], "atomic_execution_error")
