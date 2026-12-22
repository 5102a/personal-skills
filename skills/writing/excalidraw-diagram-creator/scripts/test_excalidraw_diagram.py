#!/usr/bin/env python3
"""Unit and contract tests for the excalidraw-diagram-creator skill."""

from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

SKILL_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS_DIR))

import render_excalidraw
import verify_excalidraw

TEMPLATE_PATH = SKILL_ROOT / "assets" / "templates" / "minimal-architecture.excalidraw"


class ExcalidrawSkillContractTest(unittest.TestCase):
    def setUp(self) -> None:
        self.template = json.loads(TEMPLATE_PATH.read_text(encoding="utf-8"))

    def test_skill_files_and_line_budget(self) -> None:
        skill_md = SKILL_ROOT / "SKILL.md"
        design_spec = SKILL_ROOT / "references" / "design-spec.md"
        scene_schema = SKILL_ROOT / "references" / "scene-schema.md"
        for p in (skill_md, design_spec, scene_schema, TEMPLATE_PATH):
            self.assertTrue(p.is_file(), f"missing expected file: {p}")
        self.assertLessEqual(len(skill_md.read_text(encoding="utf-8").splitlines()), 220)

    def test_template_passes_verifier_cleanly(self) -> None:
        report = verify_excalidraw.validate_scene(self.template)
        self.assertTrue(report["passed"], f"unexpected errors: {report['errors']}")
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["warnings"], [])
        self.assertEqual(report["stats"]["primary_nodes"], 5)
        self.assertEqual(report["stats"]["containers"], 1)

    def test_detects_asymmetric_text_binding(self) -> None:
        bad = copy.deepcopy(self.template)
        for el in bad["elements"]:
            if el["id"] == "node-client":
                el["boundElements"] = [b for b in el["boundElements"] if b["id"] != "text-client"]
        report = verify_excalidraw.validate_scene(bad)
        self.assertFalse(report["passed"])
        self.assertTrue(any("asymmetric binding" in e for e in report["errors"]))

    def test_detects_asymmetric_arrow_binding(self) -> None:
        bad = copy.deepcopy(self.template)
        for el in bad["elements"]:
            if el["id"] == "node-gateway":
                el["boundElements"] = [b for b in el["boundElements"] if b["id"] != "arrow-client-gateway"]
        report = verify_excalidraw.validate_scene(bad)
        self.assertFalse(report["passed"])
        self.assertTrue(any("asymmetric endBinding" in e for e in report["errors"]))

    def test_bad_binding_does_not_write_preview(self) -> None:
        arrow = next(el for el in self.template["elements"] if el["type"] == "arrow")
        arrow["endBinding"] = "broken"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "invalid.excalidraw"
            path.write_text(json.dumps(self.template), encoding="utf-8")
            with patch.object(sys, "argv", ["render_excalidraw.py", str(path)]):
                self.assertEqual(render_excalidraw.main(), 1)
            self.assertFalse(path.with_suffix(".svg").exists())

    def test_detects_cjk_text_overflow(self) -> None:
        bad = copy.deepcopy(self.template)
        for el in bad["elements"]:
            if el["id"] == "text-client":
                el["text"] = "这是一个远远超出容器宽度的超长中文节点标题文本"
                el["originalText"] = el["text"]
        report = verify_excalidraw.validate_scene(bad)
        self.assertFalse(report["passed"])
        self.assertTrue(any("overflows container" in e for e in report["errors"]))

    def test_detects_overlapping_sibling_shapes(self) -> None:
        bad = copy.deepcopy(self.template)
        for el in bad["elements"]:
            if el["id"] == "node-gateway":
                el["x"] = 120  # overlaps node-client (40..184)
        report = verify_excalidraw.validate_scene(bad)
        self.assertFalse(report["passed"])
        self.assertTrue(any("overlapping shapes" in e for e in report["errors"]))

    def test_detects_container_z_order_violation(self) -> None:
        bad = copy.deepcopy(self.template)
        group_el = next(el for el in bad["elements"] if el["id"] == "group-core")
        bad["elements"] = [el for el in bad["elements"] if el["id"] != "group-core"] + [group_el]
        report = verify_excalidraw.validate_scene(bad)
        self.assertFalse(report["passed"])
        self.assertTrue(any("z-order error" in e for e in report["errors"]))

    def test_detects_bad_arrow_origin_point(self) -> None:
        bad = copy.deepcopy(self.template)
        for el in bad["elements"]:
            if el["id"] == "arrow-client-gateway":
                el["points"] = [[10, 0], [76, 0]]
        report = verify_excalidraw.validate_scene(bad)
        self.assertFalse(report["passed"])
        self.assertTrue(any("first point must be [0, 0]" in e for e in report["errors"]))

    def test_offline_svg_renderer_produces_valid_xml(self) -> None:
        svg, w, h = render_excalidraw.render_svg(self.template, show_grid=True)
        self.assertGreater(w, 600)
        self.assertGreater(h, 250)
        root = ET.fromstring(svg)
        self.assertTrue(root.tag.endswith("svg"))
        # Verify core labels rendered into SVG
        for expected in ("最小服务架构示例", "核心业务域", "客户端", "API 网关", "领域服务", "主存储", "HTTPS"):
            self.assertIn(expected, svg)

    def test_cli_svg_output_writes_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_svg = Path(tmpdir) / "out.svg"
            orig_argv = sys.argv
            try:
                sys.argv = ["render_excalidraw.py", str(TEMPLATE_PATH), "--svg", str(out_svg)]
                rc = render_excalidraw.main()
            finally:
                sys.argv = orig_argv
            self.assertEqual(rc, 0)
            self.assertTrue(out_svg.is_file())
            ET.fromstring(out_svg.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
