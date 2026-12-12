#!/usr/bin/env python3
"""Opt-in legacy SSIM/DeltaE/edge evidence for UI screenshot comparison."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from comparison_core import compute_feature_maps, evaluate_maps


def _probable_issue(structure: float, color: float, edge: float) -> str:
    scores = {"structure_or_typography": structure, "color": color, "geometry_or_edge": edge}
    return max(scores, key=scores.get)


def build_legacy_evidence(
    aligned_reference: np.ndarray,
    aligned_actual: np.ndarray,
    valid: np.ndarray,
    parameters: dict[str, Any],
    alignment: dict[str, Any],
    *,
    reference_path: Path,
    actual_path: Path,
    mask_paths: list[Path],
    profile_label: str,
    profile_metadata: dict[str, Any] | None,
    reference_shape: tuple[int, ...],
    actual_shape: tuple[int, ...],
    execution_mode: str,
) -> tuple[dict[str, Any], dict[str, np.ndarray]]:
    maps = compute_feature_maps(aligned_reference, aligned_actual)
    evaluation = evaluate_maps(maps, valid, parameters)
    combined_error, defect_mask = evaluation["combined_error"], evaluation["defect_mask"]
    normalization = parameters["normalization"]
    normalized_structure = np.clip(maps["structure"] / float(normalization["structure"]), 0.0, 1.0)
    normalized_color = np.clip(maps["delta_e"] / float(normalization["delta_e"]), 0.0, 1.0)
    ref_x0, ref_y0, _, _ = alignment["reference_bounds"]
    act_x0, act_y0, _, _ = alignment["actual_bounds"]
    height, width = aligned_reference.shape[:2]
    defects: list[dict[str, Any]] = []
    for x, y, box_width, box_height, grouped_area, region_mask in evaluation["regions"]:
        if not region_mask.any():
            continue
        selector = np.s_[y:y + box_height, x:x + box_width]
        region_error = combined_error[selector][region_mask]
        region_structure = normalized_structure[selector][region_mask]
        region_color = normalized_color[selector][region_mask]
        region_edge = maps["edge"][selector][region_mask]
        mean_error = float(region_error.mean())
        mean_structure = float(region_structure.mean())
        mean_color = float(region_color.mean())
        mean_edge = float(region_edge.mean())
        issue = _probable_issue(mean_structure, mean_color, mean_edge)
        if x == 0 and y == 0 and box_width == width and box_height == height and grouped_area / (width * height) < .10:
            issue = "canvas_boundary_or_crop"
        changed_pixels = int(region_mask.sum())
        defects.append({
            "x": x, "y": y, "width": box_width, "height": box_height,
            "reference_box": {"x": x + ref_x0, "y": y + ref_y0, "width": box_width, "height": box_height},
            "actual_box": {"x": x + act_x0, "y": y + act_y0, "width": box_width, "height": box_height},
            "changed_pixels": changed_pixels, "grouped_area": grouped_area,
            "local_score": round(100 * (1 - mean_error), 2), "mean_error": round(mean_error, 4),
            "structure_error": round(mean_structure, 4), "color_error": round(mean_color, 4),
            "edge_error": round(mean_edge, 4),
            "mean_delta_e": round(float(maps["delta_e"][selector][region_mask].mean()), 2),
            "probable_issue": issue, "severity": round(changed_pixels * mean_error, 2),
        })
    defects.sort(key=lambda item: item["severity"], reverse=True)
    valid_count = int(valid.sum())
    report = {
        "status": "complete", "verdict": evaluation["verdict"],
        "execution": {"status": "complete", "mode": execution_mode},
        "reference": str(reference_path.expanduser().resolve()), "actual": str(actual_path.expanduser().resolve()),
        "masks": [str(path.expanduser().resolve()) for path in mask_paths],
        "profile": profile_label, "profile_metadata": profile_metadata, "parameters": parameters,
        "raw_geometry": {
            "reference_width": int(reference_shape[1]), "reference_height": int(reference_shape[0]),
            "actual_width": int(actual_shape[1]), "actual_height": int(actual_shape[0]),
            "width_delta": int(actual_shape[1] - reference_shape[1]),
            "height_delta": int(actual_shape[0] - reference_shape[0]),
            "same_size": reference_shape[:2] == actual_shape[:2],
        },
        "alignment": alignment, "width": width, "height": height,
        "overall_score": round(float(100 * (1 - combined_error[valid].mean())), 2),
        "global_ssim": round(float(1 - maps["structure"][valid].mean()), 4),
        "changed_pixel_ratio": round(evaluation["changed_pixel_ratio"], 6),
        "valid_pixel_ratio": round(float(valid_count / valid.size), 6),
        "defect_count": len(defects), "defects": defects,
    }
    heatmap = cv2.applyColorMap(np.uint8(np.clip(combined_error * 255, 0, 255)), cv2.COLORMAP_JET)
    heatmap[~valid] = (128, 128, 128)
    visualization = cv2.addWeighted(aligned_actual, .65, heatmap, .35, 0)
    for index, defect in enumerate(defects[:10], start=1):
        x, y, box_width, box_height = (defect[key] for key in ("x", "y", "width", "height"))
        cv2.rectangle(visualization, (x, y), (x + box_width, y + box_height), (0, 0, 255), 2)
        cv2.putText(visualization, f"#{index}", (x, max(y - 6, 14)), cv2.FONT_HERSHEY_SIMPLEX, .45, (0, 0, 255), 1, cv2.LINE_AA)
    return report, {
        "comparison": visualization,
        "heatmap": heatmap,
        "defect_mask": defect_mask.astype(np.uint8) * 255,
    }


def _markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Legacy UI Pixel Evidence", "",
        f"- Verdict: {report['verdict']}",
        f"- Overall score: {report['overall_score']}/100",
        f"- Global SSIM: {report['global_ssim']}",
        f"- Changed pixel ratio: {report['changed_pixel_ratio']}",
        f"- Defect count: {report['defect_count']}", "", "## Defects", "",
    ]
    if not report["defects"]:
        lines.append("- None")
    for index, defect in enumerate(report["defects"], start=1):
        lines.append(
            f"{index}. x={defect['x']}, y={defect['y']}, w={defect['width']}, h={defect['height']}; "
            f"local score={defect['local_score']}; probable issue={defect['probable_issue']}"
        )
    return "\n".join(lines) + "\n"


def write_legacy_files(
    report: dict[str, Any], artifacts: dict[str, np.ndarray], output: Path, *, prefixed: bool,
) -> None:
    prefix = "legacy-" if prefixed else ""
    (output / f"{prefix}report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (output / f"{prefix}report.md").write_text(_markdown(report), encoding="utf-8")
    cv2.imwrite(str(output / f"{prefix}heatmap.png"), artifacts["heatmap"])
    cv2.imwrite(str(output / f"{prefix}defect-mask.png"), artifacts["defect_mask"])
    if not prefixed:
        cv2.imwrite(str(output / "comparison.png"), artifacts["comparison"])
