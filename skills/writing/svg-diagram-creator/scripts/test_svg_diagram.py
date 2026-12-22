#!/usr/bin/env python3
"""Unit and contract tests for the svg-diagram-creator skill."""

from __future__ import annotations

import sys
import tempfile
from unittest.mock import patch
import unittest
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS_DIR))

import render_svg_png
import verify_svg

TEMPLATE_PATH = SKILL_ROOT / "assets" / "templates" / "system-architecture.svg"


class SvgDiagramSkillContractTest(unittest.TestCase):
    def setUp(self) -> None:
        self.template_svg = TEMPLATE_PATH.read_text(encoding="utf-8")

    def test_skill_files_and_line_budget(self) -> None:
        for p in (
            SKILL_ROOT / "SKILL.md",
            SKILL_ROOT / "references" / "design-spec.md",
            SKILL_ROOT / "references" / "layout-patterns.md",
            TEMPLATE_PATH,
        ):
            self.assertTrue(p.is_file(), f"missing expected file: {p}")
        self.assertLessEqual(len((SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8").splitlines()), 220)

    def test_template_passes_verifier_cleanly(self) -> None:
        report = verify_svg.validate_svg_text(self.template_svg, whiteboard_compat=True)
        self.assertTrue(report["passed"], f"unexpected errors: {report['errors']}")
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["warnings"], [])
        self.assertEqual(report["stats"]["cards"], 8)
        self.assertEqual(report["stats"]["groups"], 1)
        self.assertGreaterEqual(report["stats"]["aspect_ratio"], 1.65)
        self.assertLessEqual(report["stats"]["aspect_ratio"], 1.90)

    def test_extracts_template_dimensions(self) -> None:
        w, h = render_svg_png.extract_dimensions(self.template_svg)
        self.assertEqual((w, h), (960, 540))

    def test_warns_on_extreme_aspect_ratio_and_whiteboard_compat(self) -> None:
        tall_bad = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 600" font-family="\'Inter\', sans-serif">'
            '<defs><pattern id="p" width="10" height="10" patternUnits="userSpaceOnUse"><circle cx="2" cy="2" r="1"/></pattern></defs>'
            '<rect x="0" y="0" width="600" height="600" fill="#F8FAFC" />'
            '<rect data-role="card" id="c1" x="40" y="40" width="140" height="60" />'
            '</svg>'
        )
        report = verify_svg.validate_svg_text(tall_bad, whiteboard_compat=True)
        self.assertTrue(report["passed"])
        self.assertTrue(any("aspect ratio imbalance" in w for w in report["warnings"]))
        self.assertTrue(any("<pattern>" in w for w in report["warnings"]))
        self.assertTrue(any("backdrop rect" in w for w in report["warnings"]))
        self.assertTrue(any("font-family" in w for w in report["warnings"]))

    def test_rejects_malformed_xml(self) -> None:
        bad = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100"><text x="10" y="20">A & B</text></svg>'
        report = verify_svg.validate_svg_text(bad)
        self.assertFalse(report["passed"])
        self.assertTrue(any("invalid XML" in e for e in report["errors"]))

    def test_rejects_external_url_and_script(self) -> None:
        bad = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 200">'
            '<style>@import url("https://fonts.example.com/inter.css");</style>'
            '<script>alert(1)</script>'
            '<image href="https://cdn.example.com/logo.png" x="10" y="10" width="20" height="20"/>'
            '</svg>'
        )
        report = verify_svg.validate_svg_text(bad)
        self.assertFalse(report["passed"])
        self.assertTrue(any("<script>" in e for e in report["errors"]))
        self.assertTrue(any("external URL" in e for e in report["errors"]))

    def test_external_resources_fail_before_rendering(self) -> None:
        for resource in ('<image href="other.svg"/>', '<path fill="url(other.svg#paint)"/>',
                         '<style>@import "other.css"</style>', '<g onclick="run()"/>'):
            svg = f'<svg viewBox="0 0 320 180">{resource}</svg>'
            self.assertFalse(verify_svg.validate_svg_text(svg)["passed"], resource)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "external.svg"
            path.write_text('<svg viewBox="0 0 320 180"><image href="other.svg"/></svg>', encoding="utf-8")
            with patch.object(sys, "argv", ["render_svg_png.py", str(path)]), patch.object(
                render_svg_png, "rasterize_svg_to_png"
            ) as render:
                self.assertEqual(render_svg_png.main(), 1)
                render.assert_not_called()
            self.assertFalse(path.with_suffix(".png").exists())

    def test_rejects_tiny_font_size(self) -> None:
        bad = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 120">'
            '<text x="20" y="40" font-size="9">过小标签</text>'
            '</svg>'
        )
        report = verify_svg.validate_svg_text(bad)
        self.assertFalse(report["passed"])
        self.assertTrue(any("below hard minimum 11px" in e for e in report["errors"]))

    def test_detects_cjk_text_overflow_in_card(self) -> None:
        bad = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 200">'
            '<rect data-role="card" id="c1" x="40" y="40" width="110" height="60" />'
            '<text x="50" y="74" font-size="14">远远超出卡片宽度的超长中文服务名</text>'
            '</svg>'
        )
        report = verify_svg.validate_svg_text(bad)
        self.assertFalse(report["passed"])
        self.assertTrue(any("overflows card 'c1' horizontally" in e for e in report["errors"]))

    def test_detects_overlapping_cards_and_text_collision(self) -> None:
        bad = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 200">'
            '<rect data-role="card" id="c1" x="20" y="40" width="140" height="60" />'
            '<rect data-role="card" id="c2" x="100" y="50" width="140" height="60" />'
            '<text x="40" y="150" font-size="14">标签甲</text>'
            '<text x="50" y="150" font-size="14">标签乙</text>'
            '</svg>'
        )
        report = verify_svg.validate_svg_text(bad)
        self.assertFalse(report["passed"])
        self.assertTrue(any("overlapping cards" in e for e in report["errors"]))
        self.assertTrue(any("overlapping text labels" in e for e in report["errors"]))

    def test_detects_group_z_order_violation(self) -> None:
        bad = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 260">'
            '<rect data-role="card" id="c1" x="60" y="60" width="140" height="60" />'
            '<rect data-role="group" id="g1" x="20" y="20" width="260" height="180" />'
            '</svg>'
        )
        report = verify_svg.validate_svg_text(bad)
        self.assertFalse(report["passed"])
        self.assertTrue(any("z-order error" in e for e in report["errors"]))

    def test_detects_viewbox_clipping(self) -> None:
        bad = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 120">'
            '<rect data-role="card" id="c1" x="140" y="20" width="120" height="60" />'
            '</svg>'
        )
        report = verify_svg.validate_svg_text(bad)
        self.assertFalse(report["passed"])
        self.assertTrue(any("extends outside viewBox" in e for e in report["errors"]))


if __name__ == "__main__":
    unittest.main()
