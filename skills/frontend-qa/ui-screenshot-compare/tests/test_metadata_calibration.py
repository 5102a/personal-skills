from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np


SKILL_DIR = Path(__file__).resolve().parents[1]
SCRIPTS = SKILL_DIR / "scripts"
sys.path.insert(0, str(SCRIPTS))

from atomic_capture import route_capture  # noqa: E402
from atomic_profile import apply_legacy_calibration, load_atomic_profile  # noqa: E402
from metadata_loader import load_optional_metadata  # noqa: E402


PROFILE = SKILL_DIR / "assets/templates/profiles/web-web-strict.json"


def source_payload(status: str, *, renderer: str = "figma") -> dict:
    declared_errors = [] if status == "valid" else [{
        "code": "source_invalid" if status == "invalid" else "source_partial",
        "message": "untrusted export" if status == "invalid" else "field trust unavailable", "field": "$",
    }]
    return {
        "schema_version": "1.0", "extensions": {},
        "sources": [{
            "source_namespace": "dom:actual", "side": "actual", "status": status,
            "errors": declared_errors,
            "renderer": {"kind": renderer, "name": renderer, "version": None},
            "capture": {
                "viewport": None, "dpr": None, "fonts": "known", "locale": "known",
                "theme": "known", "color_profile": "known", "data_animation_state": "known",
            },
            "coordinate_system": None, "regions": [],
            "provenance": {"source_type": "test", "source_uri": None, "captured_at": None, "tool": None},
            "source_confidence": {"score": .95, "level": "high", "basis": ["fixture"]},
            "extensions": {},
        }],
    }


class MetadataTrustTests(unittest.TestCase):
    def test_invalid_source_cannot_create_renderer_error(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "invalid.json"
            path.write_text(json.dumps(source_payload("invalid")))
            metadata = load_optional_metadata(None, path)
        self.assertEqual(metadata["capture_facts"], [])
        routed = route_capture(
            metadata, "web", "web", {"status": "pass", "best_scale": 1.0},
            SimpleNamespace(status="unknown", mismatch=False),
        )
        self.assertEqual(routed["errors"], [])

    def test_partial_source_without_field_trust_is_diagnostic_only(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "partial.json"
            path.write_text(json.dumps(source_payload("partial", renderer="web")))
            metadata = load_optional_metadata(None, path)
        self.assertEqual(metadata["status"], "partial")
        self.assertEqual(metadata["capture_facts"], [])
        self.assertEqual(metadata["region_proposals"], [])
        self.assertEqual(metadata["sources"][0]["errors"][0]["code"], "source_partial")


class CalibrationProducerConsumerTests(unittest.TestCase):
    def test_real_calibration_output_is_accepted_by_atomic_consumer(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plain = np.full((64, 96, 3), 245, np.uint8)
            cv2.rectangle(plain, (8, 8), (80, 52), (180, 180, 180), 2)
            changed = plain.copy(); cv2.rectangle(changed, (10, 10), (70, 48), (20, 20, 20), -1)
            for name, image in (("pass-ref.png", plain), ("pass-act.png", plain), ("fail-ref.png", plain), ("fail-act.png", changed)):
                cv2.imwrite(str(root / name), image)
            holdout = np.full((80, 112, 3), 235, np.uint8)
            cv2.circle(holdout, (54, 38), 29, (140, 140, 140), 3)
            holdout_changed = holdout.copy()
            cv2.circle(holdout_changed, (54, 38), 23, (12, 12, 12), -1)
            cv2.imwrite(str(root / "holdout.png"), holdout)
            cv2.imwrite(str(root / "holdout-changed.png"), holdout_changed)
            manifest = {
                "profile_name": "producer-consumer",
                "renderer_profile": {"path": str(PROFILE), "schema_version": "1.1", "profile_name": "web-web-strict"},
                "alignment": {"mode": "auto", "max_shift": 32, "min_overlap_ratio": .8, "min_alignment_score": .1},
                "cases": [
                    {"id": "train-pass", "split": "train", "reference": "pass-ref.png", "actual": "pass-act.png", "expected": "pass"},
                    {"id": "train-fail", "split": "train", "reference": "fail-ref.png", "actual": "fail-act.png", "expected": "fail"},
                    {"id": "validation-pass", "split": "validation", "reference": "holdout.png", "actual": "holdout.png", "expected": "pass"},
                    {"id": "validation-fail", "split": "validation", "reference": "holdout.png", "actual": "holdout-changed.png", "expected": "fail"},
                ],
            }
            manifest_path = root / "manifest.json"; manifest_path.write_text(json.dumps(manifest))
            output = root / "output"
            completed = subprocess.run(
                [sys.executable, "-B", str(SCRIPTS / "calibrate.py"), "--manifest", str(manifest_path),
                 "--output-dir", str(output), "--min-improvement", "0"],
                text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            report_path = output / "calibration-report.json"
            report = json.loads(report_path.read_text())
            self.assertTrue(report["accepted"])
            base = load_atomic_profile(PROFILE, "web", "web", SKILL_DIR)
            inherited = apply_legacy_calibration(base, Path(report["profile_path"]), report_path)
            proof = inherited.identity()["legacy_calibration_parent"]
            self.assertEqual(proof["base_profile_identity"], report["base_profile_identity"])
            self.assertEqual(proof["inheritance_scope"], ["legacy_pixel_parameters"])


if __name__ == "__main__":
    unittest.main()
