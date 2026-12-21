#!/usr/bin/env python3
"""Role-free, bbox-local primitives for ui-atomic-v1.3.1."""

from __future__ import annotations

import math
from bisect import insort
from typing import Any

import cv2
import numpy as np


KIND_ORDER = {"closed_contour": 0, "flat_surface": 1, "glyph_group": 2, "raw_edge": 3}

_RGB_TO_XYZ = np.array([
    [0.412453, 0.357580, 0.180423],
    [0.212671, 0.715160, 0.072169],
    [0.019334, 0.119193, 0.950227],
], dtype=np.float64)
_XYZ_D65 = np.array([0.95047, 1.0, 1.08883], dtype=np.float64)
_SRGB = np.arange(256, dtype=np.float64) / 255
_LINEAR_SRGB = np.where(_SRGB <= .04045, _SRGB / 12.92, ((_SRGB + .055) / 1.055) ** 2.4)
_LINEAR_R_LUT = .2126 * _LINEAR_SRGB
_LINEAR_G_LUT = .7152 * _LINEAR_SRGB
_LINEAR_B_LUT = .0722 * _LINEAR_SRGB


def _linear_rgb_to_lab64(arr: np.ndarray) -> np.ndarray:
    arr = arr @ _RGB_TO_XYZ.T
    arr = arr / _XYZ_D65
    mask = arr > 0.008856
    arr[mask] = np.cbrt(arr[mask])
    arr[~mask] = 7.787 * arr[~mask] + 16.0 / 116.0
    x, y, z = arr[..., 0], arr[..., 1], arr[..., 2]
    out = np.empty(arr.shape, dtype=np.float64)
    out[..., 0] = (116.0 * y) - 16.0
    out[..., 1] = 500.0 * (x - y)
    out[..., 2] = 200.0 * (y - z)
    return out


def linear_rgb_from_bgr(bgr: np.ndarray) -> np.ndarray:
    """Convert uint8 BGR pixels to linear sRGB using the exact 256-entry LUT."""
    if bgr.dtype == np.uint8 and bgr.ndim == 3 and bgr.shape[2] == 3:
        return _LINEAR_SRGB[bgr[..., ::-1]]
    rgb = bgr[..., ::-1].astype(np.float64) / 255
    return np.where(rgb <= .04045, rgb / 12.92, ((rgb + .055) / 1.055) ** 2.4)


def bgr_to_lab(image: np.ndarray) -> np.ndarray:
    """Convert uint8 BGR crops to CIE-LAB; fall back for non-uint8 inputs."""
    if image.dtype == np.uint8 and image.ndim >= 2 and image.shape[-1] == 3:
        return _linear_rgb_to_lab64(_LINEAR_SRGB[image[..., ::-1]])
    return rgb2lab(image[..., ::-1].astype(np.float64) / 255)


def rgb2lab(rgb: np.ndarray) -> np.ndarray:
    """Vectorized sRGB-to-CIE-LAB conversion matching skimage's formula."""
    arr = np.asarray(rgb)
    if arr.ndim < 2 or arr.shape[-1] != 3:
        raise ValueError(f"the input array must have size 3 along `channel_axis`, got {arr.shape}")
    dtype = np.float32 if arr.dtype == np.float32 else np.float64
    if np.issubdtype(arr.dtype, np.integer):
        arr = arr.astype(dtype) / np.iinfo(arr.dtype).max
    else:
        arr = arr.astype(dtype, copy=True)
    mask = arr > 0.04045
    arr[mask] = np.power((arr[mask] + 0.055) / 1.055, 2.4)
    arr[~mask] /= 12.92
    arr = arr @ _RGB_TO_XYZ.T.astype(dtype)
    arr = arr / _XYZ_D65.astype(dtype)
    mask = arr > 0.008856
    arr[mask] = np.cbrt(arr[mask])
    arr[~mask] = 7.787 * arr[~mask] + 16.0 / 116.0
    x, y, z = arr[..., 0], arr[..., 1], arr[..., 2]
    out = np.empty(arr.shape, dtype=dtype)
    out[..., 0] = (116.0 * y) - 16.0
    out[..., 1] = 500.0 * (x - y)
    out[..., 2] = 200.0 * (y - z)
    return out


def delta_e_ciede2000(lab1: np.ndarray, lab2: np.ndarray) -> np.ndarray:
    """Vectorized CIEDE2000 color difference matching skimage's formula."""
    first = np.asarray(lab1)
    second = np.asarray(lab2)
    dtype = np.float32 if first.dtype == np.float32 and second.dtype == np.float32 else np.float64
    first = first.astype(dtype, copy=False)
    second = second.astype(dtype, copy=False)
    first_unrolled = first.ndim == 1
    second_unrolled = second.ndim == 1
    if first_unrolled:
        first = first[None, :]
    if second_unrolled:
        second = second[None, :]
    L1, a1, b1 = first[..., 0], first[..., 1], first[..., 2]
    L2, a2, b2 = second[..., 0], second[..., 1], second[..., 2]
    Cbar = 0.5 * (np.hypot(a1, b1) + np.hypot(a2, b2))
    c7 = Cbar ** 7
    G = 0.5 * (1 - np.sqrt(c7 / (c7 + 25 ** 7)))
    scale = 1 + G
    C1, h1 = np.hypot(a1 * scale, b1), np.arctan2(b1, a1 * scale)
    h1 = h1 + np.where(h1 < 0.0, 2 * np.pi, 0)
    C2, h2 = np.hypot(a2 * scale, b2), np.arctan2(b2, a2 * scale)
    h2 = h2 + np.where(h2 < 0.0, 2 * np.pi, 0)
    Lbar = 0.5 * (L1 + L2)
    tmp = (Lbar - 50) ** 2
    SL = 1 + 0.015 * tmp / np.sqrt(20 + tmp)
    L_term = (L2 - L1) / SL
    Cbar = 0.5 * (C1 + C2)
    SC = 1 + 0.045 * Cbar
    C_term = (C2 - C1) / SC
    h_diff = h2 - h1
    h_sum = h1 + h2
    CC = C1 * C2
    dH = h_diff.copy()
    dH[h_diff > np.pi] -= 2 * np.pi
    dH[h_diff < -np.pi] += 2 * np.pi
    dH[CC == 0.0] = 0.0
    dH_term = 2 * np.sqrt(CC) * np.sin(dH / 2)
    Hbar = h_sum.copy()
    mask = np.logical_and(CC != 0.0, np.abs(h_diff) > np.pi)
    Hbar[mask * (h_sum < 2 * np.pi)] += 2 * np.pi
    Hbar[mask * (h_sum >= 2 * np.pi)] -= 2 * np.pi
    Hbar[CC == 0.0] *= 2
    Hbar *= 0.5
    T = (
        1
        - 0.17 * np.cos(Hbar - np.deg2rad(30))
        + 0.24 * np.cos(2 * Hbar)
        + 0.32 * np.cos(3 * Hbar + np.deg2rad(6))
        - 0.20 * np.cos(4 * Hbar - np.deg2rad(63))
    )
    SH = 1 + 0.015 * Cbar * T
    H_term = dH_term / SH
    c7 = Cbar ** 7
    Rc = 2 * np.sqrt(c7 / (c7 + 25 ** 7))
    dtheta = np.deg2rad(30) * np.exp(-(((np.rad2deg(Hbar) - 275) / 25) ** 2))
    R_term = -np.sin(2 * dtheta) * Rc * C_term * H_term
    dE2 = L_term ** 2
    dE2 += C_term ** 2
    dE2 += H_term ** 2
    dE2 += R_term
    ans = np.sqrt(np.maximum(dE2, 0))
    if first_unrolled and second_unrolled:
        ans = ans[0]
    return ans


def sobel_magnitude(image: np.ndarray) -> np.ndarray:
    """Renderer-neutral edge signal shared by scale and alignment checks."""
    if image.dtype == np.uint8 and image.ndim == 3 and image.shape[2] == 3:
        luminance = (
            _LINEAR_R_LUT[image[..., 2]]
            + _LINEAR_G_LUT[image[..., 1]]
            + _LINEAR_B_LUT[image[..., 0]]
        )
    else:
        rgb = image[..., ::-1].astype(np.float64) / 255
        linear = np.where(rgb <= .04045, rgb / 12.92, ((rgb + .055) / 1.055) ** 2.4)
        luminance = .2126 * linear[..., 0] + .7152 * linear[..., 1] + .0722 * linear[..., 2]
    kernel = np.array([[-1, 0, 1], [-2, 0, 2], [-1, 0, 1]], np.float64) / 8
    x = cv2.filter2D(luminance, cv2.CV_64F, kernel, borderType=cv2.BORDER_REFLECT_101)
    y = cv2.filter2D(luminance, cv2.CV_64F, kernel.T, borderType=cv2.BORDER_REFLECT_101)
    magnitude = np.minimum(np.sqrt(x * x + y * y) / np.sqrt(2), 1)
    magnitude[magnitude < np.finfo(np.float64).eps * 32] = 0
    return magnitude


def type7(values: np.ndarray | list[float], q: float) -> float | None:
    finite = np.asarray(values, dtype=np.float64).reshape(-1)
    if finite.size == 0:
        return None
    if not np.isfinite(finite).all():
        raise ValueError("nonfinite_sample")
    ordered = np.sort(finite)
    if ordered.size == 1:
        return float(ordered[0])
    h = (ordered.size - 1) * q
    j = int(math.floor(h))
    g = h - j
    return float((1 - g) * ordered[j] + g * ordered[min(j + 1, ordered.size - 1)])


def bbox_from_mask(mask: np.ndarray) -> tuple[int, int, int, int] | None:
    ys, xs = np.where(mask)
    if not len(xs):
        return None
    x0, x1, y0, y1 = int(xs.min()), int(xs.max()) + 1, int(ys.min()), int(ys.max()) + 1
    return x0, y0, x1 - x0, y1 - y0


def bbox_area(bbox: tuple[int, int, int, int]) -> int:
    return bbox[2] * bbox[3]


def bbox_iou(first: tuple[int, int, int, int], second: tuple[int, int, int, int]) -> float:
    ax, ay, aw, ah = first
    bx, by, bw, bh = second
    intersection = max(0, min(ax + aw, bx + bw) - max(ax, bx)) * max(0, min(ay + ah, by + bh) - max(ay, by))
    union = aw * ah + bw * bh - intersection
    return intersection / union if union else 0.0


def contains_anchor(parent: tuple[int, int, int, int], anchor: tuple[float, float]) -> bool:
    x, y, width, height = parent
    return x <= anchor[0] < x + width and y <= anchor[1] < y + height


def crop_mask(mask: np.ndarray, bbox: tuple[int, int, int, int]) -> np.ndarray:
    x, y, width, height = bbox
    return np.ascontiguousarray(mask[y:y + height, x:x + width].astype(bool))


def _proposal(kind: str, bbox: tuple[int, int, int, int], local_mask: np.ndarray, **evidence: Any) -> dict[str, Any]:
    ys, xs = np.where(local_mask)
    if not len(xs) or bbox[2] <= 0 or bbox[3] <= 0:
        raise ValueError("empty_primitive_proposal")
    anchor = (float(bbox[0] + np.mean(xs + .5)), float(bbox[1] + np.mean(ys + .5)))
    return {"kind": kind, "bbox": bbox, "mask": local_mask, "anchor": anchor, "evidence": evidence}


def _component_records(mask: np.ndarray, minimum: int = 2) -> list[dict[str, Any]]:
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), 8)
    records = []
    for index in range(1, count):
        x, y, width, height, area = map(int, stats[index])
        if area < minimum or width <= 0 or height <= 0:
            continue
        records.append({
            "bbox": (x, y, width, height), "area": area,
            "mask": labels[y:y + height, x:x + width] == index,
        })
    return sorted(records, key=lambda item: (item["bbox"][1], item["bbox"][0], item["bbox"][2], item["bbox"][3]))


def _flat_surfaces(image: np.ndarray, valid: np.ndarray) -> list[dict[str, Any]]:
    height, width = valid.shape
    pixels = height * width
    quantized = image // 8
    packed = quantized[..., 0].astype(np.int32) * 1024 + quantized[..., 1].astype(np.int32) * 32 + quantized[..., 2]
    values, counts = np.unique(packed[valid], return_counts=True)
    proposals: list[dict[str, Any]] = []
    order = np.argsort(counts)[-12:]
    for value, count in zip(values[order], counts[order]):
        if int(count) < 64:
            continue
        mask = (packed == value) & valid
        for record in _component_records(mask, minimum=64):
            bbox, area = record["bbox"], record["area"]
            box_area = bbox_area(bbox)
            box_width, box_height = bbox[2:]
            compact_component = (
                16 <= box_width <= 240
                and 12 <= box_height <= 80
                and max(box_width / box_height, box_height / box_width) <= 8
            )
            if not ((.004 * pixels <= box_area <= .92 * pixels) or compact_component):
                continue
            if area / box_area < .55:
                continue
            proposals.append(_proposal("flat_surface", bbox, record["mask"], flat_area=area, flat_ratio=area / box_area))
    return proposals


def _edge_and_contours(image: np.ndarray, valid: np.ndarray) -> tuple[np.ndarray, list[dict[str, Any]]]:
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    edge = (cv2.Canny(gray, 20, 60, L2gradient=True) > 0) & valid
    contours, _ = cv2.findContours(edge.astype(np.uint8), cv2.RETR_TREE, cv2.CHAIN_APPROX_NONE)
    pixels = valid.size
    records: list[dict[str, Any]] = []
    for contour in contours:
        x, y, width, height = cv2.boundingRect(contour)
        if width <= 0 or height <= 0:
            continue
        area = float(abs(cv2.contourArea(contour)))
        if area < 2:
            continue
        local = np.zeros((height, width), np.uint8)
        shifted = contour - np.array([[[x, y]]], dtype=contour.dtype)
        cv2.drawContours(local, [shifted], -1, 1, 1)
        perimeter = max(2 * (width + height) - 4, 1)
        records.append(_proposal(
            "closed_contour", (x, y, width, height), local > 0,
            contour_area=area, closed_coverage=min(1.0, float((local > 0).sum()) / perimeter),
            image_area_ratio=width * height / pixels,
        ))
    return edge, records


def _local_contrast_components(image: np.ndarray, valid: np.ndarray) -> list[dict[str, Any]]:
    background = cv2.medianBlur(image, 15)
    difference = np.max(np.abs(image.astype(np.int16) - background.astype(np.int16)), axis=2)
    return _component_records((difference > 12) & valid, minimum=2)


def _split_wide_glyph_blobs(components: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Decompose renderer-connected text runs using local projection valleys."""
    results: list[dict[str, Any]] = []
    for component in components:
        x, y, width, height = component["bbox"]
        if height < 8 or width / max(height, 1) < 1.8:
            results.append(component)
            continue
        mask = component["mask"]
        # A border spanning all four sides is structural evidence, not a text run.
        if min(mask[0].mean(), mask[-1].mean(), mask[:, 0].mean(), mask[:, -1].mean()) >= .7:
            results.append(component)
            continue
        count = max(2, int(round(width / max(.9 * height, 1))))
        if count > 8:
            results.append(component)
            continue
        projection = component["mask"].sum(axis=0)
        cuts = []
        for index in range(1, count):
            target = index * width / count
            radius = max(2, height // 4)
            left, right = max(2, int(target - radius)), min(width - 2, int(target + radius) + 1)
            if left >= right:
                continue
            cut = min(range(left, right), key=lambda column: (int(projection[column]), abs(column - target), column))
            cuts.append(cut)
        bounds = [0, *sorted(set(cuts)), width]
        pieces = []
        for left, right in zip(bounds, bounds[1:]):
            local = component["mask"][:, left:right]
            tight = bbox_from_mask(local)
            if tight is None or int(local.sum()) < 2:
                continue
            tx, ty, tw, th = tight
            bbox = (x + left + tx, y + ty, tw, th)
            pieces.append({"bbox": bbox, "area": int(local[ty:ty + th, tx:tx + tw].sum()), "mask": np.ascontiguousarray(local[ty:ty + th, tx:tx + tw])})
        results.extend(pieces if len(pieces) >= 2 else [component])
    return sorted(results, key=lambda item: (item["bbox"][1], item["bbox"][0], item["bbox"][2], item["bbox"][3]))


def _group_text(components: list[dict[str, Any]], image_area: int) -> tuple[list[dict[str, Any]], set[int]]:
    eligible: list[tuple[int, dict[str, Any]]] = []
    for index, component in enumerate(components):
        x, y, width, height = component["bbox"]
        if 4 <= height <= 64 and 2 <= width <= 64 and width * height <= .025 * image_area and width / max(height, 1) < 8:
            eligible.append((index, component))
    eligible.sort(key=lambda item: (item[1]["bbox"][1] + item[1]["bbox"][3], item[1]["bbox"][0], item[1]["bbox"][2], item[1]["bbox"][3]))
    lines: list[list[tuple[int, dict[str, Any]]]] = []
    # Bottoms arrive in sorted order. Once a baseline is more than 16 px
    # behind, even the tallest eligible glyph (64 px) cannot reopen its line.
    active: dict[int, tuple[float, float, tuple[int, int, int, int]]] = {}
    heights: list[list[int]] = []
    for item in eligible:
        _, component = item
        x, y, width, height = component["bbox"]
        best: tuple[float, int] | None = None
        for line_index, (median_height, baseline, last) in list(active.items()):
            if y + height - baseline > 16:
                del active[line_index]
                continue
            overlap = max(0, min(last[1] + last[3], y + height) - max(last[1], y)) / max(min(last[3], height), 1)
            gap = max(0, max(x, last[0]) - min(x + width, last[0] + last[2]))
            if abs(y + height - baseline) <= max(2, .25 * median_height) and overlap >= .5 and gap <= max(4, 1.5 * median_height):
                cost = .5 * abs(y + height - baseline) / max(2, .25 * median_height) + .3 * (1 - overlap) + .2 * gap / max(4, 1.5 * median_height)
                candidate = (cost, line_index)
                if best is None or candidate < best:
                    best = candidate
        if best is None:
            line_index = len(lines)
            lines.append([])
            heights.append([])
            last = component["bbox"]
        else:
            line_index = best[1]
            last = active[line_index][2]
            if x > last[0]:  # Preserve the first glyph at a tied rightmost x.
                last = component["bbox"]
        line = lines[line_index]
        line.append(item)
        ordered = heights[line_index]
        insort(ordered, height)
        # Type-7 at .5 is the mean of the two middle order statistics.
        lo, hi = (len(line) - 1) // 2, len(line) // 2
        left, right = line[lo][1]["bbox"], line[hi][1]["bbox"]
        active[line_index] = (
            (ordered[lo] + ordered[hi]) / 2,
            (left[1] + left[3] + right[1] + right[3]) / 2,
            last,
        )
    proposals: list[dict[str, Any]] = []
    used: set[int] = set()
    for line in lines:
        if len(line) < 2:
            continue
        x0 = min(part[1]["bbox"][0] for part in line)
        y0 = min(part[1]["bbox"][1] for part in line)
        x1 = max(part[1]["bbox"][0] + part[1]["bbox"][2] for part in line)
        y1 = max(part[1]["bbox"][1] + part[1]["bbox"][3] for part in line)
        bbox = (x0, y0, x1 - x0, y1 - y0)
        local = np.zeros((bbox[3], bbox[2]), bool)
        glyphs = []
        for index, part in line:
            px, py, pw, ph = part["bbox"]
            local[py - y0:py - y0 + ph, px - x0:px - x0 + pw] |= part["mask"]
            glyphs.append(part["bbox"])
            used.add(index)
        proposals.append(_proposal("glyph_group", bbox, local, glyph_bboxes=glyphs))
    return proposals, used


def extract_primitives(image: np.ndarray, valid: np.ndarray) -> dict[str, Any]:
    if image.shape[:2] != valid.shape:
        raise ValueError("primitive_input_shape_mismatch")
    height, width = valid.shape
    edge, contours = _edge_and_contours(image, valid)
    flat = _flat_surfaces(image, valid)
    components = _split_wide_glyph_blobs(_local_contrast_components(image, valid))
    text, text_component_indices = _group_text(components, valid.size)

    divider: list[dict[str, Any]] = []
    icons: list[dict[str, Any]] = []
    for index, component in enumerate(components):
        x, y, box_width, box_height = component["bbox"]
        long_side, short_side = max(box_width, box_height), min(box_width, box_height)
        if short_side <= 3 and long_side / max(short_side, 1) >= 16:
            divider.append(_proposal("raw_edge", component["bbox"], component["mask"], component_area=component["area"]))
        elif index not in text_component_indices and 10 <= box_width <= 64 and 10 <= box_height <= 64 and box_width * box_height <= .025 * valid.size:
            fill = component["area"] / (box_width * box_height)
            if fill >= .12 and max(box_width / box_height, box_height / box_width) <= 1.8:
                related = [surface for surface in flat if bbox_iou(component["bbox"], surface["bbox"]) >= .60 and max(surface["bbox"][2:]) <= 64]
                if related:
                    core = min(related, key=lambda surface: bbox_area(surface["bbox"]))
                    icons.append(_proposal("closed_contour", core["bbox"], core["mask"], component_area=int(core["mask"].sum()), icon_candidate=True, closed_coverage=1.0))
                else:
                    icons.append(_proposal("closed_contour", component["bbox"], component["mask"], component_area=component["area"], icon_candidate=True, closed_coverage=1.0))

    # Keep one stable outer geometry per large contour family. Flat proposals
    # overlapping it become attached surface evidence, not duplicate nodes.
    large = [item for item in contours if item["evidence"]["image_area_ratio"] >= .04]
    large.sort(key=lambda item: (-bbox_area(item["bbox"]), item["bbox"]))
    selected_large: list[dict[str, Any]] = []
    for item in large:
        if any(bbox_iou(item["bbox"], kept["bbox"]) >= .80 for kept in selected_large):
            continue
        related = [surface for surface in flat if bbox_iou(item["bbox"], surface["bbox"]) >= .65]
        if related:
            best = max(related, key=lambda surface: surface["evidence"]["flat_area"])
            item["evidence"]["surface_bbox"] = best["bbox"]
            item["evidence"]["surface_mask"] = best["mask"]
        selected_large.append(item)
    compact_contours = []
    for item in contours:
        if any(bbox_iou(item["bbox"], icon["bbox"]) >= .80 for icon in icons):
            continue
        box_width, box_height = item["bbox"][2:]
        box_area = max(box_width * box_height, 1)
        compact = (
            16 <= box_width <= 240
            and 12 <= box_height <= 80
            and max(box_width / box_height, box_height / box_width) <= 8
            and item["evidence"]["contour_area"] / box_area >= .45
            and item["evidence"]["closed_coverage"] >= .55
        )
        if compact and not any(bbox_iou(item["bbox"], kept["bbox"]) >= .80 for kept in [*selected_large, *compact_contours]):
            related = [surface for surface in flat if bbox_iou(item["bbox"], surface["bbox"]) >= .65]
            if related:
                best = max(related, key=lambda surface: surface["evidence"]["flat_area"])
                item["evidence"]["surface_bbox"] = best["bbox"]
                item["evidence"]["surface_mask"] = best["mask"]
            compact_contours.append(item)
    structural_contours = [*selected_large, *compact_contours]
    standalone_flat = [item for item in flat if not any(bbox_iou(item["bbox"], contour["bbox"]) >= .65 for contour in structural_contours)]
    def is_container_boundary(item: dict[str, Any]) -> bool:
        x, y, box_width, box_height = item["bbox"]
        for container in structural_contours:
            cx, cy, cw, ch = container["bbox"]
            if box_width >= .70 * cw and box_height <= 3 and (abs(y - cy) <= 8 or abs(y - (cy + ch - 1)) <= 8):
                return True
            if box_height >= .70 * ch and box_width <= 3 and (abs(x - cx) <= 8 or abs(x - (cx + cw - 1)) <= 8):
                return True
        return False
    divider = [item for item in divider if not is_container_boundary(item)]
    standalone_flat = [item for item in standalone_flat if not is_container_boundary(item)]
    def is_corner_artifact(item: dict[str, Any]) -> bool:
        x, y, box_width, box_height = item["bbox"]
        for container in selected_large:
            cx, cy, cw, ch = container["bbox"]
            near_x = abs(x - cx) <= 8 or abs(x + box_width - (cx + cw)) <= 8
            near_y = abs(y - cy) <= 8 or abs(y + box_height - (cy + ch)) <= 8
            if near_x and near_y:
                return True
        return False
    icons = [item for item in icons if not is_corner_artifact(item)]
    proposals = structural_contours + standalone_flat + text + divider + icons

    def key(item: dict[str, Any]) -> tuple[Any, ...]:
        x, y, box_width, box_height = item["bbox"]
        return y, x, box_width, box_height, KIND_ORDER[item["kind"]], item["anchor"][1], item["anchor"][0]

    proposals.sort(key=key)
    for index, item in enumerate(proposals):
        item["proposal_index"] = index
    return {"proposals": proposals, "raw_edge": edge, "image_shape": (height, width)}
