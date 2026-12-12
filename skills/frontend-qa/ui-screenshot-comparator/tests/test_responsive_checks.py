from __future__ import annotations

import sys
import unittest
from pathlib import Path

import cv2
import numpy as np


SKILL_DIR = Path(__file__).resolve().parents[1]
SCRIPTS = SKILL_DIR / "scripts"
sys.path.insert(0, str(SCRIPTS))

from atomic_profile import load_atomic_profile  # noqa: E402
from responsive_checks import analyze_responsive  # noqa: E402


PROFILE = SKILL_DIR / "assets/templates/profiles/figma-web-balanced.json"


def draw_badge(image: np.ndarray, x: int, y: int, *, fill: tuple[int, int, int]) -> None:
    width, height, radius = 112, 42, 21
    cv2.rectangle(image, (x + radius, y), (x + width - radius, y + height), fill, -1)
    cv2.circle(image, (x + radius, y + radius), radius, fill, -1)
    cv2.circle(image, (x + width - radius, y + radius), radius, fill, -1)
    cv2.putText(image, "OPEN", (x + 17, y + 28), cv2.FONT_HERSHEY_SIMPLEX, .52, (30, 82, 45), 1, cv2.LINE_AA)


def responsive_fixture(width: int, *, changed_fill: bool = False, clipped: bool = False) -> np.ndarray:
    image = np.full((520, width, 3), 252, np.uint8)
    positions = [(40, 80), (210, 80), (380, 80)] if width >= 620 else [(40, 80), (210, 80), (40, 160)]
    for index, (x, y) in enumerate(positions):
        if clipped and index == 2:
            x = width - 70
        fill = (220, 220, 220) if changed_fill and index == 1 else (208, 240, 216)
        draw_badge(image, x, y, fill=fill)
    return image


class ResponsiveChecksTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        profile = load_atomic_profile(PROFILE, "figma", "web", SKILL_DIR)
        cls.parameters = profile.atomic_acceptance["algorithm_parameters"]

    def test_reflow_at_different_widths_does_not_compare_absolute_positions(self) -> None:
        report = analyze_responsive(
            [("wide", responsive_fixture(760)), ("narrow", responsive_fixture(500))],
            self.parameters,
        )
        self.assertEqual(report["status"], "complete")
        self.assertEqual(report["verdict"], "pass")
        self.assertFalse(any(check["code"] == "absolute_position_delta" for check in report["checks"]))

    def test_component_clipped_by_viewport_edge_fails(self) -> None:
        report = analyze_responsive(
            [("wide", responsive_fixture(760)), ("narrow", responsive_fixture(500, clipped=True))],
            self.parameters,
        )
        self.assertEqual(report["verdict"], "fail")
        self.assertTrue(any(check["code"] == "component_edge_clipping" and check["verdict"] == "fail" for check in report["checks"]))

    def test_compact_component_style_change_warns_across_viewports(self) -> None:
        report = analyze_responsive(
            [("wide", responsive_fixture(760)), ("narrow", responsive_fixture(500, changed_fill=True))],
            self.parameters,
        )
        self.assertIn(report["verdict"], {"warn", "fail"})
        self.assertTrue(any(check["code"] == "compact_control_style_changed" for check in report["checks"]))

    def test_same_dimensions_are_not_a_responsive_evaluation(self) -> None:
        report = analyze_responsive(
            [("first", responsive_fixture(760)), ("second", responsive_fixture(760))],
            self.parameters,
        )
        self.assertEqual(report["status"], "not_evaluated")
        self.assertEqual(report["reason"], "responsive_requires_distinct_viewport_sizes")


if __name__ == "__main__":
    unittest.main()
