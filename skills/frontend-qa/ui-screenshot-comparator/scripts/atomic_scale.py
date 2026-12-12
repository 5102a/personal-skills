#!/usr/bin/env python3
"""Read-only scale-consistency diagnostic for atomic screenshot comparison."""

from __future__ import annotations

import math
from typing import Any

import cv2
import numpy as np
from scipy.signal import correlate

from atomic_primitives import sobel_magnitude


FAST_DIMENSION_DELTA = .005
EXACT_CROP_ALIGNMENT_SCORE = .995


def _integral(image: np.ndarray) -> np.ndarray:
    return cv2.integral(image.astype(np.float64), sdepth=cv2.CV_64F)


def _rect_sum(integral: np.ndarray, x0: int, y0: int, x1: int, y1: int) -> float:
    return float(integral[y1, x1] - integral[y0, x1] - integral[y1, x0] + integral[y0, x0])


def _best_translation_score(reference: np.ndarray, actual: np.ndarray, max_shift: int) -> tuple[float, int, int, int]:
    # One FFT correlation computes every cross-product; integral images supply
    # the exact per-intersection mean/variance for all integer translations.
    cross = correlate(actual, reference, mode="full", method="fft")
    ref_sum, ref_sq = _integral(reference), _integral(reference * reference)
    act_sum, act_sq = _integral(actual), _integral(actual * actual)
    ranked = []
    for dy in range(-max_shift, max_shift + 1):
        for dx in range(-max_shift, max_shift + 1):
            ref_x0, ref_y0 = max(0, -dx), max(0, -dy)
            ref_x1 = min(reference.shape[1], actual.shape[1] - dx)
            ref_y1 = min(reference.shape[0], actual.shape[0] - dy)
            if ref_x1 <= ref_x0 or ref_y1 <= ref_y0:
                score = -1.0
            else:
                act_x0, act_y0 = ref_x0 + dx, ref_y0 + dy
                act_x1, act_y1 = ref_x1 + dx, ref_y1 + dy
                count = (ref_x1 - ref_x0) * (ref_y1 - ref_y0)
                sum_ref = _rect_sum(ref_sum, ref_x0, ref_y0, ref_x1, ref_y1)
                sum_act = _rect_sum(act_sum, act_x0, act_y0, act_x1, act_y1)
                variance_ref = _rect_sum(ref_sq, ref_x0, ref_y0, ref_x1, ref_y1) - sum_ref * sum_ref / count
                variance_act = _rect_sum(act_sq, act_x0, act_y0, act_x1, act_y1) - sum_act * sum_act / count
                denominator = math.sqrt(max(0.0, variance_ref) * max(0.0, variance_act))
                cross_sum = float(cross[dy + reference.shape[0] - 1, dx + reference.shape[1] - 1])
                score = (cross_sum - sum_ref * sum_act / count) / denominator if denominator > 1e-12 else -1.0
            support = max(0, ref_x1 - ref_x0) * max(0, ref_y1 - ref_y0)
            ranked.append((score, -(abs(dx) + abs(dy)), -dy, -dx, dx, dy, support))
    best = max(ranked)
    return best[0], best[4], best[5], best[6]


def _relative_dimension_delta(reference: np.ndarray, actual: np.ndarray) -> float:
    ratios = []
    for first, second in zip(reference.shape[:2], actual.shape[:2]):
        denominator = min(first, second)
        ratios.append(abs(first - second) / denominator if denominator else 1.0)
    return max(ratios)


def _default_config() -> dict[str, Any]:
    return {
        "candidate_min": .95, "candidate_max": 1.05, "candidate_step": .005,
        "identity_scale": 1.0, "min_scale_delta": .005, "min_correlation_gain": .03,
        "confirmation_mode": "axis_consensus_v1", "max_axis_scale_disagreement": .005,
        "min_axis_correlation_gain": .005, "ambiguous_action": "pass",
        "common_support_required": False, "diagnostic_resample_only": True,
        "mismatch_action": "blocked",
    }


def scale_consistency_gate(
    reference: np.ndarray,
    actual: np.ndarray,
    max_shift: int = 32,
    config: dict[str, Any] | None = None,
    alignment_score: float | None = None,
) -> dict[str, Any]:
    """Check raw capture extents without ever resampling either screenshot."""
    settings = dict(_default_config() if config is None else config)
    dimension_delta = _relative_dimension_delta(reference, actual)
    if alignment_score is None:
        alignment_score = _best_translation_score(
            sobel_magnitude(reference), sobel_magnitude(actual), max_shift,
        )[0]
    ref_height, ref_width = reference.shape[:2]
    act_height, act_width = actual.shape[:2]
    width_delta = (act_width - ref_width) / max(ref_width, 1)
    height_delta = (act_height - ref_height) / max(ref_height, 1)
    delta = float(settings["min_scale_delta"])
    checks = {
        "x_extent_changed": abs(width_delta) >= delta - 1e-12,
        "y_extent_changed": abs(height_delta) >= delta - 1e-12,
        "same_direction": width_delta * height_delta > 0,
        "axis_deltas_agree": abs(abs(width_delta) - abs(height_delta)) <= float(settings["max_axis_scale_disagreement"]) + 1e-12,
        "not_exact_crop": float(alignment_score) < EXACT_CROP_ALIGNMENT_SCORE,
    }
    stage_a = all(checks[name] for name in ("x_extent_changed", "y_extent_changed", "same_direction", "axis_deltas_agree"))
    consensus = stage_a and checks["not_exact_crop"]
    reasons = [name for name, passed in checks.items() if not passed]
    if not stage_a:
        reasons.insert(0, "raw_extent_evidence_insufficient")
    if consensus:
        reasons = ["isotropic_raw_extent_change_without_exact_crop_evidence"]
    executed = dimension_delta >= FAST_DIMENSION_DELTA
    return {
        "status": settings["mismatch_action"] if consensus else settings["ambiguous_action"],
        "diagnostic": "raw_extent_scale_mismatch" if consensus else (
            "exact_crop_or_intersection" if stage_a and not checks["not_exact_crop"] else "raw_extent_match_or_nonuniform_layout"
        ),
        "identity_score": round(float(alignment_score), 6),
        "best_scale": 1.0,
        "best_scale_score": round(float(alignment_score), 6),
        "executed": executed,
        "reason": "raw_extent_check" if executed else "same_raw_extent_fast_path",
        "fast_path": {
            "dimension_delta": round(float(dimension_delta), 6),
            "dimension_delta_threshold": FAST_DIMENSION_DELTA,
            "alignment_score": round(float(alignment_score), 6),
            "alignment_score_threshold": EXACT_CROP_ALIGNMENT_SCORE,
            "probe": None,
        },
        "searches": {},
        "confirmation": {
            "mode": settings["confirmation_mode"], "method": "raw_extent_no_resample_v1",
            "stage_a_isotropic_evidence": stage_a,
            "consensus": consensus, "checks": checks, "reasons": reasons,
        },
        "support_policy": {
            "mode": "original_pixel_intersection",
            "common_support_required": settings["common_support_required"],
            "support_recorded_per_candidate": False,
        },
        "diagnostic_resample_used_for_metrics": False,
        "resampling_used": False,
        "raw_extent": {
            "reference": {"width": ref_width, "height": ref_height},
            "actual": {"width": act_width, "height": act_height},
            "width_delta_ratio": round(float(width_delta), 6),
            "height_delta_ratio": round(float(height_delta), 6),
        },
    }
