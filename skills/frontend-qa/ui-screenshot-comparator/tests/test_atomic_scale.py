from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np


SKILL_DIR = Path(__file__).resolve().parents[1]
SCRIPTS = SKILL_DIR / "scripts"
sys.path.insert(0, str(SCRIPTS))

from atomic_profile import ProfileError, load_atomic_profile  # noqa: E402
from atomic_scale import scale_consistency_gate  # noqa: E402
from atomic_acceptance import evaluate_atomic  # noqa: E402
import atomic_scale  # noqa: E402


PROFILE_PATH = SKILL_DIR / "assets/templates/profiles/web-web-strict.json"


def fixture() -> np.ndarray:
    image = np.full((180, 280, 3), 247, np.uint8)
    cv2.rectangle(image, (12, 14), (267, 165), (235, 238, 242), -1)
    cv2.rectangle(image, (12, 14), (267, 165), (61, 66, 74), 2, cv2.LINE_AA)
    cv2.rectangle(image, (27, 32), (121, 68), (42, 95, 190), -1)
    cv2.putText(image, "Atomic UI", (35, 56), cv2.FONT_HERSHEY_SIMPLEX, .55, (250, 250, 250), 1, cv2.LINE_AA)
    for index, width in enumerate((188, 153, 201, 116)):
        y = 88 + 17 * index
        cv2.line(image, (29, y), (29 + width, y), (72, 77, 85), 2, cv2.LINE_AA)
    cv2.circle(image, (238, 49), 13, (214, 94, 48), -1, cv2.LINE_AA)
    # At least ~2 px per 0.5% on each axis, matching normal UI screenshot scale.
    return cv2.resize(image, None, fx=2, fy=2, interpolation=cv2.INTER_NEAREST)


def fixed_canvas_scale(image: np.ndarray, sx: float, sy: float) -> np.ndarray:
    height, width = image.shape[:2]
    matrix = cv2.getRotationMatrix2D(((width - 1) / 2, (height - 1) / 2), 0, sx)
    matrix[1, 1] = sy
    matrix[1, 2] = (height - 1) / 2 - sy * (height - 1) / 2
    return cv2.warpAffine(image, matrix, (width, height), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=(247, 247, 247))


class ScaleConsensusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.profile = load_atomic_profile(PROFILE_PATH, "web", "web", SKILL_DIR)
        cls.config = cls.profile.alignment["scale_consistency"]
        cls.image = fixture()

    def gate(self, actual: np.ndarray) -> dict:
        return scale_consistency_gate(self.image, actual, max_shift=6, config=self.config)

    def assert_ambiguous_pass(self, actual: np.ndarray) -> dict:
        result = self.gate(actual)
        self.assertEqual(result["status"], "pass", result)
        self.assertEqual(result["confirmation"]["mode"], "axis_consensus_v1")
        self.assertFalse(result["diagnostic_resample_used_for_metrics"])
        return result

    def test_identical_crop_blur_and_subpixel_aa_pass(self) -> None:
        cases = [
            self.image.copy(),
            self.image[2:-2, 3:-3],
            cv2.GaussianBlur(self.image, (3, 3), .55),
            cv2.warpAffine(self.image, np.float32([[1, 0, .35], [0, 1, .2]]), (self.image.shape[1], self.image.shape[0]), flags=cv2.INTER_LINEAR, borderValue=(247, 247, 247)),
        ]
        for actual in cases:
            with self.subTest(shape=actual.shape):
                result = self.gate(actual)
                self.assertEqual(result["status"], "pass")
                if actual.shape == self.image.shape and np.array_equal(actual, self.image):
                    self.assertFalse(result["executed"])
                    self.assertEqual(result["reason"], "same_raw_extent_fast_path")

    def test_scale_gate_never_resamples_source_pixels(self) -> None:
        with mock.patch.object(atomic_scale.cv2, "resize", side_effect=AssertionError("resize forbidden")):
            result = self.gate(self.image.copy())
        self.assertEqual(result["status"], "pass")
        self.assertFalse(result["diagnostic_resample_used_for_metrics"])

    def test_column_reflow_and_single_axis_changes_are_ambiguous_pass(self) -> None:
        reflow = self.image.copy()
        reflow[:, 310:] = np.roll(reflow[:, 310:], 14, axis=1)
        x_only = cv2.resize(self.image, None, fx=1.02, fy=1.0, interpolation=cv2.INTER_LINEAR)
        y_only = cv2.resize(self.image, None, fx=1.0, fy=1.02, interpolation=cv2.INTER_LINEAR)
        for actual in (reflow, x_only, y_only):
            result = self.assert_ambiguous_pass(actual)
            self.assertIn(result["diagnostic"], {"raw_extent_match_or_nonuniform_layout", "exact_crop_or_intersection"})

    def test_external_half_and_one_percent_isotropic_resize_block(self) -> None:
        for scale in (1.005, 1.01):
            with self.subTest(scale=scale):
                actual = cv2.resize(self.image, None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR)
                result = self.gate(actual)
                self.assertEqual(result["status"], "blocked", result)
                self.assertTrue(result["confirmation"]["consensus"])

    def test_fixed_canvas_resize_is_not_normalized_and_raw_atomic_metrics_fail(self) -> None:
        for scale in (1.005, 1.01):
            with self.subTest(scale=scale):
                actual = fixed_canvas_scale(self.image, scale, scale)
                result = self.gate(actual)
                self.assertEqual(result["status"], "pass", result)
                self.assertFalse(result["resampling_used"])
                atomic = evaluate_atomic(
                    self.image, actual, np.ones(self.image.shape[:2], bool),
                    self.profile, alignment_score=result["identity_score"],
                )
                self.assertEqual(atomic["overall_verdict"], "fail")

    def test_report_records_raw_extents_and_no_resampling_contract(self) -> None:
        result = self.gate(cv2.resize(self.image, None, fx=1.01, fy=1.01, interpolation=cv2.INTER_LINEAR))
        self.assertEqual(result["searches"], {})
        self.assertEqual(result["confirmation"]["method"], "raw_extent_no_resample_v1")
        self.assertFalse(result["resampling_used"])
        self.assertEqual(result["raw_extent"]["reference"], {"width": 560, "height": 360})
        self.assertIsInstance(result["confirmation"]["reasons"], list)
        self.assertEqual(result["support_policy"]["mode"], "original_pixel_intersection")


class ScaleProfileContractTests(unittest.TestCase):
    def test_unknown_or_missing_scale_confirmation_field_is_error(self) -> None:
        base = json.loads(PROFILE_PATH.read_text())
        missing = copy.deepcopy(base)
        del missing["alignment"]["scale_consistency"]["confirmation_mode"]
        unknown = copy.deepcopy(base)
        unknown["alignment"]["scale_consistency"]["unexpected"] = True
        with tempfile.TemporaryDirectory() as directory:
            for index, payload in enumerate((missing, unknown)):
                path = Path(directory) / f"bad-{index}.json"
                path.write_text(json.dumps(payload))
                with self.assertRaises(ProfileError):
                    load_atomic_profile(path, "web", "web", SKILL_DIR)

    def test_invalid_confirmation_numbers_and_enum_are_error(self) -> None:
        base = json.loads(PROFILE_PATH.read_text())
        variants = []
        bad_gain = copy.deepcopy(base)
        bad_gain["alignment"]["scale_consistency"]["min_axis_correlation_gain"] = True
        variants.append(bad_gain)
        bad_disagreement = copy.deepcopy(base)
        bad_disagreement["alignment"]["scale_consistency"]["max_axis_scale_disagreement"] = .01
        variants.append(bad_disagreement)
        bad_mode = copy.deepcopy(base)
        bad_mode["alignment"]["scale_consistency"]["confirmation_mode"] = "none"
        variants.append(bad_mode)
        with tempfile.TemporaryDirectory() as directory:
            for index, payload in enumerate(variants):
                path = Path(directory) / f"invalid-{index}.json"
                path.write_text(json.dumps(payload))
                with self.assertRaises(ProfileError):
                    load_atomic_profile(path, "web", "web", SKILL_DIR)


if __name__ == "__main__":
    unittest.main()
