#!/usr/bin/env python3
"""Shared deterministic image-comparison primitives."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from atomic_primitives import delta_e_ciede2000, rgb2lab
from atomic_scale import _best_translation_score


DEFAULT_PARAMETERS: dict[str, Any] = {
    "weights": {"structure": 0.55, "color": 0.30, "edge": 0.15},
    "normalization": {"structure": 0.25, "delta_e": 15.0},
    "combined_error_threshold": 0.10,
    "min_defect_pixels": 20,
    "failure_changed_pixel_ratio": 0.002,
}

DEFAULT_ALIGNMENT: dict[str, Any] = {
    "mode": "auto",
    "max_shift": 32,
    "min_overlap_ratio": 0.80,
    "min_alignment_score": 0.10,
}


def load_color(path: Path) -> np.ndarray:
    image = cv2.imread(str(path.expanduser().resolve()), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f"image_decode_failed: {path}")
    return image


def load_valid_mask(paths: list[Path], shape: tuple[int, int]) -> np.ndarray:
    valid = np.ones(shape, dtype=bool)
    for path in paths:
        mask = cv2.imread(str(path.expanduser().resolve()), cv2.IMREAD_GRAYSCALE)
        if mask is None:
            raise ValueError(f"mask_decode_failed: {path}")
        if mask.shape != shape:
            raise ValueError(f"mask_size_mismatch: {path}: {mask.shape} != {shape}")
        valid &= mask < 128
    if not valid.any():
        raise ValueError("mask_excludes_all_pixels")
    return valid


def load_defect_mask(path: Path, shape: tuple[int, int]) -> np.ndarray:
    mask = cv2.imread(str(path.expanduser().resolve()), cv2.IMREAD_GRAYSCALE)
    if mask is None:
        raise ValueError(f"defect_mask_decode_failed: {path}")
    if mask.shape != shape:
        raise ValueError(f"defect_mask_size_mismatch: {path}: {mask.shape} != {shape}")
    return mask >= 128


def alignment_signal(image: np.ndarray) -> np.ndarray:
    """Build an edge-weighted signal so blank UI backgrounds do not dominate."""
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    blurred = cv2.GaussianBlur(gray, (3, 3), 0)
    gradient_x = cv2.Sobel(blurred, cv2.CV_32F, 1, 0, ksize=3)
    gradient_y = cv2.Sobel(blurred, cv2.CV_32F, 0, 1, ksize=3)
    magnitude = cv2.magnitude(gradient_x, gradient_y)
    return cv2.GaussianBlur(magnitude, (3, 3), 0)


def estimate_translation(
    reference: np.ndarray,
    actual: np.ndarray,
    max_shift: int,
) -> tuple[int, int, float, bool, float, float]:
    """Estimate integer translation with a coarse-to-fine hybrid UI score."""
    if max_shift < 0:
        raise ValueError("max_shift_must_be_non_negative")
    common_height = min(reference.shape[0], actual.shape[0])
    common_width = min(reference.shape[1], actual.shape[1])
    if common_height < 16 or common_width < 16:
        raise ValueError("images_too_small_for_alignment")

    def prepare(image: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).astype(np.float32)
        return gray, alignment_signal(image)

    def score_candidate(
        reference_gray: np.ndarray,
        actual_gray: np.ndarray,
        reference_edge: np.ndarray,
        actual_edge: np.ndarray,
        shift_x: int,
        shift_y: int,
    ) -> tuple[float, float, float]:
        reference_bounds, actual_bounds = intersection_bounds(
            reference_gray.shape,
            actual_gray.shape,
            shift_x,
            shift_y,
        )
        ref_x0, ref_y0, ref_x1, ref_y1 = reference_bounds
        act_x0, act_y0, act_x1, act_y1 = actual_bounds
        ref_gray = reference_gray[ref_y0:ref_y1, ref_x0:ref_x1]
        act_gray = actual_gray[act_y0:act_y1, act_x0:act_x1]
        pixel_score = 1.0 - float(np.mean(np.abs(ref_gray - act_gray)) / 255.0)
        ref_edge = reference_edge[ref_y0:ref_y1, ref_x0:ref_x1]
        act_edge = actual_edge[act_y0:act_y1, act_x0:act_x1]
        denominator = float(np.linalg.norm(ref_edge) * np.linalg.norm(act_edge))
        edge_score = float(np.sum(ref_edge * act_edge) / denominator) if denominator > 1e-12 else 0.0
        combined_score = 0.45 * pixel_score + 0.55 * edge_score
        return combined_score, pixel_score, edge_score

    reference_gray, reference_edge = prepare(reference)
    actual_gray, actual_edge = prepare(actual)
    # The coarse estimate operates on the original edge maps. It uses FFT
    # correlation for speed, but never resizes either screenshot.
    _, estimated_x, estimated_y, _ = _best_translation_score(
        reference_edge, actual_edge, max_shift,
    )
    candidates = {
        (x, y)
        for center_x, center_y in ((estimated_x, estimated_y), (0, 0))
        for y in range(max(-max_shift, center_y - 4), min(max_shift, center_y + 4) + 1)
        for x in range(max(-max_shift, center_x - 4), min(max_shift, center_x + 4) + 1)
    }
    best = (float("-inf"), 0, 0, 0.0, 0.0)
    for candidate_x, candidate_y in candidates:
        candidate_score, pixel_score, edge_score = score_candidate(
            reference_gray,
            actual_gray,
            reference_edge,
            actual_edge,
            candidate_x,
            candidate_y,
        )
        rank = (candidate_score, -(abs(candidate_x) + abs(candidate_y)))
        best_rank = (best[0], -(abs(best[1]) + abs(best[2])))
        if rank > best_rank:
            best = (candidate_score, candidate_x, candidate_y, pixel_score, edge_score)

    best_score, shift_x, shift_y, pixel_score, edge_score = best
    hit_boundary = abs(shift_x) == max_shift or abs(shift_y) == max_shift
    return shift_x, shift_y, float(best_score), hit_boundary, pixel_score, edge_score


def intersection_bounds(
    reference_shape: tuple[int, ...],
    actual_shape: tuple[int, ...],
    shift_x: int,
    shift_y: int,
) -> tuple[tuple[int, int, int, int], tuple[int, int, int, int]]:
    """Return matching reference and actual bounds for actual = reference + shift."""
    reference_height, reference_width = reference_shape[:2]
    actual_height, actual_width = actual_shape[:2]
    reference_x0 = max(0, -shift_x)
    reference_y0 = max(0, -shift_y)
    reference_x1 = min(reference_width, actual_width - shift_x)
    reference_y1 = min(reference_height, actual_height - shift_y)
    if reference_x1 <= reference_x0 or reference_y1 <= reference_y0:
        raise ValueError("alignment_has_no_intersection")
    actual_x0 = reference_x0 + shift_x
    actual_y0 = reference_y0 + shift_y
    actual_x1 = reference_x1 + shift_x
    actual_y1 = reference_y1 + shift_y
    return (
        (reference_x0, reference_y0, reference_x1, reference_y1),
        (actual_x0, actual_y0, actual_x1, actual_y1),
    )


def align_pair(
    reference: np.ndarray,
    actual: np.ndarray,
    *,
    mode: str = "auto",
    max_shift: int = 32,
    min_overlap_ratio: float = 0.80,
    min_alignment_score: float = 0.10,
) -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
    """Align by integer translation and crop to the maximum-overlap intersection."""
    if mode not in {"auto", "strict"}:
        raise ValueError(f"unsupported_alignment_mode: {mode}")
    if not 0 < min_overlap_ratio <= 1:
        raise ValueError("min_overlap_ratio_must_be_in_(0,1]")
    if not 0 <= min_alignment_score <= 1:
        raise ValueError("min_alignment_score_must_be_in_[0,1]")

    if mode == "strict":
        if reference.shape[:2] != actual.shape[:2]:
            raise ValueError(f"strict_mode_size_mismatch: {reference.shape} != {actual.shape}")
        shift_x, shift_y, score, hit_boundary = 0, 0, 1.0, False
        pixel_score, edge_score = 1.0, 1.0
    else:
        shift_x, shift_y, score, hit_boundary, pixel_score, edge_score = estimate_translation(
            reference,
            actual,
            max_shift,
        )
        if hit_boundary:
            raise ValueError(
                f"alignment_hit_search_boundary: shift=({shift_x},{shift_y}), max_shift={max_shift}"
            )
        if score < min_alignment_score:
            raise ValueError(
                f"alignment_score_too_low: score={score:.6f}, minimum={min_alignment_score}"
            )

    reference_bounds, actual_bounds = intersection_bounds(
        reference.shape,
        actual.shape,
        shift_x,
        shift_y,
    )
    ref_x0, ref_y0, ref_x1, ref_y1 = reference_bounds
    act_x0, act_y0, act_x1, act_y1 = actual_bounds
    aligned_reference = reference[ref_y0:ref_y1, ref_x0:ref_x1]
    aligned_actual = actual[act_y0:act_y1, act_x0:act_x1]
    overlap_area = int(aligned_reference.shape[0] * aligned_reference.shape[1])
    reference_area = int(reference.shape[0] * reference.shape[1])
    actual_area = int(actual.shape[0] * actual.shape[1])
    overlap_ratio = overlap_area / min(reference_area, actual_area)
    if overlap_ratio < min_overlap_ratio:
        raise ValueError(
            f"alignment_overlap_too_small: ratio={overlap_ratio:.6f}, minimum={min_overlap_ratio}"
        )

    metadata = {
        "mode": mode,
        "shift_x": shift_x,
        "shift_y": shift_y,
        "score": round(score, 6),
        "pixel_score": round(pixel_score, 6),
        "edge_score": round(edge_score, 6),
        "max_shift": max_shift,
        "hit_search_boundary": hit_boundary,
        "reference_bounds": [ref_x0, ref_y0, ref_x1, ref_y1],
        "actual_bounds": [act_x0, act_y0, act_x1, act_y1],
        "intersection_width": int(aligned_reference.shape[1]),
        "intersection_height": int(aligned_reference.shape[0]),
        "overlap_ratio": round(overlap_ratio, 6),
        "reference_coverage": round(overlap_area / reference_area, 6),
        "actual_coverage": round(overlap_area / actual_area, 6),
    }
    return aligned_reference, aligned_actual, metadata


def edge_error_map(reference_gray: np.ndarray, actual_gray: np.ndarray) -> np.ndarray:
    reference_u8 = np.uint8(np.clip(reference_gray * 255.0, 0, 255))
    actual_u8 = np.uint8(np.clip(actual_gray * 255.0, 0, 255))
    reference_edges = cv2.Canny(reference_u8, 80, 160)
    actual_edges = cv2.Canny(actual_u8, 80, 160)
    distance_to_actual = cv2.distanceTransform(255 - actual_edges, cv2.DIST_L2, 3)
    distance_to_reference = cv2.distanceTransform(255 - reference_edges, cv2.DIST_L2, 3)
    error = np.zeros(reference_gray.shape, dtype=np.float32)
    reference_pixels = reference_edges > 0
    actual_pixels = actual_edges > 0
    error[reference_pixels] = np.clip(distance_to_actual[reference_pixels] / 3.0, 0.0, 1.0)
    error[actual_pixels] = np.maximum(
        error[actual_pixels],
        np.clip(distance_to_reference[actual_pixels] / 3.0, 0.0, 1.0),
    )
    return error


def compute_feature_maps(reference: np.ndarray, actual: np.ndarray) -> dict[str, np.ndarray]:
    if reference.shape != actual.shape:
        raise ValueError(f"image_size_mismatch: {reference.shape} != {actual.shape}")
    reference_rgb = cv2.cvtColor(reference, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
    actual_rgb = cv2.cvtColor(actual, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
    reference_blurred = cv2.GaussianBlur(reference_rgb, (3, 3), 0)
    actual_blurred = cv2.GaussianBlur(actual_rgb, (3, 3), 0)
    reference_gray = cv2.cvtColor(reference_blurred, cv2.COLOR_RGB2GRAY)
    actual_gray = cv2.cvtColor(actual_blurred, cv2.COLOR_RGB2GRAY)
    from skimage.metrics import structural_similarity
    _, similarity_map = structural_similarity(
        reference_gray,
        actual_gray,
        data_range=1.0,
        full=True,
        gaussian_weights=True,
        sigma=1.5,
    )
    return {
        "structure": np.clip(1.0 - similarity_map, 0.0, 1.0).astype(np.float32),
        "delta_e": delta_e_ciede2000(
            rgb2lab(reference_blurred),
            rgb2lab(actual_blurred),
        ).astype(np.float32),
        "edge": edge_error_map(reference_gray, actual_gray),
    }


def validate_parameters(parameters: dict[str, Any]) -> None:
    weights = parameters["weights"]
    if set(weights) != {"structure", "color", "edge"}:
        raise ValueError("profile weights must contain structure, color and edge")
    if any(float(value) < 0 for value in weights.values()):
        raise ValueError("profile weights must be non-negative")
    if not np.isclose(sum(float(value) for value in weights.values()), 1.0, atol=1e-6):
        raise ValueError("profile weights must sum to 1")
    if float(parameters["normalization"]["structure"]) <= 0:
        raise ValueError("structure normalization must be positive")
    if float(parameters["normalization"]["delta_e"]) <= 0:
        raise ValueError("delta_e normalization must be positive")
    if not 0 < float(parameters["combined_error_threshold"]) <= 1:
        raise ValueError("combined_error_threshold must be in (0, 1]")
    if int(parameters["min_defect_pixels"]) <= 0:
        raise ValueError("min_defect_pixels must be positive")
    if not 0 <= float(parameters["failure_changed_pixel_ratio"]) <= 1:
        raise ValueError("failure_changed_pixel_ratio must be in [0, 1]")


def merge_parameters(overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    parameters = deepcopy(DEFAULT_PARAMETERS)
    if overrides:
        for key, value in overrides.items():
            if key in {"weights", "normalization"}:
                parameters[key].update(value)
            else:
                parameters[key] = value
    validate_parameters(parameters)
    return parameters


def load_profile(path: Path | None) -> tuple[dict[str, Any], dict[str, Any] | None]:
    if path is None:
        return merge_parameters(), None
    payload = json.loads(path.expanduser().resolve().read_text(encoding="utf-8"))
    parameters = merge_parameters(payload.get("parameters", payload))
    return parameters, payload


def combine_error(maps: dict[str, np.ndarray], parameters: dict[str, Any]) -> np.ndarray:
    weights = parameters["weights"]
    normalization = parameters["normalization"]
    structure = np.clip(maps["structure"] / float(normalization["structure"]), 0.0, 1.0)
    color = np.clip(maps["delta_e"] / float(normalization["delta_e"]), 0.0, 1.0)
    return (
        float(weights["structure"]) * structure
        + float(weights["color"]) * color
        + float(weights["edge"]) * maps["edge"]
    ).astype(np.float32)


def defect_components(raw_defect: np.ndarray) -> tuple[int, np.ndarray, np.ndarray]:
    """Group nearby defects while preserving raw pixels for area and F1."""
    raw_u8 = raw_defect.astype(np.uint8)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
    grouped = cv2.morphologyEx(raw_u8, cv2.MORPH_CLOSE, kernel)
    grouped = cv2.dilate(grouped, kernel, iterations=1)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(grouped, connectivity=8)
    return count, labels, stats


def filter_defect_mask(
    raw_defect: np.ndarray,
    min_defect_pixels: int,
) -> tuple[np.ndarray, list[tuple[int, int, int, int, int, np.ndarray]]]:
    count, labels, stats = defect_components(raw_defect)
    kept = np.zeros(raw_defect.shape, dtype=bool)
    regions: list[tuple[int, int, int, int, int, np.ndarray]] = []
    for index in range(1, count):
        x, y, width, height, grouped_area = [int(value) for value in stats[index]]
        component = labels[y:y + height, x:x + width] == index
        raw_region = raw_defect[y:y + height, x:x + width] & component
        changed_pixels = int(raw_region.sum())
        if changed_pixels < min_defect_pixels:
            continue
        kept[y:y + height, x:x + width] |= raw_region
        regions.append((x, y, width, height, grouped_area, raw_region.copy()))
    return kept, regions


def evaluate_maps(
    maps: dict[str, np.ndarray],
    valid: np.ndarray,
    parameters: dict[str, Any],
) -> dict[str, Any]:
    combined = combine_error(maps, parameters)
    combined[~valid] = 0.0
    raw = (combined >= float(parameters["combined_error_threshold"])) & valid
    defect_mask, regions = filter_defect_mask(raw, int(parameters["min_defect_pixels"]))
    valid_count = int(valid.sum())
    changed_ratio = float(defect_mask.sum() / valid_count)
    return {
        "combined_error": combined,
        "defect_mask": defect_mask,
        "regions": regions,
        "changed_pixel_ratio": changed_ratio,
        "verdict": "fail" if changed_ratio >= float(parameters["failure_changed_pixel_ratio"]) else "pass",
    }
