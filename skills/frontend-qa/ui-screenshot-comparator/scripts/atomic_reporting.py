#!/usr/bin/env python3
"""Stable atomic report builder and minimal visualization writer."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from atomic_profile import sha256_file
from atomic_local_alignment import apply_recorded_alignment


CATEGORY_ORDER = ("geometry", "typography", "surface/background", "border/radius", "shadow/effect", "icon")
CATEGORY_COLORS = {
    "geometry": (220, 120, 30),
    "typography": (180, 60, 200),
    "surface/background": (60, 170, 70),
    "border/radius": (30, 145, 240),
    "shadow/effect": (180, 150, 20),
    "icon": (190, 70, 100),
}
SEVERITY = {"pass": 0, "not_evaluated": 1, "warn": 2, "fail": 3}


def fidelity_capture_status(reference_shape: tuple[int, ...], actual_shape: tuple[int, ...]) -> dict[str, Any]:
    reference_height, reference_width = int(reference_shape[0]), int(reference_shape[1])
    actual_height, actual_width = int(actual_shape[0]), int(actual_shape[1])
    width_ratio = abs(reference_width - actual_width) / max(reference_width, 1)
    height_ratio = abs(reference_height - actual_height) / max(reference_height, 1)
    maximum_ratio = max(width_ratio, height_ratio)
    recommended = maximum_ratio > .005
    return {
        "status": "warn" if recommended else "pass",
        "policy": "same_raw_pixel_dimensions_before_alignment",
        "reference": {"width": reference_width, "height": reference_height},
        "actual": {"width": actual_width, "height": actual_height},
        "width_delta_ratio": width_ratio, "height_delta_ratio": height_ratio,
        "tolerance_ratio": .005,
        "browser_recapture_recommended": recommended,
        "affects_atomic_verdict": False,
    }


def _conditions(renderer: str) -> dict[str, str]:
    return {
        "viewport": "not_applicable" if renderer == "figma" else "unknown",
        "dpr": "not_applicable" if renderer == "figma" else "unknown",
        "fonts": "unknown", "locale": "unknown", "theme": "unknown",
        "color_profile": "unknown", "data_animation_state": "unknown",
    }


def capture_conditions(reference_renderer: str, actual_renderer: str) -> dict[str, dict[str, str]]:
    return {
        "reference": {"renderer": "known", **_conditions(reference_renderer)},
        "actual": {"renderer": "known", **_conditions(actual_renderer)},
    }


def build_complete_report(
    *,
    profile: Any,
    reference_path: Path,
    actual_path: Path,
    mask_paths: list[Path],
    reference_shape: tuple[int, ...],
    actual_shape: tuple[int, ...],
    reference_renderer: str,
    actual_renderer: str,
    metadata: dict[str, Any],
    scale: dict[str, Any],
    alignment: dict[str, Any],
    atomic: dict[str, Any],
    capture_conditions_map: dict[str, dict[str, Any]] | None = None,
    capture_limitations: list[str] | None = None,
    color_audit: dict[str, Any] | None = None,
    debug_artifacts: bool = False,
    legacy_evidence: bool = False,
) -> dict[str, Any]:
    ref_path, act_path = reference_path.expanduser().resolve(), actual_path.expanduser().resolve()
    ref_x0, ref_y0, ref_x1, ref_y1 = alignment["reference_bounds"]
    act_x0, act_y0, act_x1, act_y1 = alignment["actual_bounds"]
    width, height = alignment["intersection_width"], alignment["intersection_height"]
    conditions = capture_conditions_map or capture_conditions(reference_renderer, actual_renderer)
    def status_conditions(side: str) -> dict[str, str]:
        return {key: value if isinstance(value, str) else "known" for key, value in conditions[side].items() if key != "renderer"}
    metadata_status = metadata["status"]
    limitations = [
        {"code": "implementation_properties_unverified", "message": "pixel evidence does not prove CSS, DOM, token, or resource identity"},
        {"code": "capture_conditions_unknown", "message": "fonts, locale, theme, and color profile were not independently verified"},
        {"code": "thresholds_require_calibration", "message": "initial thresholds are not a calibrated CI quality gate"},
    ]
    if metadata_status == "not_provided":
        limitations.append({"code": "metadata_not_provided", "message": "analysis used canonical screenshot-only evidence"})
    elif metadata_status in {"partial", "invalid"}:
        limitations.append({"code": "metadata_incomplete", "message": "invalid or partial metadata was ignored where untrusted"})
    for item in capture_limitations or []:
        limitations.append({"code": item, "message": item.replace("_", " ")})
    gates = [
        {"id": "input", "status": "pass", "details": []},
        {"id": "profile", "status": "pass", "details": []},
        {"id": "scale_consistency", "status": scale["status"], "details": []},
        {"id": "alignment", "status": "pass", "details": []},
        {"id": "metadata", "status": "pass", "details": [metadata_status]},
        {"id": "atomic_evidence", "status": "pass", "details": []},
    ]
    return {
        "schema_version": "1.1", "report_variant": "complete",
        "execution": {"status": "complete", "mode": "atomic", "gates": gates, "errors": []},
        "profile": profile.identity(),
        "capture": {
            "reference": {
                "path": str(ref_path), "sha256": sha256_file(ref_path),
                "renderer": {"kind": reference_renderer, "name": reference_renderer, "version": None},
                "conditions": status_conditions("reference"),
            },
            "actual": {
                "path": str(act_path), "sha256": sha256_file(act_path),
                "renderer": {"kind": actual_renderer, "name": actual_renderer, "version": None},
                "conditions": status_conditions("actual"),
            },
            "masks": [
                {"path": str(path.expanduser().resolve()), "sha256": sha256_file(path.expanduser().resolve()), "space_id": "reference_image_px", "behavior": "ignore_white"}
                for path in mask_paths
            ],
            "metadata": {"status": metadata_status, "sources": metadata["sources"]},
        },
        "coordinate_spaces": [
            {
                "id": "reference_image_px", "unit": "image_px", "side": "reference", "origin": "top_left",
                "extent": {"width": int(reference_shape[1]), "height": int(reference_shape[0])},
                "to_aligned_px": {"kind": "affine_2d", "matrix_order": "row_major_2x3", "matrix": [1, 0, -ref_x0, 0, 1, -ref_y0]},
            },
            {
                "id": "actual_image_px", "unit": "image_px", "side": "actual", "origin": "top_left",
                "extent": {"width": int(actual_shape[1]), "height": int(actual_shape[0])},
                "to_aligned_px": {"kind": "affine_2d", "matrix_order": "row_major_2x3", "matrix": [1, 0, -act_x0, 0, 1, -act_y0]},
            },
            {
                "id": "aligned_px", "unit": "aligned_px", "side": "shared", "origin": "top_left",
                "extent": {"width": width, "height": height},
                "to_aligned_px": {"kind": "affine_2d", "matrix_order": "row_major_2x3", "matrix": [1, 0, 0, 0, 1, 0]},
            },
        ],
        "alignment": {
            "status": "pass", "mode": alignment["mode"],
            "shift": {"x": alignment["shift_x"], "y": alignment["shift_y"], "unit": "image_px", "sign_convention": "actual_equals_reference_plus_shift"},
            "score": alignment["score"], "scale_consistency": scale,
            "reference_region": {"space_id": "reference_image_px", "x": ref_x0, "y": ref_y0, "width": ref_x1 - ref_x0, "height": ref_y1 - ref_y0},
            "actual_region": {"space_id": "actual_image_px", "x": act_x0, "y": act_y0, "width": act_x1 - act_x0, "height": act_y1 - act_y0},
            "intersection": {"space_id": "aligned_px", "x": 0, "y": 0, "width": width, "height": height},
            "overlap_ratio": alignment["overlap_ratio"],
        },
        "performance": atomic["performance"],
        "entity_summary": atomic["entity_summary"], "entities": atomic["entities"],
        "atoms": atomic["atoms"], "hard_signals": atomic["hard_signals"],
        "top_issues": atomic["top_issues"], "category_summary": atomic["category_summary"],
        "overall_verdict": atomic["overall_verdict"], "limitations": limitations,
        "artifacts": {
            "report": "report.json", "report_markdown": "report.md",
            "comparison": "comparison.png", "component_comparison": "comparison-components.png",
            "alignment_overlay": "alignment-overlay.png",
            "difference_only": "difference-only.png",
            **({
                "aligned_reference": "aligned-reference.png", "aligned_actual": "aligned-actual.png",
                "side_by_side": "side-by-side.png",
            } if debug_artifacts else {}),
            **({
                "legacy_report": "legacy-report.json", "legacy_report_markdown": "legacy-report.md",
                "legacy_heatmap": "legacy-heatmap.png", "legacy_defect_mask": "legacy-defect-mask.png",
            } if legacy_evidence else {}),
        },
        "extensions": {
            "fidelity_capture": fidelity_capture_status(reference_shape, actual_shape),
            "matched_blocking_rule": atomic["matched_rule"],
            "analysis_parameters": atomic["analysis_parameters"],
            "role_conflicts": atomic["role_conflicts"],
            "diagnostics": atomic["diagnostics"],
            "color_profile_audit": color_audit or {},
        },
    }


def build_cli_summary(report: dict[str, Any], output: Path) -> dict[str, Any]:
    """Summarize the finalized report without changing its on-disk schema."""
    path = output / "report.json"
    categories = report.get("category_summary", {})
    summary = {
        "status": report["execution"]["status"],
        "overall_verdict": report.get("overall_verdict"),
        "category_summary": {name: item["verdict"] for name, item in categories.items()},
        "limitations": [item["code"] for item in report["limitations"]],
        "risks": {},
        "warn_count": None, "fail_count": None, "not_evaluated_count": None, "issue_count": None,
        "errors": [
            {key: error[key] for key in ("gate", "code", "message")}
            for error in report["execution"]["errors"]
        ],
        "report_path": str(path.resolve()),
        "report_sha256": sha256_file(path),
    }
    if summary["status"] == "complete":
        for verdict in ("warn", "fail", "not_evaluated"):
            summary[f"{verdict}_count"] = sum(item[verdict] for item in categories.values())
        summary["issue_count"] = summary["warn_count"] + summary["fail_count"]
        responsive = report["extensions"].get("responsive", {})
        summary["risks"] = {
            "fidelity_capture": report["extensions"]["fidelity_capture"]["status"],
            "scale_consistency": report["alignment"]["scale_consistency"]["status"],
            "responsive_status": responsive.get("status"),
            "responsive_verdict": responsive.get("verdict"),
            "hard_signal_count": sum(signal["detected"] for signal in report["hard_signals"]),
        }
    return summary


def _metric_exceedance(metric: dict[str, Any], verdict: str) -> float:
    value = float(metric["normalized"]["value"])
    divisor = float(metric["thresholds"]["warn_max" if verdict == "fail" else "pass_max"])
    return float("inf") if divisor == 0 and value > 0 else value / divisor if divisor else 0.0


def _component_panels(report: dict[str, Any]) -> list[dict[str, Any]]:
    """Select at most three actionable component examples per non-pass category."""
    entities = {entity["entity_id"]: entity for entity in report.get("entities", [])}
    entity_roles = {entity_id: entity.get("role", "unknown") for entity_id, entity in entities.items()}
    atoms = {(atom["entity_id"], atom["category"]): atom for atom in report.get("atoms", [])}
    top_by_key = {
        (issue["entity_id"], issue["category"]): {
            **issue,
            "role": entity_roles.get(issue["entity_id"], issue.get("role", "unknown")),
            "source": "top_issue",
        }
        for issue in report["top_issues"]
    }
    candidates = dict(top_by_key)
    observation_index = 1
    for atom in report["atoms"]:
        if atom["verdict"] not in {"warn", "fail"}:
            continue
        evaluated = [
            metric for metric in atom["metrics"]
            if metric["status"] == "evaluated" and metric["verdict"] in {"warn", "fail"}
        ]
        if not evaluated:
            continue
        effective = "warn" if atom["verdict"] == "warn" else None
        ranked = []
        for metric in evaluated:
            verdict = effective or metric["verdict"]
            ranked.append((_metric_exceedance(metric, verdict), metric, verdict))
        exceedance, metric, verdict = max(ranked, key=lambda item: (SEVERITY[item[2]], item[0], item[1]["name"]))
        key = (atom["entity_id"], atom["category"])
        if key in candidates:
            continue
        candidates[key] = {
            "issue_id": f"OBS-{observation_index:03d}",
            "overlay_label": f"OBS-{observation_index:03d}",
            "entity_id": atom["entity_id"],
            "role": entity_roles.get(atom["entity_id"], atom["subtype"].split(".", 1)[0]),
            "bbox": atom["bbox"], "category": atom["category"],
            "metric_name": metric["name"], "raw_value": metric["raw"]["value"],
            "normalized_value": metric["normalized"]["value"], "thresholds": metric["thresholds"],
            "verdict": verdict, "exceedance_ratio": exceedance,
            "confidence": atom["confidence"], "source": "category_representative",
        }
        observation_index += 1
    selected = []
    for category in CATEGORY_ORDER:
        category_candidates = [item for item in candidates.values() if item["category"] == category]
        category_candidates.sort(key=lambda item: (
            -SEVERITY[item["verdict"]],
            -int(item["role"] in {"control", "icon"}),
            -float(item["exceedance_ratio"]),
            -float(item["confidence"]["score"]), item["issue_id"],
        ))
        representatives = category_candidates[:3]
        control = next((item for item in category_candidates if item["role"] == "control"), None)
        if control and representatives and not any(item["role"] == "control" for item in representatives):
            representatives[-1] = control
        selected.extend(representatives)
    for panel in selected:
        entity = entities.get(panel["entity_id"], {})
        atom = atoms.get((panel["entity_id"], panel["category"]), {})
        panel["reference_bbox"] = _side_bbox(entity, "reference", panel["bbox"])
        panel["actual_bbox"] = _side_bbox(entity, "actual", panel["bbox"])
        if panel["category"] == "geometry":
            panel["local_alignment"] = {
                "status": "not_applied", "reason": "geometry_uses_global_aligned_frame",
                "shift": {"x": 0, "y": 0, "unit": "aligned_px"}, "resampling": False,
            }
        else:
            panel["local_alignment"] = atom.get("evidence", {}).get("local_alignment", {
                "status": "not_evaluated", "reason": "local_alignment_evidence_missing",
                "shift": {"x": 0, "y": 0, "unit": "aligned_px"}, "resampling": False,
            })
    return selected


def _overview_regions(report: dict[str, Any]) -> list[dict[str, Any]]:
    """Map leaf issues to their nearest visible component for page-level annotation."""
    entities = {entity["entity_id"]: entity for entity in report.get("entities", [])}
    regions: list[dict[str, Any]] = []
    displayed: set[str] = set()
    for issue in report["top_issues"][:10]:
        source = entities.get(issue["entity_id"])
        display = source
        current = source
        text_line_fallback = None
        if source and source.get("role") not in {"container", "control"}:
            while current and current.get("parent_entity_id"):
                parent = entities.get(current["parent_entity_id"])
                if parent is None or parent.get("role") == "canvas":
                    break
                if parent.get("role") in {"container", "control"}:
                    display = parent
                    break
                if parent.get("role") == "text_line":
                    text_line_fallback = parent
                current = parent
            if display is source and text_line_fallback is not None:
                display = text_line_fallback
        display_entity_id = display["entity_id"] if display else issue["entity_id"]
        if display_entity_id in displayed:
            continue
        displayed.add(display_entity_id)
        regions.append({
            **issue,
            "source_entity_id": issue["entity_id"],
            "display_entity_id": display_entity_id,
            "bbox": _side_bbox(display, "actual", issue["bbox"]),
        })
    return regions


def _draw_overview(report: dict[str, Any], actual: np.ndarray) -> np.ndarray:
    header_height = 72
    visualization = np.full((actual.shape[0] + header_height, actual.shape[1], 3), 250, np.uint8)
    visualization[header_height:] = actual
    cv2.putText(visualization, "OVERVIEW | color=category | solid=fail | thin=warn", (12, 22), cv2.FONT_HERSHEY_SIMPLEX, .55, (40, 40, 40), 1, cv2.LINE_AA)
    x = 12
    for category in CATEGORY_ORDER:
        color = CATEGORY_COLORS[category]
        cv2.rectangle(visualization, (x, 39), (x + 12, 51), color, -1)
        label = category.replace("/", "-")
        cv2.putText(visualization, label, (x + 17, 51), cv2.FONT_HERSHEY_SIMPLEX, .38, (55, 55, 55), 1, cv2.LINE_AA)
        x += max(90, 18 + 8 * len(label))
        if x >= visualization.shape[1] - 90:
            break
    for issue in _overview_regions(report):
        bbox = issue["bbox"]
        color = CATEGORY_COLORS[issue["category"]]
        thickness = 3 if issue["verdict"] == "fail" else 1
        first = (bbox["x"], bbox["y"] + header_height)
        second = (bbox["x"] + bbox["width"], bbox["y"] + bbox["height"] + header_height)
        cv2.rectangle(visualization, first, second, color, thickness)
        label = f"{issue['issue_id']} {issue['category'].split('/')[0]} {issue['verdict'].upper()}"
        cv2.putText(visualization, label, (first[0], max(header_height + 12, first[1] - 4)), cv2.FONT_HERSHEY_SIMPLEX, .38, color, 1, cv2.LINE_AA)
    return visualization


def _side_bbox(entity: dict[str, Any] | None, side: str, fallback: dict[str, Any]) -> dict[str, Any]:
    if entity and entity.get(side) and entity[side].get("bbox"):
        return entity[side]["bbox"]
    return fallback


def _crop(image: np.ndarray, bbox: dict[str, Any], padding: int = 10) -> np.ndarray:
    x0 = max(0, int(bbox["x"]) - padding)
    y0 = max(0, int(bbox["y"]) - padding)
    x1 = min(image.shape[1], int(bbox["x"] + bbox["width"]) + padding)
    y1 = min(image.shape[0], int(bbox["y"] + bbox["height"]) + padding)
    return image[y0:y1, x0:x1] if x1 > x0 and y1 > y0 else np.full((1, 1, 3), 245, np.uint8)


def _fit(image: np.ndarray, width: int, height: int) -> np.ndarray:
    """Place an original-pixel crop on a fixed canvas without resampling."""
    canvas = np.full((height, width, 3), 246, np.uint8)
    source_x = max(0, (image.shape[1] - width) // 2)
    source_y = max(0, (image.shape[0] - height) // 2)
    source = image[
        source_y:source_y + min(image.shape[0], height),
        source_x:source_x + min(image.shape[1], width),
    ]
    x, y = (width - source.shape[1]) // 2, (height - source.shape[0]) // 2
    canvas[y:y + source.shape[0], x:x + source.shape[1]] = source
    return canvas


def _component_evidence_crops(
    panel: dict[str, Any], reference: np.ndarray, actual: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    if panel["category"] == "geometry":
        return _crop(reference, panel["bbox"]), _crop(actual, panel["bbox"])
    ref_crop = _crop(reference, panel["reference_bbox"], padding=0)
    act_crop = _crop(actual, panel["actual_bbox"], padding=0)
    return apply_recorded_alignment(ref_crop, act_crop, panel["local_alignment"])


def _draw_alignment_overlay(reference: np.ndarray, actual: np.ndarray) -> np.ndarray:
    """Render an exact-size 50% overlay of already aligned original pixels."""
    if reference.shape != actual.shape:
        raise ValueError("alignment_overlay_shape_mismatch")
    return cv2.addWeighted(reference, .5, actual, .5, 0)


def _draw_difference_only(reference: np.ndarray, actual: np.ndarray) -> np.ndarray:
    """Render changed pixels only; identical pixels are fully transparent."""
    if reference.shape != actual.shape:
        raise ValueError("difference_only_shape_mismatch")
    raw = cv2.absdiff(reference, actual)
    magnitude = np.max(raw, axis=2)
    visible = np.clip(raw.astype(np.uint16) * 4, 0, 255).astype(np.uint8)
    alpha = np.where(
        magnitude == 0,
        0,
        np.clip(np.maximum(64, magnitude.astype(np.uint16) * 4), 0, 255),
    ).astype(np.uint8)
    visible[alpha == 0] = 0
    return np.dstack([visible, alpha])


def _draw_component_details(report: dict[str, Any], reference: np.ndarray, actual: np.ndarray, panels: list[dict[str, Any]]) -> np.ndarray:
    width = max(actual.shape[1], 1080)
    if not panels:
        canvas = np.full((120, width, 3), 250, np.uint8)
        cv2.putText(canvas, "COMPONENT DETAILS | no actionable component issues", (18, 62), cv2.FONT_HERSHEY_SIMPLEX, .65, (55, 55, 55), 1, cv2.LINE_AA)
        return canvas
    panel_width, panel_height = 700, 190
    columns = max(1, width // panel_width)
    rows = (len(panels) + columns - 1) // columns
    canvas = np.full((rows * panel_height, columns * panel_width, 3), 250, np.uint8)
    for index, panel in enumerate(panels):
        row, column = divmod(index, columns)
        x0, y0 = column * panel_width, row * panel_height
        color = CATEGORY_COLORS[panel["category"]]
        cv2.rectangle(canvas, (x0 + 4, y0 + 4), (x0 + panel_width - 5, y0 + panel_height - 5), color, 2 if panel["verdict"] == "fail" else 1)
        title = f"{panel['issue_id']} | {panel['category']} | {panel['verdict'].upper()}"
        local = panel["local_alignment"]
        shift = local["shift"]
        metric = (
            f"{panel['metric_name']}={float(panel['normalized_value']):.3g}  "
            f"warn>{float(panel['thresholds']['warn_max']):.3g}  "
            f"local={local['status']}({shift['x']},{shift['y']})"
        )
        cv2.putText(canvas, title, (x0 + 12, y0 + 22), cv2.FONT_HERSHEY_SIMPLEX, .43, color, 1, cv2.LINE_AA)
        cv2.putText(canvas, metric, (x0 + 12, y0 + 41), cv2.FONT_HERSHEY_SIMPLEX, .35, (65, 65, 65), 1, cv2.LINE_AA)
        # The panel reuses the exact transform already recorded by its atom.
        # Geometry stays in the global frame and is never locally realigned.
        local_reference, local_actual = _component_evidence_crops(panel, reference, actual)
        ref_crop = _fit(local_reference, 156, 112)
        act_crop = _fit(local_actual, 156, 112)
        difference = cv2.absdiff(ref_crop, act_crop)
        overlay = _draw_alignment_overlay(ref_crop, act_crop)
        for offset, label, image in (
            (12, "REFERENCE 1:1", ref_crop),
            (184, "ALIGNED ACTUAL 1:1", act_crop),
            (356, "OVERLAY 50%", overlay),
            (528, "DIFF 1:1", difference),
        ):
            canvas[y0 + 60:y0 + 172, x0 + offset:x0 + offset + 156] = image
            cv2.putText(canvas, label, (x0 + offset, y0 + 57), cv2.FONT_HERSHEY_SIMPLEX, .32, (80, 80, 80), 1, cv2.LINE_AA)
    return canvas


def write_atomic_files(report: dict[str, Any], reference: np.ndarray, actual: np.ndarray, output: Path) -> None:
    lines = [
        "# Atomic UI Screenshot Acceptance", "",
        f"- Execution: {report['execution']['status']}",
        f"- Overall verdict: {report.get('overall_verdict', report['report_variant'])}",
    ]
    if report["report_variant"] == "complete":
        lines.extend([
            f"- Profile: {report['profile']['profile_name']} ({report['profile']['sha256'][:12]})",
            f"- Renderer pair: {report['capture']['reference']['renderer']['kind']} -> {report['capture']['actual']['renderer']['kind']}",
            f"- Scale gate: {report['alignment']['scale_consistency']['status']} ({report['alignment']['scale_consistency']['diagnostic']})",
            f"- Alignment: dx={report['alignment']['shift']['x']}, dy={report['alignment']['shift']['y']}, score={report['alignment']['score']}",
            f"- Fidelity capture: {report['extensions']['fidelity_capture']['status']} (raw-size recapture recommended={report['extensions']['fidelity_capture']['browser_recapture_recommended']})",
            f"- Atoms: {len(report['atoms'])}", "", "## Categories", "",
        ])
        for category, summary in report["category_summary"].items():
            lines.append(f"- {category}: {summary['verdict']} (pass={summary['pass']}, warn={summary['warn']}, fail={summary['fail']}, not_evaluated={summary['not_evaluated']})")
        lines.extend(["", "## Top actionable issues", ""])
        if not report["top_issues"]:
            lines.append("- None")
        for issue in report["top_issues"]:
            lines.append(
                f"- {issue['issue_id']} [{issue['verdict']}] {issue['category']} / {issue['role']} / {issue['metric_name']}: "
                f"raw={issue['raw_value']:.4g}, normalized={issue['normalized_value']:.4g}, "
                f"pass<={issue['thresholds']['pass_max']}, warn<={issue['thresholds']['warn_max']}; "
                f"confidence={issue['confidence']['score']:.3f}; CSS={', '.join(issue['css_families'])}"
            )
        panels = _component_panels(report)
        overview_regions = _overview_regions(report)
        report["extensions"]["visualization"] = {
            "pixel_policy": {
                "scale": 1.0,
                "allowed_transforms": ["global_integer_translation", "component_local_integer_translation", "intersection_crop", "display_padding"],
                "resampling": False,
                "padding_affects_metrics": False,
            },
            "overview_issue_ids": [region["issue_id"] for region in overview_regions],
            "overview_regions": [{
                key: region[key]
                for key in ("issue_id", "source_entity_id", "display_entity_id", "category", "verdict", "bbox")
            } for region in overview_regions],
            "component_panels": panels,
            "category_colors_bgr": {key: list(value) for key, value in CATEGORY_COLORS.items()},
        }
        lines.extend(["", "## Visual evidence", ""])
        lines.append("- Overview: comparison.png (deduplicated nearest-component regions sourced from Top 10 issues)")
        lines.append("- Alignment overlay: alignment-overlay.png (50% reference + 50% actual after global integer translation)")
        lines.append("- Difference only: difference-only.png (identical pixels transparent; changed pixels visible by magnitude)")
        lines.append("- Component details: comparison-components.png (local integer alignment; 1:1 reference/aligned actual/50% overlay/diff; no resize)")
        if "responsive" in report["extensions"]:
            lines.append(f"- Responsive: {report['extensions']['responsive']['status']} / {report['extensions']['responsive']['verdict']} (responsive-report.json)")
        lines.extend(["", "## Limitations", ""])
        lines.extend(f"- {item['code']}: {item['message']}" for item in report["limitations"])
        cv2.imwrite(str(output / "comparison.png"), _draw_overview(report, actual))
        cv2.imwrite(str(output / "comparison-components.png"), _draw_component_details(report, reference, actual, panels))
        cv2.imwrite(str(output / "alignment-overlay.png"), _draw_alignment_overlay(reference, actual))
        cv2.imwrite(str(output / "difference-only.png"), _draw_difference_only(reference, actual))
    else:
        lines.extend(["", "## Errors", ""])
        lines.extend(f"- {item['code']}: {item['message']}" for item in report["execution"]["errors"])
        cv2.imwrite(str(output / "comparison.png"), actual)
        cv2.imwrite(str(output / "comparison-components.png"), _draw_component_details(report, reference, actual, []))
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (output / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
