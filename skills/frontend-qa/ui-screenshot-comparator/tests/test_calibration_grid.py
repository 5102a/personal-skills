from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import calibrate
from comparison_core import DEFAULT_PARAMETERS


class CalibrationGridTests(unittest.TestCase):
    def test_full_grid_matches_scalar_evaluation_in_order(self) -> None:
        rng = np.random.default_rng(524)
        cases = []
        for index, expected in enumerate(("pass", "fail", "pass", "fail")):
            valid = rng.random((49, 81)) > .15
            signal = np.zeros(valid.shape, np.float32)
            for x, width in ((1, 2), (20, 5), (40, 10), (67, 11)):
                signal[5:10, x:x + width] = rng.choice([.06, .08, .1, .12, .15, .3])
            if index == 0:
                signal.fill(0)
            masks = [np.zeros_like(valid), rng.random(valid.shape) < .03, None, signal > 0]
            cases.append(dict(id=str(index), split="train", expected=expected, valid=valid,
                              expected_mask=masks[index], alignment={},
                              maps={"structure": signal / 4, "delta_e": signal * 11, "edge": signal}))
        baseline = DEFAULT_PARAMETERS
        with patch.object(calibrate, "combine_error", wraps=calibrate.combine_error) as combine, \
             patch.object(calibrate, "defect_components", wraps=calibrate.defect_components) as label:
            results = list(calibrate.evaluate_candidates(baseline, cases))
            self.assertEqual(combine.call_count, 4 * len(cases))
            self.assertEqual(label.call_count, 20 * len(cases))
        self.assertEqual(len(results), 240)
        for (params, metrics), original in zip(results, calibrate.candidate_parameters(baseline), strict=True):
            self.assertEqual(params, original)
            self.assertEqual(metrics, calibrate.evaluate(original, cases, "train"))

    def test_holdout_rejects_shared_pixels_or_source_group(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            image = np.random.default_rng(91).integers(0, 256, (36, 48, 3), dtype=np.uint8)
            variant = image.copy()
            variant[0, 0] ^= 1
            for name, data in (("original.png", image), ("copy.bmp", image), ("variant.png", variant)):
                self.assertTrue(cv2.imwrite(str(root / name), data))
            cases = [
                dict(id=split + label, split=split, expected=label, reference=name, actual=name)
                for split, name in (("train", "original.png"), ("validation", "variant.png"))
                for label in ("pass", "fail")
            ]
            path = root / "manifest.json"

            def reject(reason: str) -> None:
                path.write_text(json.dumps({"cases": cases}), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, reason):
                    calibrate.load_cases(path)

            for name in ("original.png", "copy.bmp"):
                cases[2]["actual"] = name
                reject("calibration_split_leakage:pixels")
            cases[2]["actual"] = "variant.png"
            cases[0]["source_group"] = "a"
            reject("source_group_missing_or_invalid")
            for case in cases:
                case["source_group"] = "a"
            reject("calibration_split_leakage:source_group")
