#!/usr/bin/env python3
"""Deterministic bbox-local style metrics and ownership registry."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np
from skimage.color import deltaE_ciede2000, rgb2lab

from atomic_primitives import type7
from atomic_local_alignment import build_local_style_evidence, slice_bounds


ALGORITHM_VERSION = "ui-atomic-v1.3.1"
TEXT_SIZE_PARAMETERS = {
    "estimator_id": "matched_text_line_visual_height_v1",
    "equivalence_max_aligned_px": 1.0,
}
SUBTYPES: dict[str, tuple[str, list[str]]] = {
    "geometry.box": ("geometry", ["entity_position_delta_aligned_px", "entity_size_delta_aligned_px"]),
    "geometry.spacing": ("geometry", ["entity_spacing_delta_aligned_px"]),
    "typography.line": ("typography", ["text_line_anchor_delta_aligned_px", "text_line_box_size_delta_aligned_px", "text_baseline_delta_aligned_px", "text_visual_height_delta_aligned_px", "text_foreground_color_delta_e00", "glyph_edge_distance_aligned_px", "glyph_ink_coverage_ratio_delta", "glyph_stroke_width_delta_aligned_px"]),
    "surface.canvas": ("surface/background", ["surface_core_color_delta_e00", "surface_coverage_ratio_delta"]),
    "surface.solid": ("surface/background", ["surface_core_color_delta_e00", "surface_coverage_ratio_delta"]),
    "border.outline": ("border/radius", ["border_edge_distance_aligned_px", "radius_edge_distance_aligned_px", "border_core_color_delta_e00"]),
    "border.divider": ("border/radius", ["border_edge_distance_aligned_px", "border_core_color_delta_e00"]),
    "shadow.outer": ("shadow/effect", ["shadow_offset_delta_aligned_px", "shadow_extent_delta_aligned_px", "shadow_opacity_profile_rmse"]),
    "icon.vector_like": ("icon", ["icon_edge_distance_aligned_px", "icon_core_color_delta_e00"]),
}
LOCAL_ALIGNED_METRICS = {
    "glyph_edge_distance_aligned_px",
    "border_edge_distance_aligned_px",
    "icon_edge_distance_aligned_px",
}


def _metric(value: float | None, reason: str, mask_id: str, parameters: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "value": None if value is None else float(value),
        "reason": reason if value is None else None,
        "parameters": {"algorithm_version": ALGORITHM_VERSION, "input_mask_id": mask_id, **(parameters or {})},
    }


def _normalized(measured: dict[str, Any], value: float | None, color_context: Any | None) -> dict[str, Any]:
    if value is not None and color_context is not None and color_context.status == "normalized":
        measured["normalized_value"] = float(value)
        measured["normalization"] = {
            "ids": ["icc_to_srgb_v1"],
            "reference_icc_sha256": color_context.reference_icc_sha256,
            "actual_icc_sha256": color_context.actual_icc_sha256,
        }
    return measured


def _linear_rgb(bgr: np.ndarray) -> np.ndarray:
    rgb = bgr[..., ::-1].astype(np.float64) / 255
    return np.where(rgb <= .04045, rgb / 12.92, ((rgb + .055) / 1.055) ** 2.4)


def _linear_to_srgb(linear: np.ndarray) -> np.ndarray:
    return np.where(linear <= .0031308, linear * 12.92, 1.055 * np.power(np.maximum(linear, 0), 1 / 2.4) - .055)


def _lab(image: np.ndarray) -> np.ndarray:
    return rgb2lab(image[..., ::-1].astype(np.float64) / 255)


def _delta(first: np.ndarray, second: np.ndarray) -> float:
    return float(deltaE_ciede2000(first.reshape(1, 1, 3), second.reshape(1, 1, 3))[0, 0])


def _vector_median(samples: np.ndarray) -> np.ndarray:
    values = [type7(samples[:, channel], .5) for channel in range(samples.shape[1])]
    if any(value is None for value in values):
        raise ValueError("empty_vector_median")
    return np.asarray(values, dtype=np.float64)


def _bbox_union(first: tuple[int, int, int, int], second: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    x0, y0 = min(first[0], second[0]), min(first[1], second[1])
    x1, y1 = max(first[0] + first[2], second[0] + second[2]), max(first[1] + first[3], second[1] + second[3])
    return x0, y0, x1 - x0, y1 - y0


@dataclass
class MetricContext:
    reference: np.ndarray
    actual: np.ndarray
    valid: np.ndarray
    reference_entities: dict[str, Any]
    actual_entities: dict[str, Any]
    algorithm_parameters: dict[str, Any]
    charged_local_pixel_visits: int = 0
    cache_hits: int = 0
    cache_misses: int = 0
    _cache: set[tuple[Any, ...]] = field(default_factory=set)

    def charge(self, side: str, node: dict[str, Any], kind: str, pixels: int | None = None) -> None:
        key = (side, node["geometry_id"], node["bbox"], kind)
        if key in self._cache:
            self.cache_hits += 1
            return
        self._cache.add(key); self.cache_misses += 1
        self.charged_local_pixel_visits += pixels if pixels is not None else node["bbox"][2] * node["bbox"][3]

    def crop(self, side: str, node: dict[str, Any], image: np.ndarray | None = None) -> np.ndarray:
        self.charge(side, node, "feature_crop")
        source = image if image is not None else self.reference if side == "reference" else self.actual
        x, y, width, height = node["bbox"]
        return source[y:y + height, x:x + width]


def _chamfer(reference: np.ndarray, actual: np.ndarray, ctx: MetricContext, ref_node: dict[str, Any], act_node: dict[str, Any], kind: str) -> float | None:
    if not reference.any() or not actual.any():
        return None
    height, width = max(reference.shape[0], actual.shape[0]), max(reference.shape[1], actual.shape[1])
    ref = np.zeros((height, width), bool); act = np.zeros((height, width), bool)
    ref[:reference.shape[0], :reference.shape[1]] = reference
    act[:actual.shape[0], :actual.shape[1]] = actual
    ctx.charge("reference", ref_node, f"distance:{kind}", height * width)
    ctx.charge("actual", act_node, f"distance:{kind}", height * width)
    to_act = cv2.distanceTransform((~act).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    to_ref = cv2.distanceTransform((~ref).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    first, second = type7(to_act[ref], .95), type7(to_ref[act], .95)
    return max(first, second) if first is not None and second is not None else None


def _glyph_weight_stats(
    mask: np.ndarray,
    params: dict[str, Any],
    ctx: MetricContext,
    side: str,
    node: dict[str, Any],
) -> tuple[float, float] | None:
    foreground = mask.astype(bool)
    sample_count = int(foreground.sum())
    if foreground.size == 0 or sample_count < params["minimum_foreground_samples"]:
        return None
    ctx.charge(side, node, "glyph_weight_distance", foreground.size)
    distance = cv2.distanceTransform(
        foreground.astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE,
    )
    radius = type7(distance[foreground], params["stroke_radius_quantile"])
    if radius is None:
        return None
    coverage = sample_count / foreground.size
    return float(coverage), float(params["stroke_width_multiplier"] * radius)


def _text_endpoint(crop: np.ndarray, glyph_mask: np.ndarray, params: dict[str, Any]) -> np.ndarray | None:
    if crop.size == 0 or glyph_mask.shape != crop.shape[:2] or int(glyph_mask.sum()) < 3:
        return None
    lab = _lab(crop).reshape(-1, 3)
    linear = _linear_rgb(crop).reshape(-1, 3)
    luminance = (.2126 * linear[:, 0] + .7152 * linear[:, 1] + .0722 * linear[:, 2])
    coords = np.indices(crop.shape[:2]).transpose(1, 2, 0).reshape(-1, 2)
    seeds = []
    for q in params["color_clustering"]["initial_quantiles"]:
        quantile = type7(luminance, q)
        order = np.lexsort((coords[:, 1], coords[:, 0], np.abs(luminance - quantile)))
        seeds.append(lab[order[0]].copy())
    centroids = np.asarray(seeds)
    labels = np.zeros(len(lab), np.int32)
    for _ in range(params["color_clustering"]["max_iterations"]):
        distances = np.sum((lab[:, None, :] - centroids[None, :, :]) ** 2, axis=2)
        labels = np.argmin(distances, axis=1)
        updated = centroids.copy()
        for cluster in range(2):
            members = lab[labels == cluster]
            if len(members):
                updated[cluster] = members.mean(axis=0)
            else:
                other = 1 - cluster
                distance = np.sum((lab - updated[other]) ** 2, axis=1)
                order = np.lexsort((coords[:, 1], coords[:, 0], -distance))
                updated[cluster] = lab[order[0]]
        if np.max(np.abs(updated - centroids)) < params["color_clustering"]["convergence_epsilon"]:
            centroids = updated
            break
        centroids = updated
    glyph = glyph_mask.reshape(-1)
    overlap = [float(np.mean(glyph[labels == cluster])) if np.any(labels == cluster) else 0 for cluster in range(2)]
    cluster_luminance = [float(np.mean(luminance[labels == cluster])) if np.any(labels == cluster) else math.inf for cluster in range(2)]
    foreground = min(range(2), key=lambda cluster: (-overlap[cluster], cluster_luminance[cluster], cluster))
    background = 1 - foreground
    fg = linear[labels == foreground].mean(axis=0)
    bg = linear[labels == background].mean(axis=0)
    samples = linear[glyph & (labels == foreground)]
    if not len(samples):
        return None
    denominator = max(float(np.dot(fg - bg, fg - bg)), params["aa_endpoint"]["epsilon"])
    t = ((samples - bg) @ (fg - bg)) / denominator
    t95 = min(params["aa_endpoint"]["clamp_max"], max(params["aa_endpoint"]["clamp_min"], type7(t, params["aa_endpoint"]["quantile"]) or 0))
    endpoint = np.clip(bg + t95 * (fg - bg), 0, 1)
    return rgb2lab(_linear_to_srgb(endpoint).reshape(1, 1, 3))[0, 0]


def _surface_stats(crop: np.ndarray) -> tuple[np.ndarray, float] | None:
    if min(crop.shape[:2]) <= 4:
        return None
    core = crop[2:-2, 2:-2]
    if core.shape[0] * core.shape[1] < 16:
        return None
    samples = _lab(core).reshape(-1, 3)
    median = _vector_median(samples)
    distance = deltaE_ciede2000(samples.reshape(-1, 1, 3), median.reshape(1, 1, 3)).reshape(-1)
    coverage = float(np.mean(distance <= 2))
    return median, coverage


def _canvas_stats(image: np.ndarray) -> tuple[np.ndarray, float] | None:
    band = min(8, image.shape[0] // 4, image.shape[1] // 4)
    if band <= 0:
        return None
    samples_rgb = np.concatenate([
        image[:band].reshape(-1, 3), image[-band:].reshape(-1, 3),
        image[band:-band, :band].reshape(-1, 3), image[band:-band, -band:].reshape(-1, 3),
    ])
    if len(samples_rgb) < 16:
        return None
    samples = rgb2lab(samples_rgb[:, ::-1].astype(np.float64).reshape(-1, 1, 3) / 255).reshape(-1, 3)
    median = _vector_median(samples)
    distance = deltaE_ciede2000(samples.reshape(-1, 1, 3), median.reshape(1, 1, 3)).reshape(-1)
    return median, float(np.mean(distance <= 2))


def _surface_crop(ctx: MetricContext, side: str, node: dict[str, Any], image: np.ndarray) -> np.ndarray:
    bbox = node["evidence"].get("surface_bbox", node["bbox"])
    x, y, width, height = bbox
    ctx.charge(side, node, "surface_core", width * height)
    return image[y:y + height, x:x + width]


def _border_mask(node: dict[str, Any]) -> tuple[np.ndarray, np.ndarray]:
    owner = node["bbox"]
    surface = node["evidence"].get("surface_bbox", owner)
    mask = np.zeros((owner[3], owner[2]), np.uint8)
    x = max(0, surface[0] - owner[0]); y = max(0, surface[1] - owner[1])
    width = min(surface[2], owner[2] - x); height = min(surface[3], owner[3] - y)
    if width > 0 and height > 0:
        mask[y:y + height, x:x + width] = 1
    eroded = cv2.erode(mask, np.ones((3, 3), np.uint8), iterations=1, borderType=cv2.BORDER_CONSTANT)
    contour = (mask > 0) & (eroded == 0)
    outside = (cv2.dilate(mask, np.ones((3, 3), np.uint8), iterations=2, borderType=cv2.BORDER_CONSTANT) > 0) & ~(mask > 0)
    return contour, outside


def _corner_radius(node: dict[str, Any]) -> float:
    mask = node["evidence"].get("surface_mask")
    if mask is None or not mask.any():
        return 0.0
    top = np.where(mask[0])[0]
    bottom = np.where(mask[-1])[0]
    left = np.where(mask[:, 0])[0]
    right = np.where(mask[:, -1])[0]
    insets = []
    if len(top): insets.extend([int(top.min()), int(mask.shape[1] - 1 - top.max())])
    if len(bottom): insets.extend([int(bottom.min()), int(mask.shape[1] - 1 - bottom.max())])
    if len(left): insets.extend([int(left.min()), int(mask.shape[0] - 1 - left.max())])
    if len(right): insets.extend([int(right.min()), int(mask.shape[0] - 1 - right.max())])
    return float(type7(insets, .5) or 0)


def _shadow_profile(image: np.ndarray, node: dict[str, Any], ctx: MetricContext, side: str) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    x, y, width, height = node["bbox"]
    pad = 8
    x0, y0, x1, y1 = max(0, x - pad), max(0, y - pad), min(image.shape[1], x + width + pad), min(image.shape[0], y + height + pad)
    crop = image[y0:y1, x0:x1]
    ctx.charge(side, node, "shadow_filter", crop.shape[0] * crop.shape[1])
    if crop.size < 16:
        return None
    linear = _linear_rgb(crop)
    lum = .2126 * linear[..., 0] + .7152 * linear[..., 1] + .0722 * linear[..., 2]
    lum = cv2.GaussianBlur(lum, (5, 5), 1, borderType=cv2.BORDER_REFLECT_101)
    background = type7(np.r_[lum[0], lum[-1], lum[:, 0], lum[:, -1]], .5)
    delta = np.maximum(0, float(background) - lum)
    cx, cy = x - x0 + (width - 1) / 2, y - y0 + (height - 1) / 2
    directions = ((1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1))
    samples = np.zeros((8, 8), np.float64)
    extents = np.zeros(8, np.float64)
    points: list[tuple[float, float, float]] = []
    for direction_index, (dx, dy) in enumerate(directions):
        for radius in range(1, 9):
            px = int(round(cx + dx * (width / 2 + radius)))
            py = int(round(cy + dy * (height / 2 + radius)))
            if 0 <= px < delta.shape[1] and 0 <= py < delta.shape[0]:
                samples[direction_index, radius - 1] = delta[py, px]
                if delta[py, px] >= .005:
                    extents[direction_index] = radius
                    points.append((px, py, float(delta[py, px])))
    if len(points) < 16:
        return None
    total = sum(point[2] for point in points)
    centroid = np.array([sum(point[0] * point[2] for point in points) / total - cx, sum(point[1] * point[2] for point in points) / total - cy])
    return samples, extents, centroid


def _geometry_metrics(ref: dict[str, Any], act: dict[str, Any]) -> dict[str, dict[str, Any]]:
    rb, ab = ref["bbox"], act["bbox"]
    return {
        "entity_position_delta_aligned_px": _metric(max(abs(rb[0] + rb[2] / 2 - ab[0] - ab[2] / 2), abs(rb[1] + rb[3] / 2 - ab[1] - ab[3] / 2)), "", "entity_bbox"),
        "entity_size_delta_aligned_px": _metric(max(abs(rb[2] - ab[2]), abs(rb[3] - ab[3])), "", "entity_bbox"),
    }


def analyze_styles(
    reference: np.ndarray, actual: np.ndarray, valid: np.ndarray,
    reference_result: dict[str, Any], actual_result: dict[str, Any], matched: dict[str, Any],
    algorithm_parameters: dict[str, Any], *, normalized_images: tuple[np.ndarray, np.ndarray] | None = None,
    color_metrics_available: bool = True, color_context: Any | None = None,
) -> dict[str, Any]:
    ref_by_id = {node["geometry_id"]: node for node in reference_result["nodes"]}
    act_by_id = {node["geometry_id"]: node for node in actual_result["nodes"]}
    ctx = MetricContext(reference, actual, valid, ref_by_id, act_by_id, algorithm_parameters)
    candidates: list[dict[str, Any]] = []
    matched_rows = {entity_id: (ref, act, confidence) for ref, act, entity_id, _, confidence in matched["matches"]}
    normalized_reference, normalized_actual = normalized_images or (reference, actual)

    def add(
        entity_id: str,
        role: str,
        subtype: str,
        bbox: tuple[int, int, int, int],
        values: dict[str, dict[str, Any]],
        confidence: float,
        style_alignment: dict[str, Any] | None = None,
    ) -> None:
        category, required = SUBTYPES[subtype]
        if set(values) != set(required):
            raise ValueError(f"required_metric_union_mismatch:{subtype}")
        if style_alignment is not None:
            summary = {
                key: style_alignment[key]
                for key in ("status", "reason", "shift", "score", "overlap_ratio", "resampling")
            }
            for name, measured in values.items():
                if name in LOCAL_ALIGNED_METRICS:
                    measured["parameters"]["local_alignment"] = summary
        candidates.append({
            "entity_id": entity_id, "role": role, "subtype": subtype,
            "category": category, "bbox": bbox, "metric_values": values,
            "match_confidence": confidence,
            **({"style_alignment": style_alignment} if style_alignment is not None else {}),
        })

    for entity_id, (ref, act, match_confidence) in sorted(matched_rows.items()):
        role, bbox = ref["role"], _bbox_union(ref["bbox"], act["bbox"])
        if role in {"container", "control", "text_line", "icon", "divider"}:
            style = build_local_style_evidence(
                ctx.crop("reference", ref, reference), ctx.crop("actual", act, actual),
                ref["mask"], act["mask"], ref["bbox"], act["bbox"],
            )
            if style["alignment"]["reason"] != "bbox_local_mask_identity":
                ctx.charge("reference", ref, "style_alignment")
                ctx.charge("actual", act, "style_alignment")
        else:
            style = None
        style_alignment = style["alignment"] if style is not None else None
        if role in {"container", "control", "icon", "divider"}:
            add(entity_id, role, "geometry.box", bbox, _geometry_metrics(ref, act), match_confidence)
        if role == "canvas":
            subtype = "surface.canvas"
        elif role in {"container", "control"}:
            subtype = "surface.solid"
        else:
            subtype = None
        if subtype:
            if role == "canvas":
                ctx.charge("reference", ref, "canvas_border", 2 * 8 * (reference.shape[0] + reference.shape[1]))
                ctx.charge("actual", act, "canvas_border", 2 * 8 * (actual.shape[0] + actual.shape[1]))
                ref_stats = _canvas_stats(reference) if color_metrics_available else None
                act_stats = _canvas_stats(actual) if color_metrics_available else None
                norm_ref_stats = _canvas_stats(normalized_reference) if normalized_images is not None and color_metrics_available else None
                norm_act_stats = _canvas_stats(normalized_actual) if normalized_images is not None and color_metrics_available else None
            else:
                ref_stats = _surface_stats(_surface_crop(ctx, "reference", ref, reference)) if color_metrics_available else None
                act_stats = _surface_stats(_surface_crop(ctx, "actual", act, actual)) if color_metrics_available else None
                norm_ref_stats = _surface_stats(_surface_crop(ctx, "reference", ref, normalized_reference)) if normalized_images is not None and color_metrics_available else None
                norm_act_stats = _surface_stats(_surface_crop(ctx, "actual", act, normalized_actual)) if normalized_images is not None and color_metrics_available else None
            color_metric = _metric(_delta(ref_stats[0], act_stats[0]) if ref_stats and act_stats else None, "minimum_core_samples_not_met", "flat_core", algorithm_parameters["flat_core"])
            _normalized(color_metric, _delta(norm_ref_stats[0], norm_act_stats[0]) if norm_ref_stats and norm_act_stats else None, color_context)
            values = {
                "surface_core_color_delta_e00": color_metric,
                "surface_coverage_ratio_delta": _metric(abs(ref_stats[1] - act_stats[1]) if ref_stats and act_stats else None, "minimum_core_samples_not_met", "flat_core", algorithm_parameters["flat_core"]),
            }
            add(entity_id, role, subtype, bbox, values, match_confidence, style_alignment)
        if role == "text_line":
            ref_crop, act_crop = ctx.crop("reference", ref, reference), ctx.crop("actual", act, actual)
            ref_endpoint = _text_endpoint(ref_crop, ref["mask"], algorithm_parameters) if color_metrics_available else None
            act_endpoint = _text_endpoint(act_crop, act["mask"], algorithm_parameters) if color_metrics_available else None
            norm_ref_endpoint = _text_endpoint(ctx.crop("reference", ref, normalized_reference), ref["mask"], algorithm_parameters) if normalized_images is not None and color_metrics_available else None
            norm_act_endpoint = _text_endpoint(ctx.crop("actual", act, normalized_actual), act["mask"], algorithm_parameters) if normalized_images is not None and color_metrics_available else None
            ref_bottoms = [item[1] + item[3] for item in ref["evidence"]["glyph_bboxes"]]
            act_bottoms = [item[1] + item[3] for item in act["evidence"]["glyph_bboxes"]]
            text_visual_height_delta = abs(ref["bbox"][3] - act["bbox"][3])
            font_size_equivalent = text_visual_height_delta <= TEXT_SIZE_PARAMETERS["equivalence_max_aligned_px"]
            ref_weight = _glyph_weight_stats(ref["mask"], algorithm_parameters["glyph_weight"], ctx, "reference", ref) if font_size_equivalent else None
            act_weight = _glyph_weight_stats(act["mask"], algorithm_parameters["glyph_weight"], ctx, "actual", act) if font_size_equivalent else None
            weight_reason = "glyph_weight_samples_unavailable" if font_size_equivalent else "font_size_not_equivalent"
            weight_parameters = {**algorithm_parameters["glyph_weight"], "font_size_prerequisite": TEXT_SIZE_PARAMETERS}
            text_color = _metric(_delta(ref_endpoint, act_endpoint) if ref_endpoint is not None and act_endpoint is not None else None, "foreground_endpoint_unavailable", "glyph_group", {"color_clustering": algorithm_parameters["color_clustering"], "aa_endpoint": algorithm_parameters["aa_endpoint"]})
            _normalized(text_color, _delta(norm_ref_endpoint, norm_act_endpoint) if norm_ref_endpoint is not None and norm_act_endpoint is not None else None, color_context)
            values = {
                "text_line_anchor_delta_aligned_px": _metric(max(abs(ref["anchor"][0] - act["anchor"][0]), abs(ref["anchor"][1] - act["anchor"][1])), "", "glyph_group"),
                "text_line_box_size_delta_aligned_px": _metric(max(abs(ref["bbox"][2] - act["bbox"][2]), abs(ref["bbox"][3] - act["bbox"][3])), "", "glyph_group"),
                "text_baseline_delta_aligned_px": _metric(abs((type7(ref_bottoms, .5) or 0) - (type7(act_bottoms, .5) or 0)), "", "glyph_group"),
                "text_visual_height_delta_aligned_px": _metric(text_visual_height_delta, "", "glyph_group", TEXT_SIZE_PARAMETERS),
                "text_foreground_color_delta_e00": text_color,
                "glyph_edge_distance_aligned_px": _metric(_chamfer(style["reference_mask"], style["actual_mask"], ctx, ref, act, "glyph"), "glyph_edge_unavailable", "glyph_group", algorithm_parameters["distance_metrics"]),
                "glyph_ink_coverage_ratio_delta": _metric(abs(ref_weight[0] - act_weight[0]) if ref_weight and act_weight else None, weight_reason, "glyph_group", weight_parameters),
                "glyph_stroke_width_delta_aligned_px": _metric(abs(ref_weight[1] - act_weight[1]) if ref_weight and act_weight else None, weight_reason, "glyph_group", weight_parameters),
            }
            add(entity_id, role, "typography.line", bbox, values, match_confidence, style_alignment)
        if role in {"container", "control"} and ("surface_bbox" in ref["evidence"] or "surface_bbox" in act["evidence"]):
            ref_contour, ref_ring = _border_mask(ref); act_contour, act_ring = _border_mask(act)
            ref_crop, act_crop = ctx.crop("reference", ref, reference), ctx.crop("actual", act, actual)
            ref_color = _vector_median(_lab(ref_crop)[ref_ring]) if color_metrics_available and int(ref_ring.sum()) >= 16 else None
            act_color = _vector_median(_lab(act_crop)[act_ring]) if color_metrics_available and int(act_ring.sum()) >= 16 else None
            norm_ref_color = _vector_median(_lab(ctx.crop("reference", ref, normalized_reference))[ref_ring]) if normalized_images is not None and color_metrics_available and int(ref_ring.sum()) >= 16 else None
            norm_act_color = _vector_median(_lab(ctx.crop("actual", act, normalized_actual))[act_ring]) if normalized_images is not None and color_metrics_available and int(act_ring.sum()) >= 16 else None
            border_color = _metric(_delta(ref_color, act_color) if ref_color is not None and act_color is not None else None, "border_core_unavailable", "inside_ring", algorithm_parameters["border_rings"])
            _normalized(border_color, _delta(norm_ref_color, norm_act_color) if norm_ref_color is not None and norm_act_color is not None else None, color_context)
            values = {
                "border_edge_distance_aligned_px": _metric(_chamfer(
                    slice_bounds(ref_contour, style_alignment["reference_bounds"]),
                    slice_bounds(act_contour, style_alignment["actual_bounds"]),
                    ctx, ref, act, "border",
                ), "border_edge_unavailable", "border_ring", algorithm_parameters["border_rings"]),
                "radius_edge_distance_aligned_px": _metric(abs(_corner_radius(ref) - _corner_radius(act)), "", "corner_ring", algorithm_parameters["border_rings"]),
                "border_core_color_delta_e00": border_color,
            }
            add(entity_id, role, "border.outline", bbox, values, match_confidence, style_alignment)
            ref_shadow = _shadow_profile(reference, ref, ctx, "reference"); act_shadow = _shadow_profile(actual, act, ctx, "actual")
            if ref_shadow is not None or act_shadow is not None:
                values = {
                    "shadow_offset_delta_aligned_px": _metric(float(np.max(np.abs(ref_shadow[2] - act_shadow[2]))) if ref_shadow and act_shadow else None, "shadow_samples_unavailable", "owner_halo", algorithm_parameters["shadow"]),
                    "shadow_extent_delta_aligned_px": _metric(float(np.max(np.abs(ref_shadow[1] - act_shadow[1]))) if ref_shadow and act_shadow else None, "shadow_samples_unavailable", "owner_halo", algorithm_parameters["shadow"]),
                    "shadow_opacity_profile_rmse": _metric(float(np.sqrt(np.mean((ref_shadow[0] - act_shadow[0]) ** 2))) if ref_shadow and act_shadow else None, "shadow_samples_unavailable", "owner_halo", algorithm_parameters["shadow"]),
                }
                for value in values.values():
                    if ref_shadow and act_shadow:
                        value["shadow_profile"] = {"reference_samples": ref_shadow[0].tolist(), "actual_samples": act_shadow[0].tolist(), "reference_extents": ref_shadow[1].tolist(), "actual_extents": act_shadow[1].tolist()}
                add(entity_id, role, "shadow.outer", bbox, values, match_confidence, style_alignment)
        if role == "divider":
            ref_crop, act_crop = ctx.crop("reference", ref, reference), ctx.crop("actual", act, actual)
            ref_color = _vector_median(_lab(ref_crop)[ref["mask"]]) if color_metrics_available else None
            act_color = _vector_median(_lab(act_crop)[act["mask"]]) if color_metrics_available else None
            norm_ref_color = _vector_median(_lab(ctx.crop("reference", ref, normalized_reference))[ref["mask"]]) if normalized_images is not None and color_metrics_available else None
            norm_act_color = _vector_median(_lab(ctx.crop("actual", act, normalized_actual))[act["mask"]]) if normalized_images is not None and color_metrics_available else None
            divider_color = _metric(_delta(ref_color, act_color) if ref_color is not None and act_color is not None else None, "divider_color_unavailable", "divider_mask", algorithm_parameters["border_rings"])
            _normalized(divider_color, _delta(norm_ref_color, norm_act_color) if norm_ref_color is not None and norm_act_color is not None else None, color_context)
            values = {
                "border_edge_distance_aligned_px": _metric(_chamfer(style["reference_mask"], style["actual_mask"], ctx, ref, act, "divider"), "divider_edge_unavailable", "divider_mask", algorithm_parameters["distance_metrics"]),
                "border_core_color_delta_e00": divider_color,
            }
            add(entity_id, role, "border.divider", bbox, values, match_confidence, style_alignment)
        if role == "icon":
            ref_crop, act_crop = ctx.crop("reference", ref, reference), ctx.crop("actual", act, actual)
            ref_color = _vector_median(_lab(ref_crop)[ref["mask"]]) if color_metrics_available else None
            act_color = _vector_median(_lab(act_crop)[act["mask"]]) if color_metrics_available else None
            norm_ref_color = _vector_median(_lab(ctx.crop("reference", ref, normalized_reference))[ref["mask"]]) if normalized_images is not None and color_metrics_available else None
            norm_act_color = _vector_median(_lab(ctx.crop("actual", act, normalized_actual))[act["mask"]]) if normalized_images is not None and color_metrics_available else None
            icon_color = _metric(_delta(ref_color, act_color) if ref_color is not None and act_color is not None else None, "icon_color_unavailable", "icon_mask")
            _normalized(icon_color, _delta(norm_ref_color, norm_act_color) if norm_ref_color is not None and norm_act_color is not None else None, color_context)
            values = {
                "icon_edge_distance_aligned_px": _metric(_chamfer(style["reference_mask"], style["actual_mask"], ctx, ref, act, "icon"), "icon_edge_unavailable", "icon_mask", algorithm_parameters["distance_metrics"]),
                "icon_core_color_delta_e00": icon_color,
            }
            add(entity_id, role, "icon.vector_like", bbox, values, match_confidence, style_alignment)

    # Spacing is uniquely owned by the later eligible matched sibling.
    eligible = [item for item in matched["matches"] if item[0]["role"] in {"container", "control", "icon", "divider"}]
    buckets: dict[tuple[str | None, str], list[tuple[Any, ...]]] = {}
    for item in eligible:
        buckets.setdefault((item[0].get("semantic_parent_geometry_id"), item[0]["role"]), []).append(item)
    for items in buckets.values():
        items.sort(key=lambda item: (item[0]["bbox"][1], item[0]["bbox"][0], item[0]["bbox"][2], item[0]["bbox"][3], item[0]["geometry_id"]))
        for previous, current in zip(items, items[1:]):
            ref_gap = max(current[0]["bbox"][0] - (previous[0]["bbox"][0] + previous[0]["bbox"][2]), current[0]["bbox"][1] - (previous[0]["bbox"][1] + previous[0]["bbox"][3]))
            act_gap = max(current[1]["bbox"][0] - (previous[1]["bbox"][0] + previous[1]["bbox"][2]), current[1]["bbox"][1] - (previous[1]["bbox"][1] + previous[1]["bbox"][3]))
            add(current[2], current[0]["role"], "geometry.spacing", _bbox_union(current[0]["bbox"], current[1]["bbox"]), {"entity_spacing_delta_aligned_px": _metric(abs(ref_gap - act_gap), "", "matched_sibling_pair")}, min(previous[4], current[4]))

    return {
        "atom_candidates": candidates,
        "performance": {
            "valid_pixel_count_p": int(valid.sum()) * 2,
            "charged_local_pixel_visits": ctx.charged_local_pixel_visits,
            "charged_ratio": ctx.charged_local_pixel_visits / max(int(valid.sum()) * 2, 1),
            "cache_hits": ctx.cache_hits, "cache_misses": ctx.cache_misses,
            "entity_count_e": matched["entity_count_e"], "candidate_pairs_k": matched["candidate_pairs_k"],
            "candidate_limit": 32 * matched["entity_count_e"],
        },
    }
