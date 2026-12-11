#!/usr/bin/env python3
"""Shared integer-only alignment for bbox-local style evidence."""

from __future__ import annotations

from typing import Any

import numpy as np

from comparison_core import estimate_translation, intersection_bounds


def slice_bounds(value: np.ndarray, bounds: list[int]) -> np.ndarray:
    x0, y0, x1, y1 = bounds
    return value[y0:y1, x0:x1]


def apply_recorded_alignment(
    reference: np.ndarray,
    actual: np.ndarray,
    alignment: dict[str, Any],
) -> tuple[np.ndarray, np.ndarray]:
    reference_bounds = alignment.get("reference_bounds")
    actual_bounds = alignment.get("actual_bounds")
    if not reference_bounds or not actual_bounds:
        height = min(reference.shape[0], actual.shape[0])
        width = min(reference.shape[1], actual.shape[1])
        return reference[:height, :width], actual[:height, :width]
    return slice_bounds(reference, reference_bounds), slice_bounds(actual, actual_bounds)


def align_local_pair(
    reference: np.ndarray,
    actual: np.ndarray,
    *,
    max_shift: int = 4,
    min_overlap_ratio: float = 0.60,
    min_alignment_score: float = 0.10,
) -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
    """Align local style evidence without resampling or hiding geometry."""
    common_height = min(reference.shape[0], actual.shape[0])
    common_width = min(reference.shape[1], actual.shape[1])

    def identity(reason: str, score: float | None = None, hit_boundary: bool = False):
        bounds = [0, 0, common_width, common_height]
        overlap_area = common_width * common_height
        minimum_area = min(
            reference.shape[0] * reference.shape[1],
            actual.shape[0] * actual.shape[1],
        )
        metadata = {
            "status": "not_evaluated", "reason": reason,
            "shift": {"x": 0, "y": 0, "unit": "aligned_px"},
            "score": None if score is None else round(float(score), 6),
            "hit_search_boundary": hit_boundary,
            "reference_bounds": bounds, "actual_bounds": bounds,
            "overlap_ratio": round(overlap_area / max(1, minimum_area), 6),
            "max_shift": max_shift, "resampling": False,
        }
        return reference[:common_height, :common_width], actual[:common_height, :common_width], metadata

    if common_height < 16 or common_width < 16:
        return identity("crop_too_small")

    safe_shift = min(
        max_shift + 1,
        reference.shape[0] - 1,
        reference.shape[1] - 1,
        actual.shape[0] - 1,
        actual.shape[1] - 1,
    )
    shift_x, shift_y, score, hit_boundary, _, _ = estimate_translation(
        reference, actual, safe_shift,
    )
    reference_bounds, actual_bounds = intersection_bounds(
        reference.shape, actual.shape, shift_x, shift_y,
    )
    ref_x0, ref_y0, ref_x1, ref_y1 = reference_bounds
    overlap_area = (ref_x1 - ref_x0) * (ref_y1 - ref_y0)
    overlap_ratio = overlap_area / max(
        1,
        min(
            reference.shape[0] * reference.shape[1],
            actual.shape[0] * actual.shape[1],
        ),
    )
    if hit_boundary or abs(shift_x) > max_shift or abs(shift_y) > max_shift:
        return identity("alignment_hit_search_boundary", score, True)
    if score < min_alignment_score:
        return identity("alignment_score_too_low", score)
    if overlap_ratio < min_overlap_ratio:
        return identity("alignment_overlap_too_small", score)

    metadata = {
        "status": "pass", "reason": "maximum_original_pixel_overlap",
        "shift": {"x": shift_x, "y": shift_y, "unit": "aligned_px"},
        "score": round(float(score), 6), "hit_search_boundary": False,
        "reference_bounds": list(reference_bounds),
        "actual_bounds": list(actual_bounds),
        "overlap_ratio": round(float(overlap_ratio), 6),
        "max_shift": max_shift, "resampling": False,
    }
    return (
        slice_bounds(reference, metadata["reference_bounds"]),
        slice_bounds(actual, metadata["actual_bounds"]),
        metadata,
    )


def build_local_style_evidence(
    reference: np.ndarray,
    actual: np.ndarray,
    reference_mask: np.ndarray,
    actual_mask: np.ndarray,
    reference_bbox: tuple[int, int, int, int],
    actual_bbox: tuple[int, int, int, int],
) -> dict[str, Any]:
    """Build one canonical transform for metrics and component rendering."""
    if reference_mask.shape == actual_mask.shape and np.array_equal(reference_mask, actual_mask):
        height, width = reference.shape[:2]
        alignment = {
            "status": "pass", "reason": "bbox_local_mask_identity",
            "shift": {"x": 0, "y": 0, "unit": "aligned_px"},
            "score": 1.0, "hit_search_boundary": False,
            "reference_bounds": [0, 0, width, height],
            "actual_bounds": [0, 0, width, height],
            "overlap_ratio": 1.0, "max_shift": 4, "resampling": False,
        }
    else:
        ref_signal = np.full_like(reference, 245)
        act_signal = np.full_like(actual, 245)
        ref_signal[reference_mask] = reference[reference_mask]
        act_signal[actual_mask] = actual[actual_mask]
        _, _, alignment = align_local_pair(ref_signal, act_signal)
    alignment = {
        **alignment,
        "reference_bbox": {"x": reference_bbox[0], "y": reference_bbox[1], "width": reference_bbox[2], "height": reference_bbox[3]},
        "actual_bbox": {"x": actual_bbox[0], "y": actual_bbox[1], "width": actual_bbox[2], "height": actual_bbox[3]},
        "geometry_position_frame": "global_aligned_px_before_local_alignment",
    }
    return {
        "reference_mask": slice_bounds(reference_mask, alignment["reference_bounds"]),
        "actual_mask": slice_bounds(actual_mask, alignment["actual_bounds"]),
        "alignment": alignment,
    }
