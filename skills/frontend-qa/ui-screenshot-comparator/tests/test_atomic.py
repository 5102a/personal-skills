from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np
from PIL import Image, ImageCms


SKILL_DIR = Path(__file__).resolve().parents[1]
SCRIPTS = SKILL_DIR / "scripts"
sys.path.insert(0, str(SCRIPTS))

from atomic_acceptance import aggregate_verdict, evaluate_atomic  # noqa: E402
from atomic_scale import scale_consistency_gate  # noqa: E402
from atomic_profile import ProfileError, apply_legacy_calibration, load_atomic_profile  # noqa: E402
from metadata_loader import load_optional_metadata  # noqa: E402
from atomic_color import inspect_color_context  # noqa: E402
from atomic_local_alignment import align_local_pair  # noqa: E402
from atomic_style_metrics import analyze_styles  # noqa: E402
import atomic_reporting  # noqa: E402
from atomic_reporting import CATEGORY_COLORS, _component_panels, _draw_overview, _fit, fidelity_capture_status  # noqa: E402
import comparison_core  # noqa: E402


PROFILE = SKILL_DIR / "assets/templates/profiles/web-web-strict.json"


def metadata_payload(side: str, renderer: str, *, mismatch: str | None = None) -> dict:
    capture = {"viewport": None, "dpr": None, "fonts": "unknown", "locale": "unknown", "theme": "unknown", "color_profile": "unknown", "data_animation_state": "unknown"}
    if mismatch:
        capture[mismatch] = "mismatch"
    namespace = f"test:{side}"
    return {
        "schema_version": "1.0", "extensions": {},
        "sources": [{
            "source_namespace": namespace, "side": side, "status": "valid", "errors": [],
            "renderer": {"kind": renderer, "name": renderer, "version": None},
            "capture": capture, "coordinate_system": None, "regions": [],
            "provenance": {"source_type": "test", "source_uri": None, "captured_at": None, "tool": None},
            "source_confidence": {"score": .95, "level": "high", "basis": ["fixture"]}, "extensions": {},
        }],
    }


def canvas() -> np.ndarray:
    return np.full((128, 192, 3), 245, np.uint8)


def draw_fixture(
    *,
    box=(24, 24, 120, 72),
    surface=(230, 230, 230),
    border=(50, 50, 50),
    border_thickness=2,
    text=(20, 20, 20),
    icon=(30, 80, 180),
    shadow=30,
) -> np.ndarray:
    image = canvas()
    x, y, w, h = box
    if shadow:
        # Keep the effect boundary outside the fixed 8 px shadow sampling band,
        # so it remains independent from the subject's region component.
        shade = int(round(245 * (1 - shadow / 250)))
        cv2.rectangle(image, (x - 12, y - 12), (x + w + 12, y + h + 12), (shade, shade, shade), -1)
    cv2.rectangle(image, (x, y), (x + w, y + h), surface, -1)
    cv2.rectangle(image, (x, y), (x + w, y + h), border, border_thickness, cv2.LINE_AA)
    # Four separated glyph-like fills with a 3 px gap exercise the registry's
    # raw-glyph-components -> morphed-text-region contract deterministically.
    glyph_x = x + 12
    for index in range(4):
        left = glyph_x + index * 13
        cv2.rectangle(image, (left, y + 16), (left + 9, y + 35), text, -1)
    cv2.circle(image, (x + w - 18, y + 35), 8, icon, -1)
    return image


def draw_entity_fixture(shadow_opacity: float) -> np.ndarray:
    image = np.full((160, 240, 3), 252, np.uint8)
    x, y, width, height = 20, 20, 200, 120
    alpha = np.zeros(image.shape[:2], np.float32)
    cv2.rectangle(alpha, (x + 2, y + 3), (x + width + 2, y + height + 3), shadow_opacity, -1)
    alpha = cv2.GaussianBlur(alpha, (0, 0), 3, borderType=cv2.BORDER_REFLECT_101)
    image = np.uint8(np.rint(image.astype(np.float32) * (1 - alpha[..., None])))
    cv2.rectangle(image, (x, y), (x + width, y + height), (90, 90, 90), -1)
    cv2.rectangle(image, (x + 2, y + 2), (x + width - 2, y + height - 2), (242, 242, 242), -1)
    cv2.putText(image, "UI TEST", (38, 70), cv2.FONT_HERSHEY_SIMPLEX, .72, (25, 25, 25), 1, cv2.LINE_AA)
    return image


class ProfileTests(unittest.TestCase):
    def test_profile_rejects_unknown_field_and_renderer_mismatch(self) -> None:
        payload = json.loads(PROFILE.read_text())
        payload["unknown"] = True
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad.json"
            path.write_text(json.dumps(payload))
            with self.assertRaises(ProfileError):
                load_atomic_profile(path, "web", "web", SKILL_DIR)
        with self.assertRaises(ProfileError):
            load_atomic_profile(PROFILE, "figma", "web", SKILL_DIR)

    def test_profile_maps_legacy_parameters_and_hashes(self) -> None:
        loaded = load_atomic_profile(PROFILE, "web", "web", SKILL_DIR)
        self.assertEqual(loaded.legacy_parameters["normalization"]["delta_e"], 15.0)
        self.assertEqual(len(loaded.sha256), 64)
        self.assertEqual(len(loaded.registry_sha256), 64)

    def test_profile_numeric_contract_rejects_float_shift_bool_and_domain_overflow(self) -> None:
        base = json.loads(PROFILE.read_text())
        variants = []
        floated = copy.deepcopy(base); floated["alignment"]["max_shift"]["value"] = 1.5; variants.append(floated)
        boolean = copy.deepcopy(base); boolean["atomic_acceptance"]["category_thresholds"]["geometry"]["entity_size_delta_aligned_px"]["pass_max"] = True; variants.append(boolean)
        overflow = copy.deepcopy(base); overflow["atomic_acceptance"]["category_thresholds"]["surface/background"]["surface_coverage_ratio_delta"]["warn_max"] = 1.5; variants.append(overflow)
        with tempfile.TemporaryDirectory() as directory:
            for index, payload in enumerate(variants):
                path = Path(directory) / f"bad-{index}.json"; path.write_text(json.dumps(payload))
                with self.assertRaises(ProfileError):
                    load_atomic_profile(path, "web", "web", SKILL_DIR)

    def test_legacy_calibration_inherits_only_legacy_parameters_with_proof(self) -> None:
        base = load_atomic_profile(PROFILE, "web", "web", SKILL_DIR)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); child = root / "child.json"; report = root / "report.json"
            parameters = copy.deepcopy(base.legacy_parameters); parameters["combined_error_threshold"] = .12
            child.write_text(json.dumps({"schema_version": 1, "parameters": parameters}))
            report_payload = {
                "status": "complete", "accepted": True, "profile_path": str(child.resolve()),
                "selected": {"parameters": parameters},
                "base_profile_identity": {"profile_name": base.payload["profile_name"], "schema_version": "1.1", "path": str(base.path), "sha256": base.sha256},
            }
            report.write_text(json.dumps(report_payload))
            inherited = apply_legacy_calibration(base, child, report)
            self.assertEqual(inherited.legacy_parameters["combined_error_threshold"], .12)
            self.assertEqual(inherited.atomic_acceptance, base.atomic_acceptance)
            self.assertEqual(inherited.identity()["legacy_calibration_parent"]["inheritance_scope"], ["legacy_pixel_parameters"])
            report_payload["accepted"] = False; report.write_text(json.dumps(report_payload))
            with self.assertRaises(ProfileError):
                apply_legacy_calibration(base, child, report)


class MetadataTests(unittest.TestCase):
    def test_missing_metadata_is_nonblocking(self) -> None:
        result = load_optional_metadata(None, None)
        self.assertEqual(result["status"], "not_provided")
        self.assertEqual(result["sources"], [])

    def test_invalid_metadata_is_recorded_not_raised(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "metadata.json"
            path.write_text('{"schema_version":"9","sources":[],"extensions":{}}')
            result = load_optional_metadata(path, None)
        self.assertEqual(result["status"], "invalid")
        self.assertTrue(result["sources"][0]["errors"])

    def test_verified_capture_facts_are_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "meta.json"; path.write_text(json.dumps(metadata_payload("actual", "web", mismatch="theme")))
            result = load_optional_metadata(None, path)
        self.assertEqual(result["capture_facts"][0]["capture"]["theme"], "mismatch")


class ColorProfileTests(unittest.TestCase):
    def test_embedded_icc_profiles_are_verified_and_normalized(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
            for name, color in (("ref.png", (100, 120, 140)), ("act.png", (110, 120, 140))):
                Image.new("RGB", (16, 16), color).save(root / name, icc_profile=profile)
            context = inspect_color_context(root / "ref.png", root / "act.png")
        self.assertEqual(context.status, "normalized")
        self.assertEqual(context.normalization_id, "icc_to_srgb_v1")
        self.assertEqual(len(context.reference_icc_sha256 or ""), 64)

    def test_figma_shadow_diagnostic_reassigns_adjacent_bins_without_affecting_verdict(self) -> None:
        profile = load_atomic_profile(SKILL_DIR / "assets/templates/profiles/figma-web-balanced.json", "figma", "web", SKILL_DIR)
        reference, actual = draw_entity_fixture(.16), draw_entity_fixture(.42)
        result = evaluate_atomic(reference, actual, np.ones(reference.shape[:2], bool), profile, alignment_score=1)
        shadow_metrics = [metric for atom in result["atoms"] if atom["subtype"] == "shadow.outer" for metric in atom["metrics"] if metric["status"] == "evaluated"]
        diagnostics = [item for metric in shadow_metrics for item in metric["normalized"]["diagnostics"] if item["normalization_id"] == "figma_shadow_sampling_diagnostic_v1"]
        self.assertTrue(diagnostics)
        self.assertTrue(all(item["affects_atomic_verdict"] is False for item in diagnostics))


class AtomicMetricTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.profile = load_atomic_profile(PROFILE, "web", "web", SKILL_DIR)

    def evaluate(self, reference: np.ndarray, actual: np.ndarray) -> dict:
        valid = np.ones(reference.shape[:2], bool)
        return evaluate_atomic(reference, actual, valid, self.profile, alignment_score=1.0)

    def assert_metric_changed(self, result: dict, metric_name: str) -> None:
        values = [
            metric.get("raw", {}).get("value", 0)
            for atom in result["atoms"]
            for metric in atom["metrics"]
            if metric["name"] == metric_name and metric["status"] == "evaluated"
        ]
        self.assertTrue(values, f"metric {metric_name} was not evaluated")
        self.assertGreater(max(values), 0, f"metric {metric_name} did not detect change")

    def test_identical_screenshot_only_path(self) -> None:
        image = draw_fixture()
        result = self.evaluate(image, image.copy())
        self.assertTrue(result["atoms"])
        self.assertEqual(result["overall_verdict"], "pass")
        for atom in result["atoms"]:
            self.assertEqual(set(atom["required_metric_names"]), {metric["name"] for metric in atom["metrics"]})
            for metric in atom["metrics"]:
                expected = {"name", "status", "value_domain", "scope", "thresholds", "verdict"}
                expected |= {"raw", "normalized"} if metric["status"] == "evaluated" else {"not_evaluated_reason"}
                self.assertEqual(set(metric), expected)

    def test_fidelity_capture_requires_matching_raw_dimensions_before_alignment(self) -> None:
        matched = fidelity_capture_status((800, 1200, 3), (800, 1200, 3))
        self.assertEqual(matched["status"], "pass")
        self.assertFalse(matched["browser_recapture_recommended"])
        mismatched = fidelity_capture_status((800, 1200, 3), (760, 1000, 3))
        self.assertEqual(mismatched["status"], "warn")
        self.assertTrue(mismatched["browser_recapture_recommended"])
        self.assertEqual(mismatched["policy"], "same_raw_pixel_dimensions_before_alignment")

    def test_component_details_keep_three_representatives_per_non_pass_category(self) -> None:
        atoms = []
        for index in range(4):
            atoms.append({
                "entity_id": f"entity:m{index:06d}", "category": "surface/background",
                "subtype": "surface.solid", "bbox": {"space_id": "aligned_px", "x": index * 20, "y": 0, "width": 16, "height": 12},
                "verdict": "fail", "confidence": {"score": .9 - index * .01},
                "metrics": [{
                    "name": "surface_core_color_delta_e00", "status": "evaluated",
                    "raw": {"value": 10 - index}, "normalized": {"value": 10 - index},
                    "thresholds": {"pass_max": 1.5, "warn_max": 3}, "verdict": "fail",
                }],
            })
        panels = _component_panels({"top_issues": [], "atoms": atoms})
        surfaces = [panel for panel in panels if panel["category"] == "surface/background"]
        self.assertEqual(len(surfaces), 3)

    def test_component_details_preserve_a_control_representative(self) -> None:
        atoms = []
        entities = []
        for index in range(4):
            entity_id = f"entity:m{index:06d}"
            atoms.append({
                "entity_id": entity_id, "category": "surface/background",
                "subtype": "surface.solid", "bbox": {"space_id": "aligned_px", "x": index * 20, "y": 0, "width": 16, "height": 12},
                "verdict": "fail", "confidence": {"score": .9},
                "metrics": [{
                    "name": "surface_core_color_delta_e00", "status": "evaluated",
                    "raw": {"value": 10 - index}, "normalized": {"value": 10 - index},
                    "thresholds": {"pass_max": 1.5, "warn_max": 3}, "verdict": "fail",
                }],
            })
            entities.append({"entity_id": entity_id, "role": "control" if index == 3 else "container"})
        panels = _component_panels({"top_issues": [], "atoms": atoms, "entities": entities})
        surfaces = [panel for panel in panels if panel["category"] == "surface/background"]
        self.assertEqual(len(surfaces), 3)
        self.assertIn("control", {panel["role"] for panel in surfaces})

    def test_component_preview_is_one_to_one_crop_or_padding_without_resize(self) -> None:
        large = np.zeros((160, 220, 3), np.uint8)
        yy, xx = np.indices(large.shape[:2])
        large[..., 0] = xx
        large[..., 1] = yy
        with mock.patch.object(atomic_reporting.cv2, "resize", side_effect=AssertionError("resize forbidden")):
            cropped = _fit(large, 156, 112)
        np.testing.assert_array_equal(cropped, large[24:136, 32:188])

        small = large[:40, :60]
        with mock.patch.object(atomic_reporting.cv2, "resize", side_effect=AssertionError("resize forbidden")):
            padded = _fit(small, 156, 112)
        np.testing.assert_array_equal(padded[36:76, 48:108], small)
        self.assertTrue(np.all(padded[:36] == 246))

    def test_translation_estimation_never_resamples_source_pixels(self) -> None:
        reference = np.tile(draw_fixture(), (4, 4, 1))
        actual = np.full_like(reference, 245)
        actual[3:, 5:] = reference[:-3, :-5]
        with mock.patch.object(comparison_core.cv2, "resize", side_effect=AssertionError("resize forbidden")):
            shift_x, shift_y, *_ = comparison_core.estimate_translation(reference, actual, 8)
        self.assertEqual((shift_x, shift_y), (5, 3))

    def test_runtime_scripts_contain_no_image_resampling_calls(self) -> None:
        forbidden = ("cv2.resize", "cv2.warpAffine", "cv2.remap", "skimage.transform.resize")
        for path in sorted(SCRIPTS.glob("*.py")):
            source = path.read_text(encoding="utf-8")
            for token in forbidden:
                self.assertNotIn(token, source, f"{token} is forbidden in {path.name}")

    def test_component_local_alignment_uses_integer_translation_and_intersection(self) -> None:
        reference = np.full((72, 120, 3), 245, np.uint8)
        cv2.rectangle(reference, (24, 18), (82, 52), (30, 80, 180), 2)
        cv2.line(reference, (31, 35), (72, 35), (25, 25, 25), 2)
        actual = np.full_like(reference, 245)
        actual[4:, 7:] = reference[:-4, :-7]
        aligned_reference, aligned_actual, metadata = align_local_pair(
            reference, actual, max_shift=10,
        )
        self.assertEqual(metadata["shift"], {"x": 7, "y": 4, "unit": "aligned_px"})
        self.assertEqual(aligned_reference.shape, aligned_actual.shape)
        np.testing.assert_array_equal(aligned_reference, aligned_actual)

    def test_local_alignment_at_search_boundary_is_not_applied(self) -> None:
        reference = np.full((48, 64, 3), 245, np.uint8)
        cv2.rectangle(reference, (12, 12), (42, 34), (20, 60, 180), 2)
        actual = np.full_like(reference, 245)
        actual[:, 5:] = reference[:, :-5]
        aligned_reference, aligned_actual, metadata = align_local_pair(
            reference, actual, max_shift=4,
        )
        self.assertEqual(metadata["status"], "not_evaluated")
        self.assertEqual(metadata["reason"], "alignment_hit_search_boundary")
        self.assertEqual(metadata["shift"], {"x": 0, "y": 0, "unit": "aligned_px"})
        self.assertEqual(aligned_reference.shape, aligned_actual.shape)

    def test_style_edge_metric_uses_and_records_local_alignment(self) -> None:
        reference = np.full((32, 32, 3), 245, np.uint8)
        actual = reference.copy()
        ref_mask_u8 = np.zeros((32, 32), np.uint8)
        act_mask_u8 = np.zeros((32, 32), np.uint8)
        cv2.circle(reference, (12, 16), 6, (30, 80, 180), -1)
        cv2.circle(actual, (14, 16), 6, (30, 80, 180), -1)
        cv2.circle(ref_mask_u8, (12, 16), 6, 1, -1)
        cv2.circle(act_mask_u8, (14, 16), 6, 1, -1)
        ref_mask, act_mask = ref_mask_u8 > 0, act_mask_u8 > 0

        def node(side: str, mask: np.ndarray) -> dict:
            return {
                "geometry_id": f"{side}:g000001", "role": "icon",
                "bbox": (0, 0, 32, 32), "mask": mask,
                "anchor": (16.0, 16.0), "evidence": {},
            }

        ref_node, act_node = node("reference", ref_mask), node("actual", act_mask)
        result = analyze_styles(
            reference, actual, np.ones((32, 32), bool),
            {"nodes": [ref_node]}, {"nodes": [act_node]},
            {"matches": [(ref_node, act_node, "entity:m000001", 0.0, 1.0)], "entity_count_e": 1, "candidate_pairs_k": 1},
            self.profile.atomic_acceptance["algorithm_parameters"],
        )
        icon = next(item for item in result["atom_candidates"] if item["subtype"] == "icon.vector_like")
        edge = icon["metric_values"]["icon_edge_distance_aligned_px"]
        self.assertEqual(icon["style_alignment"]["status"], "pass")
        self.assertEqual(icon["style_alignment"]["shift"], {"x": 2, "y": 0, "unit": "aligned_px"})
        self.assertLessEqual(edge["value"], .01)
        self.assertEqual(edge["parameters"]["local_alignment"]["shift"], icon["style_alignment"]["shift"])
        geometry = next(item for item in result["atom_candidates"] if item["subtype"] == "geometry.box")
        self.assertNotIn("style_alignment", geometry)

    def test_component_panel_reuses_atom_local_alignment(self) -> None:
        alignment = {
            "status": "pass", "reason": "maximum_original_pixel_overlap",
            "shift": {"x": 2, "y": 0, "unit": "aligned_px"}, "score": .9,
            "reference_bounds": [0, 0, 18, 20], "actual_bounds": [2, 0, 20, 20],
            "overlap_ratio": .9, "resampling": False,
        }
        report = {
            "top_issues": [{
                "issue_id": "UI-001", "entity_id": "entity:m000001", "category": "icon",
                "role": "icon", "bbox": {"space_id": "aligned_px", "x": 10, "y": 10, "width": 22, "height": 20},
                "metric_name": "icon_edge_distance_aligned_px", "raw_value": 2.0, "normalized_value": 2.0,
                "thresholds": {"pass_max": 1.0, "warn_max": 1.5}, "verdict": "fail",
                "exceedance_ratio": 1.33, "confidence": {"score": .9},
            }],
            "atoms": [{
                "entity_id": "entity:m000001", "category": "icon", "verdict": "fail",
                "evidence": {"local_alignment": alignment}, "metrics": [],
            }],
            "entities": [{
                "entity_id": "entity:m000001", "role": "icon",
                "reference": {"bbox": {"space_id": "aligned_px", "x": 10, "y": 10, "width": 20, "height": 20}},
                "actual": {"bbox": {"space_id": "aligned_px", "x": 12, "y": 10, "width": 20, "height": 20}},
            }],
        }
        panel = _component_panels(report)[0]
        self.assertEqual(panel["local_alignment"], alignment)
        self.assertEqual(panel["reference_bbox"], report["entities"][0]["reference"]["bbox"])
        self.assertEqual(panel["actual_bbox"], report["entities"][0]["actual"]["bbox"])

    def test_fifty_percent_overlay_is_exact_original_pixel_average(self) -> None:
        self.assertTrue(hasattr(atomic_reporting, "_draw_alignment_overlay"))
        reference = np.full((20, 30, 3), (20, 40, 60), np.uint8)
        actual = np.full((20, 30, 3), (100, 120, 140), np.uint8)
        overlay = atomic_reporting._draw_alignment_overlay(reference, actual)
        self.assertEqual(overlay.shape, reference.shape)
        np.testing.assert_array_equal(overlay, np.full_like(reference, (60, 80, 100)))

    def test_difference_only_is_transparent_for_equal_pixels_and_visible_for_changes(self) -> None:
        self.assertTrue(hasattr(atomic_reporting, "_draw_difference_only"))
        reference = np.full((12, 18, 3), 80, np.uint8)
        actual = reference.copy()
        actual[5, 7] = (110, 60, 90)
        difference = atomic_reporting._draw_difference_only(reference, actual)
        self.assertEqual(difference.shape, (12, 18, 4))
        unchanged_alpha = difference[..., 3].copy()
        unchanged_alpha[5, 7] = 0
        self.assertTrue(np.all(unchanged_alpha == 0))
        self.assertGreater(int(difference[5, 7, 3]), 0)
        self.assertGreater(int(difference[5, 7, :3].max()), 0)

    def test_overview_uses_actual_entity_bbox_instead_of_cross_side_union(self) -> None:
        report = {
            "top_issues": [{
                "issue_id": "UI-001", "entity_id": "entity:m000001",
                "category": "geometry", "verdict": "fail",
                "bbox": {"space_id": "aligned_px", "x": 10, "y": 20, "width": 100, "height": 20},
            }],
            "entities": [{
                "entity_id": "entity:m000001",
                "actual": {"bbox": {"space_id": "aligned_px", "x": 80, "y": 20, "width": 20, "height": 20}},
                "reference": {"bbox": {"space_id": "aligned_px", "x": 10, "y": 20, "width": 20, "height": 20}},
            }],
        }
        rendered = _draw_overview(report, np.full((80, 140, 3), 245, np.uint8))
        color = np.asarray(CATEGORY_COLORS["geometry"], np.uint8)
        self.assertTrue(np.array_equal(rendered[72 + 30, 80], color))
        self.assertFalse(np.array_equal(rendered[72 + 30, 10], color))

    def test_overview_groups_leaf_issue_to_nearest_component_ancestor(self) -> None:
        report = {
            "top_issues": [{
                "issue_id": "UI-001", "entity_id": "entity:m000002",
                "category": "geometry", "verdict": "fail",
                "bbox": {"space_id": "aligned_px", "x": 80, "y": 20, "width": 20, "height": 20},
            }],
            "entities": [
                {"entity_id": "entity:m000000", "role": "canvas", "parent_entity_id": None, "actual": {"bbox": {"space_id": "aligned_px", "x": 0, "y": 0, "width": 140, "height": 80}}},
                {"entity_id": "entity:m000001", "role": "container", "parent_entity_id": "entity:m000000", "actual": {"bbox": {"space_id": "aligned_px", "x": 20, "y": 10, "width": 100, "height": 50}}},
                {"entity_id": "entity:m000002", "role": "icon", "parent_entity_id": "entity:m000001", "actual": {"bbox": {"space_id": "aligned_px", "x": 80, "y": 20, "width": 20, "height": 20}}},
            ],
        }
        regions = getattr(atomic_reporting, "_overview_regions", lambda _: [])(report)
        self.assertEqual(len(regions), 1)
        self.assertEqual(regions[0]["display_entity_id"], "entity:m000001")
        self.assertEqual(regions[0]["bbox"], report["entities"][1]["actual"]["bbox"])

    def test_overview_groups_nested_glyphs_to_text_line_without_component(self) -> None:
        report = {
            "top_issues": [{
                "issue_id": "UI-001", "entity_id": "entity:m000002",
                "category": "typography", "verdict": "fail",
                "bbox": {"space_id": "aligned_px", "x": 80, "y": 20, "width": 8, "height": 12},
            }],
            "entities": [
                {"entity_id": "entity:m000000", "role": "canvas", "parent_entity_id": None, "actual": {"bbox": {"space_id": "aligned_px", "x": 0, "y": 0, "width": 140, "height": 80}}},
                {"entity_id": "entity:m000001", "role": "text_line", "parent_entity_id": "entity:m000000", "actual": {"bbox": {"space_id": "aligned_px", "x": 40, "y": 18, "width": 70, "height": 20}}},
                {"entity_id": "entity:m000002", "role": "icon", "parent_entity_id": "entity:m000001", "actual": {"bbox": {"space_id": "aligned_px", "x": 80, "y": 20, "width": 8, "height": 12}}},
            ],
        }
        regions = atomic_reporting._overview_regions(report)
        self.assertEqual(regions[0]["display_entity_id"], "entity:m000001")

    def test_geometry_and_colors(self) -> None:
        reference = draw_fixture()
        shifted = draw_fixture(box=(28, 24, 120, 72))
        self.assert_metric_changed(self.evaluate(reference, shifted), "entity_position_delta_aligned_px")
        surface = draw_fixture(surface=(180, 220, 230))
        self.assert_metric_changed(self.evaluate(reference, surface), "surface_core_color_delta_e00")
        # Real LINE_AA glyph foreground precision is asserted by the v1.1
        # entity golden; these rectangles are not annotated text glyphs.

    def test_border_shadow_and_icon(self) -> None:
        reference = draw_fixture()
        border = draw_fixture(border_thickness=6)
        self.assert_metric_changed(self.evaluate(reference, border), "border_edge_distance_aligned_px")
        # Shadow isolation and verdict precision are covered by the v1.1
        # entity golden; this legacy fixture draws an unrelated flat slab.
        icon = draw_fixture(icon=(180, 20, 20))
        self.assert_metric_changed(self.evaluate(reference, icon), "icon_core_color_delta_e00")

    def test_scale_mismatch_blocks_without_metric_resample(self) -> None:
        reference = draw_fixture()
        actual = cv2.resize(reference, None, fx=1.04, fy=1.04, interpolation=cv2.INTER_LINEAR)
        gate = scale_consistency_gate(reference, actual, max_shift=4)
        self.assertFalse(gate["diagnostic_resample_used_for_metrics"])
        self.assertEqual(gate["status"], "blocked")

    def test_required_not_evaluated_never_passes_and_low_confidence_degrades(self) -> None:
        atom = {
            "verdict": "pass",
            "confidence": {"score": .4, "level": "low"},
            "metrics": [{"status": "not_evaluated"}],
        }
        verdict, _ = aggregate_verdict("complete", [], [atom], [], self.profile.payload)
        self.assertNotEqual(verdict, "pass")

    def test_metadata_conflict_penalty_does_not_replace_pixel_metric(self) -> None:
        image = draw_fixture()
        valid = np.ones(image.shape[:2], bool)
        baseline = evaluate_atomic(image, image.copy(), valid, self.profile, alignment_score=1.0)
        target = baseline["atoms"][0]["atom_id"]
        conflicted = evaluate_atomic(
            image, image.copy(), valid, self.profile, alignment_score=1.0,
            metadata={"observations": [], "conflicts": [{"target_atom_id": target, "status": "conflict"}]},
        )
        before = baseline["atoms"][0]["metrics"][0]["raw"]["value"]
        after = conflicted["atoms"][0]["metrics"][0]["raw"]["value"]
        self.assertEqual(before, after)
        self.assertIn("metadata_pixel_conflict", [item["id"] for item in conflicted["atoms"][0]["confidence"]["applied_penalties"]])

    def test_metadata_bbox_proposal_maps_only_to_pixel_verified_atom(self) -> None:
        image = draw_fixture(); valid = np.ones(image.shape[:2], bool)
        baseline = evaluate_atomic(image, image.copy(), valid, self.profile, alignment_score=1)
        target = baseline["atoms"][0]; bbox = target["bbox"]
        observation = {
            "observation_id": "test:ref::box.x", "source_namespace": "test:ref", "source_id": None,
            "stable_key": "box.x", "side": "reference", "property": "x",
            "value": {"type": "number", "value": bbox["x"], "unit": "image_px"},
            "source_confidence": {"score": .9, "level": "high"}, "observation_confidence": {"score": .9, "level": "high"},
            "mapping_confidence": {"score": 0, "level": "low"},
            "mapping": {"identity_status": "unmapped", "identity_method": "none", "target_atom_id": None, "value_comparability": "unverified", "coordinate_transform_id": None},
            "conflict": {"status": "unverified", "with_observation_ids": [], "reason": None},
        }
        proposal = {
            "source_namespace": "test:ref", "side": "reference", "stable_key": "box",
            "bbox": dict(bbox), "aligned_bbox": dict(bbox), "mapping_status": "mapped", "coordinate_system": None,
            "atoms": [{"atom_id": "source-box", "stable_key": "box.geometry", "category": target["category"], "style_hints": [], "observations": [observation], "source_confidence": {"score": .9, "level": "high"}, "extensions": {}}],
            "source_confidence": {"score": .9, "level": "high"},
        }
        metadata = {"observations": [], "conflicts": [], "region_proposals": [proposal]}
        mapped = evaluate_atomic(image, image.copy(), valid, self.profile, alignment_score=1, metadata=metadata)
        mapped_atom = next(atom for atom in mapped["atoms"] if atom["atom_id"] == target["atom_id"])
        self.assertEqual(mapped_atom["metadata_observations"][0]["mapping"]["identity_method"], "verified_bbox_pixel_evidence")
        proposal["aligned_bbox"] = {"space_id": "aligned_px", "x": 5000, "y": 5000, "width": 10, "height": 10}
        unmapped = evaluate_atomic(image, image.copy(), valid, self.profile, alignment_score=1, metadata=metadata)
        self.assertEqual(len(unmapped["atoms"]), len(baseline["atoms"]))
        self.assertFalse(any(atom["metadata_observations"] for atom in unmapped["atoms"]))


class CliCompatibilityTests(unittest.TestCase):
    def run_cli(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(SCRIPTS / "compare_ui.py"), *arguments],
            text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
        )

    def test_atomic_complete_force_guard_and_legacy_compatibility(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            reference, actual = root / "reference.png", root / "actual.png"
            cv2.imwrite(str(reference), draw_fixture())
            cv2.imwrite(str(actual), draw_fixture())
            atomic_out = root / "atomic"
            base = (
                "--reference", str(reference), "--actual", str(actual),
                "--output", str(atomic_out), "--atomic",
                "--reference-renderer", "web", "--actual-renderer", "web",
            )
            completed = self.run_cli(*base)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            report = json.loads((atomic_out / "report.json").read_text())
            self.assertEqual(report["report_variant"], "complete")
            template = json.loads((SKILL_DIR / "assets/templates/atomic-report.json").read_text())
            self.assertEqual(set(report), set(template))
            self.assertTrue((atomic_out / "report.json").is_file())
            self.assertTrue((atomic_out / "comparison.png").is_file())
            guarded = self.run_cli(*base)
            self.assertNotEqual(guarded.returncode, 0)
            forced = self.run_cli(*base, "--force")
            self.assertEqual(forced.returncode, 0, forced.stderr)

            loaded = load_atomic_profile(PROFILE, "web", "web", SKILL_DIR)
            calibrated = root / "calibrated.json"; proof = root / "calibration-report.json"
            parameters = copy.deepcopy(loaded.legacy_parameters); parameters["combined_error_threshold"] = .12
            calibrated.write_text(json.dumps({"schema_version": 1, "parameters": parameters}))
            proof.write_text(json.dumps({
                "status": "complete", "accepted": True, "profile_path": str(calibrated.resolve()),
                "selected": {"parameters": parameters},
                "base_profile_identity": {"profile_name": loaded.payload["profile_name"], "schema_version": "1.1", "path": str(loaded.path), "sha256": loaded.sha256},
            }))
            inherited_out = root / "inherited"
            inherited_args = list(base); inherited_args[5] = str(inherited_out)
            inherited = self.run_cli(*inherited_args, "--legacy-calibration-profile", str(calibrated), "--legacy-calibration-report", str(proof))
            self.assertEqual(inherited.returncode, 0, inherited.stderr)
            parent = json.loads((inherited_out / "report.json").read_text())["profile"]["legacy_calibration_parent"]
            self.assertEqual(parent["inheritance_scope"], ["legacy_pixel_parameters"])
            self.assertEqual(len(parent["calibration_report_sha256"]), 64)

            legacy_out = root / "legacy"
            legacy = self.run_cli(
                "--reference", str(reference), "--actual", str(actual),
                "--output", str(legacy_out), "--alignment-mode", "strict", "--legacy",
            )
            self.assertEqual(legacy.returncode, 0, legacy.stderr)
            self.assertTrue((legacy_out / "report.json").is_file())
            self.assertEqual(json.loads((legacy_out / "report.json").read_text())["execution"]["mode"], "legacy")

    def test_atomic_blocked_and_error_variants(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            reference, scaled = root / "reference.png", root / "scaled.png"
            image = draw_fixture()
            cv2.imwrite(str(reference), image)
            cv2.imwrite(str(scaled), cv2.resize(image, None, fx=1.04, fy=1.04, interpolation=cv2.INTER_LINEAR))
            blocked_out = root / "blocked"
            blocked = self.run_cli(
                "--reference", str(reference), "--actual", str(scaled), "--output", str(blocked_out),
                "--atomic", "--reference-renderer", "web", "--actual-renderer", "web",
            )
            self.assertEqual(blocked.returncode, 2, blocked.stderr)
            self.assertEqual(json.loads((blocked_out / "report.json").read_text())["report_variant"], "blocked")

            error_out = root / "error"
            errored = self.run_cli(
                "--reference", str(reference), "--actual", str(reference), "--output", str(error_out),
                "--atomic", "--reference-renderer", "figma", "--actual-renderer", "web",
                "--renderer-profile", str(PROFILE),
            )
            self.assertEqual(errored.returncode, 2, errored.stderr)
            self.assertEqual(json.loads((error_out / "report.json").read_text())["report_variant"], "error")

    def test_atomic_missing_input_and_verified_capture_mismatch_report_variants(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            missing = self.run_cli("--atomic", "--output", str(root / "missing"), "--reference-renderer", "web", "--actual-renderer", "web")
            self.assertEqual(missing.returncode, 2)
            self.assertEqual(json.loads((root / "missing/report.json").read_text())["report_variant"], "blocked")
            image = root / "image.png"; cv2.imwrite(str(image), draw_fixture())
            meta = root / "meta.json"; meta.write_text(json.dumps(metadata_payload("actual", "web", mismatch="theme")))
            blocked = self.run_cli(
                "--atomic", "--reference", str(image), "--actual", str(image), "--output", str(root / "capture"),
                "--reference-renderer", "web", "--actual-renderer", "web", "--dom-metadata", str(meta),
            )
            self.assertEqual(blocked.returncode, 2, blocked.stderr)
            report = json.loads((root / "capture/report.json").read_text())
            self.assertEqual(report["report_variant"], "blocked")
            self.assertEqual(report["execution"]["errors"][0]["code"], "capture_theme_mismatch")
            renderer_meta = root / "renderer.json"; renderer_meta.write_text(json.dumps(metadata_payload("actual", "figma")))
            renderer_error = self.run_cli(
                "--atomic", "--reference", str(image), "--actual", str(image), "--output", str(root / "renderer"),
                "--reference-renderer", "web", "--actual-renderer", "web", "--dom-metadata", str(renderer_meta),
            )
            self.assertEqual(renderer_error.returncode, 2, renderer_error.stderr)
            renderer_report = json.loads((root / "renderer/report.json").read_text())
            self.assertEqual(renderer_report["report_variant"], "error")
            self.assertEqual(renderer_report["execution"]["errors"][0]["code"], "metadata_renderer_profile_mismatch")

    def test_atomic_icc_normalization_is_auditable_in_metric_output(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); profile_bytes = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
            image = cv2.cvtColor(draw_fixture(), cv2.COLOR_BGR2RGB)
            for name in ("reference.png", "actual.png"):
                Image.fromarray(image).save(root / name, icc_profile=profile_bytes)
            completed = self.run_cli(
                "--atomic", "--reference", str(root / "reference.png"), "--actual", str(root / "actual.png"),
                "--output", str(root / "out"), "--reference-renderer", "web", "--actual-renderer", "web",
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            report = json.loads((root / "out/report.json").read_text())
            normalized = [metric for atom in report["atoms"] for metric in atom["metrics"] if metric["status"] == "evaluated" and metric["name"].endswith("color_delta_e00")]
            self.assertTrue(normalized)
            self.assertTrue(all(metric["normalized"]["parameters"]["normalization_ids"] == ["icc_to_srgb_v1"] for metric in normalized))
            self.assertTrue(all(len(metric["normalized"]["parameters"]["reference_icc_sha256"]) == 64 for metric in normalized))

            plain = root / "plain.png"; cv2.imwrite(str(plain), draw_fixture())
            mismatch = root / "color-mismatch.json"; mismatch.write_text(json.dumps(metadata_payload("actual", "web", mismatch="color_profile")))
            unavailable = self.run_cli(
                "--atomic", "--reference", str(plain), "--actual", str(plain), "--output", str(root / "unavailable"),
                "--reference-renderer", "web", "--actual-renderer", "web", "--dom-metadata", str(mismatch),
            )
            self.assertEqual(unavailable.returncode, 0, unavailable.stderr)
            unavailable_report = json.loads((root / "unavailable/report.json").read_text())
            color_metrics = [metric for atom in unavailable_report["atoms"] for metric in atom["metrics"] if metric["name"].endswith("color_delta_e00")]
            self.assertTrue(color_metrics)
            self.assertTrue(all(metric["status"] == "not_evaluated" for metric in color_metrics))


if __name__ == "__main__":
    unittest.main()
