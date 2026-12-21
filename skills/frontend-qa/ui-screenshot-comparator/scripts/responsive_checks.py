#!/usr/bin/env python3
"""Screenshot-only responsive layout diagnostics across Web viewport sizes."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from atomic_entities import build_entities
from atomic_primitives import delta_e_ciede2000, rgb2lab


SEVERITY = {"pass": 0, "warn": 1, "fail": 2}


def _background_color(image: np.ndarray) -> np.ndarray:
    height, width = image.shape[:2]
    size = max(2, min(12, height // 8, width // 8))
    samples = np.concatenate([
        image[:size, :size].reshape(-1, 3),
        image[:size, width - size:].reshape(-1, 3),
        image[height - size:, :size].reshape(-1, 3),
        image[height - size:, width - size:].reshape(-1, 3),
    ])
    return np.median(samples, axis=0)


def _horizontal_clipping(name: str, image: np.ndarray) -> list[dict[str, Any]]:
    background = _background_color(image)
    foreground = np.max(np.abs(image.astype(np.float32) - background), axis=2) > 12
    count, _, stats, _ = cv2.connectedComponentsWithStats(foreground.astype(np.uint8), 8)
    height, width = image.shape[:2]
    checks = []
    for index in range(1, count):
        x, y, box_width, box_height, area = map(int, stats[index])
        compact = 8 <= box_height <= 120 and 8 <= box_width <= 320 and area >= 24
        touches_horizontal_edge = x <= 1 or x + box_width >= width - 1
        if compact and touches_horizontal_edge:
            checks.append({
                "code": "component_edge_clipping", "verdict": "fail", "screenshot": name,
                "bbox": {"x": x, "y": y, "width": box_width, "height": box_height},
                "evidence": {"foreground_area": area, "viewport_width": width, "axis": "horizontal"},
            })
    return checks


def _intersection_over_smaller(first: tuple[int, int, int, int], second: tuple[int, int, int, int]) -> float:
    ax, ay, aw, ah = first
    bx, by, bw, bh = second
    intersection = max(0, min(ax + aw, bx + bw) - max(ax, bx)) * max(0, min(ay + ah, by + bh) - max(ay, by))
    return intersection / max(min(aw * ah, bw * bh), 1)


def _overlap_checks(name: str, nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    eligible = [node for node in nodes if node["role"] in {"control", "text_line", "icon"}]
    checks = []
    for index, first in enumerate(eligible):
        for second in eligible[index + 1:]:
            if first.get("semantic_parent_geometry_id") != second.get("semantic_parent_geometry_id"):
                continue
            overlap = _intersection_over_smaller(first["bbox"], second["bbox"])
            if overlap > .25:
                checks.append({
                    "code": "component_overlap", "verdict": "fail", "screenshot": name,
                    "geometry_ids": [first["geometry_id"], second["geometry_id"]],
                    "evidence": {"intersection_over_smaller": overlap, "threshold": .25},
                })
    return checks


def _control_descriptor(image: np.ndarray, node: dict[str, Any]) -> dict[str, Any]:
    x, y, width, height = node["bbox"]
    crop = image[y:y + height, x:x + width]
    if crop.size:
        inset = crop[2:-2, 2:-2] if min(crop.shape[:2]) > 4 else crop
        median_bgr = np.median(inset.reshape(-1, 3), axis=0)
    else:
        median_bgr = np.zeros(3)
    median_rgb = median_bgr[::-1].astype(np.float64) / 255
    lab = rgb2lab(median_rgb.reshape(1, 1, 3)).reshape(3)
    return {
        "geometry_id": node["geometry_id"], "bbox": node["bbox"],
        "width": width, "height": height, "aspect": width / max(height, 1), "lab": lab,
    }


def _style_checks(
    first_name: str,
    first: list[dict[str, Any]],
    second_name: str,
    second: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    if len(first) != len(second):
        return [{
            "code": "compact_control_count_changed", "verdict": "warn",
            "screenshots": [first_name, second_name],
            "evidence": {"first_count": len(first), "second_count": len(second)},
        }]
    checks = []
    for index, (before, after) in enumerate(zip(first, second)):
        color_delta = float(delta_e_ciede2000(before["lab"].reshape(1, 1, 3), after["lab"].reshape(1, 1, 3))[0, 0])
        height_delta = abs(before["height"] - after["height"])
        aspect_delta = abs(before["aspect"] - after["aspect"]) / max(before["aspect"], after["aspect"], 1e-12)
        if color_delta > 3 or height_delta > 2 or aspect_delta > .25:
            checks.append({
                "code": "compact_control_style_changed",
                "verdict": "fail" if color_delta > 6 or height_delta > 4 or aspect_delta > .40 else "warn",
                "screenshots": [first_name, second_name], "component_index": index,
                "geometry_ids": [before["geometry_id"], after["geometry_id"]],
                "evidence": {
                    "fill_delta_e00": color_delta, "height_delta_px": height_delta,
                    "aspect_ratio_delta": aspect_delta,
                    "tolerance": {"fill_warn": 3, "fill_fail": 6, "height_warn_px": 2, "height_fail_px": 4, "aspect_warn": .25, "aspect_fail": .40},
                },
            })
    return checks


def analyze_responsive(
    screenshots: list[tuple[str, np.ndarray]],
    parameters: dict[str, Any],
) -> dict[str, Any]:
    dimensions = {(image.shape[1], image.shape[0]) for _, image in screenshots}
    if len(dimensions) < 2:
        return {
            "status": "not_evaluated",
            "reason": "responsive_requires_distinct_viewport_sizes",
            "verdict": "not_evaluated",
            "checks": [],
        }
    analyses = []
    checks = []
    for name, image in screenshots:
        if image.ndim != 3 or image.shape[2] != 3:
            raise ValueError("responsive_screenshot_must_be_bgr")
        valid = np.ones(image.shape[:2], bool)
        entity_result = build_entities(name, image, valid, parameters)
        nodes = entity_result["nodes"]
        controls = sorted(
            (_control_descriptor(image, node) for node in nodes if node["role"] == "control"),
            key=lambda item: (item["bbox"][1], item["bbox"][0], item["geometry_id"]),
        )
        checks.extend(_horizontal_clipping(name, image))
        checks.extend(_overlap_checks(name, nodes))
        analyses.append({
            "name": name, "width": image.shape[1], "height": image.shape[0],
            "role_counts": entity_result["role_counts"], "controls": controls,
        })
    for before, after in zip(analyses, analyses[1:]):
        checks.extend(_style_checks(before["name"], before["controls"], after["name"], after["controls"]))
    verdict = max((check["verdict"] for check in checks), key=lambda item: SEVERITY[item], default="pass")
    serializable = []
    for analysis in analyses:
        serializable.append({key: value for key, value in analysis.items() if key != "controls"} | {"control_count": len(analysis["controls"])})
    return {
        "schema_version": "1.0", "status": "complete", "verdict": verdict,
        "screenshots": serializable, "checks": checks,
        "comparison_policy": {
            "absolute_position_across_viewports": "not_compared",
            "layout": ["horizontal_clipping", "sibling_overlap"],
            "style_continuity": ["compact_control_fill", "height", "aspect_ratio"],
        },
        "limitations": [
            "screenshot_only cannot prove CSS media-query intent",
            "component identity across viewports uses stable reading order",
            "project-specific hidden components and breakpoint rules require optional metadata or annotations",
        ],
    }


def _fit_preview(image: np.ndarray, width: int, height: int) -> tuple[np.ndarray, float, int, int]:
    """Return a 1:1 center crop/padded preview and its raw-coordinate offset."""
    canvas = np.full((height, width, 3), 246, np.uint8)
    source_x = max(0, (image.shape[1] - width) // 2)
    source_y = max(0, (image.shape[0] - height) // 2)
    source = image[
        source_y:source_y + min(image.shape[0], height),
        source_x:source_x + min(image.shape[1], width),
    ]
    destination_x = max(0, (width - source.shape[1]) // 2)
    destination_y = max(0, (height - source.shape[0]) // 2)
    canvas[
        destination_y:destination_y + source.shape[0],
        destination_x:destination_x + source.shape[1],
    ] = source
    return canvas, 1.0, destination_x - source_x, destination_y - source_y


def write_responsive_files(
    report: dict[str, Any],
    screenshots: list[tuple[str, np.ndarray]],
    output: Path,
) -> None:
    (output / "responsive-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = [
        "# Responsive Screenshot Acceptance", "",
        f"- Status: {report['status']}", f"- Verdict: {report['verdict']}",
        "- Absolute positions across different viewports: not compared", "", "## Checks", "",
    ]
    if not report.get("checks"):
        lines.append("- None")
    for check in report.get("checks", []):
        scope = check.get("screenshot") or " -> ".join(check.get("screenshots", []))
        lines.append(f"- [{check['verdict']}] {check['code']} ({scope})")
    lines.extend(["", "## Limitations", ""])
    lines.extend(f"- {item}" for item in report.get("limitations", []))
    (output / "responsive-report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    panel_width, panel_height = 560, 390
    columns = min(2, max(1, len(screenshots)))
    rows = max(1, (len(screenshots) + columns - 1) // columns)
    canvas = np.full((rows * panel_height, columns * panel_width, 3), 250, np.uint8)
    checks_by_name: dict[str, list[dict[str, Any]]] = {}
    for check in report.get("checks", []):
        if check.get("screenshot"):
            checks_by_name.setdefault(check["screenshot"], []).append(check)
    for index, (name, image) in enumerate(screenshots):
        row, column = divmod(index, columns)
        x0, y0 = column * panel_width, row * panel_height
        preview, scale, inset_x, inset_y = _fit_preview(image, panel_width - 20, panel_height - 58)
        canvas[y0 + 48:y0 + 48 + preview.shape[0], x0 + 10:x0 + 10 + preview.shape[1]] = preview
        cv2.putText(canvas, f"{name} | {image.shape[1]}x{image.shape[0]}", (x0 + 12, y0 + 28), cv2.FONT_HERSHEY_SIMPLEX, .48, (50, 50, 50), 1, cv2.LINE_AA)
        for check in checks_by_name.get(name, []):
            bbox = check.get("bbox")
            if not bbox:
                continue
            left = x0 + 10 + inset_x + int(round(bbox["x"] * scale))
            top = y0 + 48 + inset_y + int(round(bbox["y"] * scale))
            right = left + int(round(bbox["width"] * scale))
            bottom = top + int(round(bbox["height"] * scale))
            cv2.rectangle(canvas, (left, top), (right, bottom), (0, 0, 255), 2)
    cv2.imwrite(str(output / "responsive-comparison.png"), canvas)
