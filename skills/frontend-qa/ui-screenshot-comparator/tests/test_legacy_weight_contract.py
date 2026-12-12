from __future__ import annotations

import copy
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path


SKILL_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_DIR / "scripts"))

from atomic_profile import ProfileError, _validate_calibrated_parameters, load_atomic_profile  # noqa: E402


PROFILE = SKILL_DIR / "assets/templates/profiles/web-web-strict.json"


class LegacyWeightContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.parameters = load_atomic_profile(PROFILE, "web", "web", SKILL_DIR).legacy_parameters

    def test_each_weight_must_be_finite_nonnegative_number(self) -> None:
        variants = {
            "negative": {"structure": -.1, "color": .5, "edge": .6},
            "nan": {"structure": math.nan, "color": .5, "edge": .5},
            "positive_infinity": {"structure": math.inf, "color": 0, "edge": 0},
            "boolean": {"structure": True, "color": 0, "edge": 0},
        }
        for name, weights in variants.items():
            with self.subTest(name=name):
                parameters = copy.deepcopy(self.parameters); parameters["weights"] = weights
                with self.assertRaises(ProfileError):
                    _validate_calibrated_parameters(parameters)

    def test_finite_nonnegative_weights_summing_to_one_are_valid(self) -> None:
        parameters = copy.deepcopy(self.parameters)
        parameters["weights"] = {"structure": .25, "color": .5, "edge": .25}
        validated = _validate_calibrated_parameters(parameters)
        self.assertEqual(validated["weights"], parameters["weights"])

    def test_base_renderer_profile_rejects_negative_legacy_weight(self) -> None:
        payload = json.loads(PROFILE.read_text())
        payload["legacy_pixel_parameters"]["weights"] = {"structure": -.1, "color": .5, "edge": .6}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "negative-weight.json"
            path.write_text(json.dumps(payload))
            with self.assertRaises(ProfileError):
                load_atomic_profile(path, "web", "web", SKILL_DIR)


if __name__ == "__main__":
    unittest.main()
