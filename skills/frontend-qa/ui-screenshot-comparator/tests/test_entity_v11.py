from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np


SKILL_DIR = Path(__file__).resolve().parents[1]
SCRIPTS = SKILL_DIR / "scripts"
sys.path.insert(0, str(SCRIPTS))

from atomic_acceptance import aggregate_verdict, evaluate_atomic  # noqa: E402
from atomic_entity_match import match_entities  # noqa: E402
from atomic_profile import ProfileError, load_atomic_profile  # noqa: E402


PROFILE = SKILL_DIR / "assets/templates/profiles/web-web-strict.json"


def fixture(
    *,
    surface=(242, 242, 242),
    border=(90, 90, 90),
    border_thickness=2,
    text=(25, 25, 25),
    text_scale=.72,
    text_thickness=1,
    icon=(180, 80, 30),
    shadow_opacity=.16,
    aa=True,
) -> np.ndarray:
    image = np.full((160, 240, 3), 252, np.uint8)
    x, y, width, height = 20, 20, 200, 120
    if shadow_opacity:
        alpha = np.zeros(image.shape[:2], np.float32)
        cv2.rectangle(alpha, (x + 2, y + 3), (x + width + 2, y + height + 3), float(shadow_opacity), -1)
        alpha = cv2.GaussianBlur(alpha, (0, 0), 3, borderType=cv2.BORDER_REFLECT_101)
        image = np.uint8(np.rint(image.astype(np.float32) * (1 - alpha[..., None])))
    # The outer box is fixed; border thickness grows inward, matching a
    # border-box UI control instead of OpenCV's centered stroke semantics.
    cv2.rectangle(image, (x, y), (x + width, y + height), border, -1)
    cv2.rectangle(
        image,
        (x + border_thickness, y + border_thickness),
        (x + width - border_thickness, y + height - border_thickness),
        surface,
        -1,
    )
    cv2.putText(
        image,
        "UI TEST",
        (38, 70),
        cv2.FONT_HERSHEY_SIMPLEX,
        text_scale,
        text,
        text_thickness,
        cv2.LINE_AA if aa else cv2.LINE_8,
    )
    cv2.line(image, (38, 90), (132, 90), (105, 105, 105), 1, cv2.LINE_8)
    cv2.circle(image, (184, 61), 8, icon, -1, cv2.LINE_AA if aa else cv2.LINE_8)
    return image


def compact_badge_fixture(*, pill: bool, fill: tuple[int, int, int]) -> np.ndarray:
    """A badge stays below the page-level flat-surface area threshold."""
    image = np.full((800, 1200, 3), 252, np.uint8)
    x, y, width, height = 120, 120, 108, 42
    if pill:
        radius = height // 2
        cv2.rectangle(image, (x + radius, y), (x + width - radius, y + height), fill, -1)
        cv2.circle(image, (x + radius, y + radius), radius, fill, -1)
        cv2.circle(image, (x + width - radius, y + radius), radius, fill, -1)
    else:
        cv2.rectangle(image, (x, y), (x + width, y + height), fill, -1)
    cv2.putText(image, "OPEN", (x + 15, y + 28), cv2.FONT_HERSHEY_SIMPLEX, .55, (32, 82, 48), 1, cv2.LINE_AA)
    return image


def annotated_badge_grid() -> tuple[np.ndarray, list[tuple[int, int, int, int]]]:
    image = np.full((900, 1200, 3), 252, np.uint8)
    boxes = []
    for row in range(4):
        for column in range(5):
            x, y, width, height = 70 + column * 210, 80 + row * 170, 112, 42
            boxes.append((x, y, width + 1, height + 1))
            radius = height // 2
            fill = (205 + row * 4, 238, 214 + column * 3)
            cv2.rectangle(image, (x + radius, y), (x + width - radius, y + height), fill, -1)
            cv2.circle(image, (x + radius, y + radius), radius, fill, -1)
            cv2.circle(image, (x + width - radius, y + radius), radius, fill, -1)
            cv2.putText(image, "OPEN", (x + 17, y + 28), cv2.FONT_HERSHEY_SIMPLEX, .52, (30, 82, 45), 1, cv2.LINE_AA)
    # Compact flat distractors without semantic children must not become controls.
    for index in range(8):
        x, y = 80 + index * 130, 790
        cv2.rectangle(image, (x, y), (x + 72, y + 24), (220, 225, 230), -1)
    return image, boxes


def bbox_iou(first: tuple[int, int, int, int], second: tuple[int, int, int, int]) -> float:
    ax, ay, aw, ah = first
    bx, by, bw, bh = second
    intersection = max(0, min(ax + aw, bx + bw) - max(ax, bx)) * max(0, min(ay + ah, by + bh) - max(ay, by))
    union = aw * ah + bw * bh - intersection
    return intersection / union if union else 0


def issue_tuples(result: dict) -> set[tuple[str, str, str, str]]:
    tuples: set[tuple[str, str, str, str]] = set()
    entity_by_id = {entity["entity_id"]: entity for entity in result["entities"]}
    for atom in result["atoms"]:
        role = entity_by_id[atom["entity_id"]]["role"]
        for metric in atom["metrics"]:
            if metric["status"] == "evaluated" and metric["verdict"] in {"warn", "fail"}:
                tuples.add((role, atom["category"], metric["name"], metric["verdict"]))
    return tuples


class EntityProfileV11Tests(unittest.TestCase):
    def test_profile_is_v11_exact_metric_registry_and_v10_fails_closed(self) -> None:
        loaded = load_atomic_profile(PROFILE, "web", "web", SKILL_DIR)
        self.assertEqual(loaded.payload["schema_version"], "1.1")
        self.assertEqual(loaded.identity()["metric_registry"]["algorithm_version"], "ui-atomic-v1.3.1")
        names = {
            name
            for metrics in loaded.atomic_acceptance["category_thresholds"].values()
            for name in metrics
        }
        self.assertEqual(len(names), 21)
        self.assertTrue({
            "text_visual_height_delta_aligned_px",
            "glyph_ink_coverage_ratio_delta",
            "glyph_stroke_width_delta_aligned_px",
        } <= names)

        payload = copy.deepcopy(loaded.payload)
        payload["schema_version"] = "1.0"
        payload["metric_registry"]["schema_version"] = "1.0"
        payload["metric_registry"]["algorithm_version"] = "ui-atomic-v1.0.0"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "v1.json"
            path.write_text(json.dumps(payload))
            with self.assertRaisesRegex(ProfileError, "unsupported_profile_schema"):
                load_atomic_profile(path, "web", "web", SKILL_DIR)


class EntityGoldenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.profile = load_atomic_profile(PROFILE, "web", "web", SKILL_DIR)

    def evaluate(self, reference: np.ndarray, actual: np.ndarray) -> dict:
        return evaluate_atomic(
            reference,
            actual,
            np.ones(reference.shape[:2], bool),
            self.profile,
            alignment_score=1,
        )

    def assert_only_issue(self, reference: np.ndarray, actual: np.ndarray, expected: tuple[str, str, str, str]) -> dict:
        result = self.evaluate(reference, actual)
        self.assertEqual(issue_tuples(result), {expected})
        self.assertEqual(result["hard_signals"], [])
        return result

    def test_font_color_only_has_exact_typography_tuple(self) -> None:
        self.assert_only_issue(
            fixture(), fixture(text=(95, 95, 95)),
            ("text_line", "typography", "text_foreground_color_delta_e00", "fail"),
        )

    def test_font_weight_change_reports_ink_and_stroke_metrics(self) -> None:
        result = self.evaluate(fixture(text_thickness=1), fixture(text_thickness=2))
        typography = next(atom for atom in result["atoms"] if atom["subtype"] == "typography.line")
        metrics = {metric["name"]: metric for metric in typography["metrics"]}
        expected = {
            "glyph_ink_coverage_ratio_delta",
            "glyph_stroke_width_delta_aligned_px",
        }
        self.assertTrue(expected <= set(typography["required_metric_names"]))
        self.assertEqual(metrics["text_visual_height_delta_aligned_px"]["verdict"], "pass")
        self.assertTrue(all(metrics[name]["status"] == "evaluated" for name in expected))
        self.assertTrue(all(metrics[name]["raw"]["value"] > 0 for name in expected))
        self.assertTrue(any(metrics[name]["verdict"] in {"warn", "fail"} for name in expected))
        weight_issue = next(issue for issue in result["top_issues"] if issue["metric_name"] in expected)
        self.assertEqual(weight_issue["css_families"], ["font-weight"])

    def test_font_size_change_reports_size_and_suppresses_weight(self) -> None:
        result = self.evaluate(fixture(text_scale=.72), fixture(text_scale=.90))
        typography = next(atom for atom in result["atoms"] if atom["subtype"] == "typography.line")
        metrics = {metric["name"]: metric for metric in typography["metrics"]}
        size = metrics["text_visual_height_delta_aligned_px"]
        self.assertEqual(size["status"], "evaluated")
        self.assertEqual(size["verdict"], "fail")
        for name in ("glyph_ink_coverage_ratio_delta", "glyph_stroke_width_delta_aligned_px"):
            self.assertEqual(metrics[name]["status"], "not_evaluated")
            self.assertEqual(metrics[name]["not_evaluated_reason"], "font_size_not_equivalent")
        issue = next(issue for issue in result["top_issues"] if issue["entity_id"] == typography["entity_id"])
        self.assertEqual(issue["metric_name"], "text_visual_height_delta_aligned_px")
        self.assertEqual(issue["css_families"], ["font-size"])

    def test_background_border_shadow_and_icon_each_have_exact_tuple(self) -> None:
        cases = [
            (fixture(surface=(205, 205, 205)), ("container", "surface/background", "surface_core_color_delta_e00", "fail")),
            (fixture(border_thickness=5), ("container", "border/radius", "border_edge_distance_aligned_px", "fail")),
            (fixture(shadow_opacity=.42), ("container", "shadow/effect", "shadow_opacity_profile_rmse", "warn")),
            (fixture(icon=(25, 170, 35)), ("icon", "icon", "icon_core_color_delta_e00", "fail")),
        ]
        baseline = fixture()
        for actual, expected in cases:
            with self.subTest(expected=expected):
                self.assert_only_issue(baseline, actual, expected)

    def test_compact_badge_is_a_control_with_shape_and_surface_evidence(self) -> None:
        reference = compact_badge_fixture(pill=True, fill=(210, 242, 218))
        actual = compact_badge_fixture(pill=False, fill=(236, 236, 236))
        result = self.evaluate(reference, actual)
        controls = [
            entity for entity in result["entities"]
            if entity["role"] == "control" and entity["match_status"] == "matched"
        ]
        self.assertEqual(len(controls), 1)
        control_id = controls[0]["entity_id"]
        control_atoms = [atom for atom in result["atoms"] if atom["entity_id"] == control_id]
        categories = {atom["category"] for atom in control_atoms}
        self.assertIn("surface/background", categories)
        self.assertIn("border/radius", categories)
        metrics = {
            metric["name"]: metric
            for atom in control_atoms
            for metric in atom["metrics"]
            if metric["status"] == "evaluated"
        }
        self.assertIn("surface_core_color_delta_e00", metrics)
        self.assertIn("radius_edge_distance_aligned_px", metrics)
        self.assertIn(metrics["surface_core_color_delta_e00"]["verdict"], {"warn", "fail"})
        self.assertIn(metrics["radius_edge_distance_aligned_px"]["verdict"], {"warn", "fail"})

    def test_annotated_badge_component_precision_and_recall_are_at_least_95_percent(self) -> None:
        image, expected = annotated_badge_grid()
        result = self.evaluate(image, image.copy())
        predicted = [
            (entity["bbox"]["x"], entity["bbox"]["y"], entity["bbox"]["width"], entity["bbox"]["height"])
            for entity in result["entities"]
            if entity["role"] == "control" and entity["match_status"] == "matched"
        ]
        matched_expected = set()
        true_positive = 0
        for candidate in predicted:
            best = max(
                ((bbox_iou(candidate, target), index) for index, target in enumerate(expected) if index not in matched_expected),
                default=(0, -1),
            )
            if best[0] >= .80:
                true_positive += 1
                matched_expected.add(best[1])
        precision = true_positive / max(len(predicted), 1)
        recall = true_positive / len(expected)
        self.assertGreaterEqual(precision, .95, (precision, predicted))
        self.assertGreaterEqual(recall, .95, (recall, predicted))

    def test_icon_matching_rejects_different_visible_shapes(self) -> None:
        def node(side: str, index: int, mask: np.ndarray, bbox: tuple[int, int, int, int]) -> dict:
            return {
                "geometry_id": f"{side}:g{index:06d}", "role": "icon", "bbox": bbox,
                "semantic_parent_geometry_id": f"{side}:g000000", "role_confidence": .95,
                "role_evidence": {"compactness": 1.0, "closed": 1.0, "area_bound": 1.0, "extent_bound": 1.0, "nontext": 1.0},
                "mask": mask,
            }

        canvas_mask = np.ones((100, 100), bool)
        ring = np.zeros((32, 32), np.uint8)
        cv2.circle(ring, (16, 16), 12, 1, 4, cv2.LINE_8)
        arrow = np.zeros((32, 32), np.uint8)
        cv2.polylines(arrow, [np.array([[9, 6], [21, 16], [9, 26]], np.int32)], False, 1, 4, cv2.LINE_8)
        reference = {"nodes": [{
            "geometry_id": "reference:g000000", "role": "canvas", "bbox": (0, 0, 100, 100),
            "semantic_parent_geometry_id": None, "role_confidence": 1.0,
            "role_evidence": {"root": 1.0}, "mask": canvas_mask,
        }, node("reference", 1, ring.astype(bool), (30, 30, 32, 32))]}
        actual = {"nodes": [{
            "geometry_id": "actual:g000000", "role": "canvas", "bbox": (0, 0, 100, 100),
            "semantic_parent_geometry_id": None, "role_confidence": 1.0,
            "role_evidence": {"root": 1.0}, "mask": canvas_mask,
        }, node("actual", 1, arrow.astype(bool), (30, 30, 32, 32))]}
        parameters = {
            "matching_acceptance": {"container_control": .25, "leaf": .35, "icon_mask_iou_min": .35},
            "max_candidates_per_entity": 32,
        }
        result = match_entities(reference, actual, parameters)
        self.assertEqual(result["entity_summary"]["matched_role_counts"], {"canvas": 1})

    def test_aa_only_has_no_geometry_or_hard_signal(self) -> None:
        result = self.evaluate(fixture(aa=True), fixture(aa=False))
        geometry_issues = [item for item in issue_tuples(result) if item[1] == "geometry"]
        self.assertEqual(geometry_issues, [])
        self.assertEqual(result["hard_signals"], [])
        typography = next(atom for atom in result["atoms"] if atom["subtype"] == "typography.line")
        metrics = {metric["name"]: metric for metric in typography["metrics"]}
        self.assertEqual(metrics["glyph_ink_coverage_ratio_delta"]["verdict"], "pass")
        self.assertEqual(metrics["glyph_stroke_width_delta_aligned_px"]["verdict"], "pass")

    def test_roles_tree_ids_summary_and_performance_are_stable(self) -> None:
        image = fixture()
        first, second = self.evaluate(image, image.copy()), self.evaluate(image, image.copy())
        self.assertEqual(first["entities"], second["entities"])
        roles = {entity["role"] for entity in first["entities"]}
        self.assertTrue({"canvas", "container", "text_line", "icon", "divider"} <= roles)
        self.assertFalse(any(entity["role"] == "icon" and entity["bbox"]["width"] == image.shape[1] for entity in first["entities"]))
        ids = {entity["entity_id"] for entity in first["entities"]}
        self.assertTrue(all(entity["parent_entity_id"] is None or entity["parent_entity_id"] in ids for entity in first["entities"]))
        self.assertTrue(all(
            entity["parent_entity_id"] is not None
            for entity in first["entities"]
            if entity["role"] != "canvas"
        ))
        self.assertEqual(first["entity_summary"], second["entity_summary"])
        performance = first["performance"]
        self.assertLessEqual(performance["charged_local_pixel_visits"], 4 * performance["valid_pixel_count_p"])
        self.assertLessEqual(performance["candidate_pairs_k"], 32 * performance["entity_count_e"])

    def test_divider_is_not_text_and_glyphs_never_hard_signal(self) -> None:
        result = self.evaluate(fixture(), fixture())
        divider = [entity for entity in result["entities"] if entity["role"] == "divider"]
        self.assertEqual(len(divider), 1)
        self.assertGreater(divider[0]["bbox"]["width"], 80)
        self.assertLessEqual(divider[0]["bbox"]["height"], 3)
        self.assertFalse(any(signal["kind"].startswith("glyph") for signal in result["hard_signals"]))

    def test_annotated_missing_icon_is_the_only_hard_signal(self) -> None:
        reference, actual = fixture(), fixture()
        cv2.circle(actual, (184, 61), 10, (242, 242, 242), -1, cv2.LINE_8)
        result = self.evaluate(reference, actual)
        self.assertEqual([(signal["kind"], signal["role"]) for signal in result["hard_signals"]], [("missing_entity", "icon")])

    def test_required_not_evaluated_does_not_erase_independent_fail(self) -> None:
        atom = {
            "verdict": "fail",
            "confidence": {"score": .9, "level": "high"},
            "metrics": [
                {"status": "evaluated", "verdict": "fail"},
                {"status": "not_evaluated", "verdict": "not_evaluated"},
            ],
        }
        verdict, _ = aggregate_verdict("complete", [], [atom], [], self.profile.payload)
        self.assertEqual(verdict, "fail")

    def test_zero_atom_categories_and_top_issue_overlay_contract(self) -> None:
        result = self.evaluate(fixture(), fixture(text=(95, 95, 95)))
        for category, summary in result["category_summary"].items():
            if summary["atom_count"] == 0:
                self.assertEqual(summary["verdict"], "not_evaluated", category)
        self.assertEqual([issue["issue_id"] for issue in result["top_issues"]], ["UI-001"])
        self.assertEqual(result["top_issues"][0]["overlay_label"], "UI-001")
        self.assertFalse(any("#" in path for issue in result["top_issues"] for path in issue["artifact_paths"]))


if __name__ == "__main__":
    unittest.main()
