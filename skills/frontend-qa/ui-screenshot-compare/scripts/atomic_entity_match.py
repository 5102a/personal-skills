#!/usr/bin/env python3
"""Parent-bucket, role-aware deterministic entity matching."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from typing import Any

import cv2
import numpy as np

from atomic_entities import EntityLimitExceeded
from atomic_primitives import bbox_iou


def _mapped_bbox(actual: tuple[int, int, int, int], ref_parent: tuple[int, int, int, int], act_parent: tuple[int, int, int, int]) -> tuple[float, float, float, float]:
    ax, ay, aw, ah = actual
    rx, ry, rw, rh = ref_parent
    px, py, pw, ph = act_parent
    return rx + (ax - px) * rw / pw, ry + (ay - py) * rh / ph, aw * rw / pw, ah * rh / ph


def _float_iou(first: tuple[int, int, int, int], second: tuple[float, float, float, float]) -> float:
    ax, ay, aw, ah = first
    bx, by, bw, bh = second
    intersection = max(0.0, min(ax + aw, bx + bw) - max(ax, bx)) * max(0.0, min(ay + ah, by + bh) - max(ay, by))
    union = aw * ah + bw * bh - intersection
    return intersection / union if union else 0.0


def _style_delta(reference: dict[str, Any], actual: dict[str, Any]) -> float:
    keys = sorted(set(reference["role_evidence"]) & set(actual["role_evidence"]))
    return sum(abs(float(reference["role_evidence"][key]) - float(actual["role_evidence"][key])) for key in keys) / len(keys) if keys else 0.0


def _normalized_mask(mask: np.ndarray, size: int = 32, padding: int = 2) -> np.ndarray:
    """Center-crop/pad a local mask at 1:1; never normalize by scaling."""
    binary = np.asarray(mask, dtype=np.uint8)
    ys, xs = np.where(binary > 0)
    canvas = np.zeros((size, size), np.uint8)
    if not len(xs):
        return canvas
    crop = binary[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    available = size - 2 * padding
    source_x = max(0, (crop.shape[1] - available) // 2)
    source_y = max(0, (crop.shape[0] - available) // 2)
    source = crop[
        source_y:source_y + min(crop.shape[0], available),
        source_x:source_x + min(crop.shape[1], available),
    ]
    x, y = (size - source.shape[1]) // 2, (size - source.shape[0]) // 2
    canvas[y:y + source.shape[0], x:x + source.shape[1]] = source
    return canvas


def _mask_shape_iou(reference: dict[str, Any], actual: dict[str, Any]) -> float:
    """Renderer-tolerant IoU for rejecting different icon silhouettes."""
    ref = _normalized_mask(reference["mask"])
    act = _normalized_mask(actual["mask"])
    if not ref.any() or not act.any():
        return 0.0
    kernel = np.ones((3, 3), np.uint8)
    ref_dilated = cv2.dilate(ref, kernel) > 0
    act_dilated = cv2.dilate(act, kernel) > 0
    intersection = int(np.logical_and(ref_dilated, act_dilated).sum())
    union = int(np.logical_or(ref_dilated, act_dilated).sum())
    return intersection / union if union else 0.0


def _cost(
    reference: dict[str, Any], actual: dict[str, Any],
    ref_parent: dict[str, Any], act_parent: dict[str, Any],
    ref_index: int, act_index: int, ref_count: int, act_count: int,
) -> float:
    rx, ry, rw, rh = reference["bbox"]
    ax, ay, aw, ah = actual["bbox"]
    prx, pry, prw, prh = ref_parent["bbox"]
    pax, pay, paw, pah = act_parent["bbox"]
    if min(prw, prh, paw, pah) <= 0:
        return math.inf
    center = math.hypot((rx + rw / 2 - prx) / prw - (ax + aw / 2 - pax) / paw, (ry + rh / 2 - pry) / prh - (ay + ah / 2 - pay) / pah) / math.sqrt(2)
    size = (abs(rw / prw - aw / paw) + abs(rh / prh - ah / pah)) / 2
    shape = 1 - _float_iou(reference["bbox"], _mapped_bbox(actual["bbox"], ref_parent["bbox"], act_parent["bbox"]))
    style = _style_delta(reference, actual)
    if reference["role"] in {"container", "control"}:
        return .40 * center + .30 * size + .20 * shape + .10 * style
    order = abs(ref_index - act_index) / max(max(ref_count, act_count) - 1, 1)
    return .40 * center + .25 * size + .15 * shape + .10 * style + .10 * order


def match_entities(reference: dict[str, Any], actual: dict[str, Any], parameters: dict[str, Any]) -> dict[str, Any]:
    ref_nodes = {node["geometry_id"]: node for node in reference["nodes"]}
    act_nodes = {node["geometry_id"]: node for node in actual["nodes"]}
    ref_canvas = next(node for node in reference["nodes"] if node["role"] == "canvas")
    act_canvas = next(node for node in actual["nodes"] if node["role"] == "canvas")
    accepted: list[tuple[dict[str, Any], dict[str, Any], float, float]] = [(ref_canvas, act_canvas, 0.0, 1.0)]
    ref_to_act = {ref_canvas["geometry_id"]: act_canvas["geometry_id"]}
    used_ref, used_act = {ref_canvas["geometry_id"]}, {act_canvas["geometry_id"]}
    candidate_k = 0
    per_entity_limit = parameters.get("max_candidates_per_entity", 32)
    total_limit = 32 * max(len(reference["nodes"]), len(actual["nodes"]))

    for role_group in (("container", "control"), ("text_line", "icon", "divider")):
        progress = True
        while progress:
            progress = False
            parent_pairs = list(ref_to_act.items())
            for ref_parent_id, act_parent_id in parent_pairs:
                for role in role_group:
                    refs = sorted([
                        node for node in reference["nodes"] if node["geometry_id"] not in used_ref
                        and node["role"] == role and node["semantic_parent_geometry_id"] == ref_parent_id
                    ], key=lambda node: (node["bbox"][0] + node["bbox"][2] / 2, node["geometry_id"]))
                    acts = sorted([
                        node for node in actual["nodes"] if node["geometry_id"] not in used_act
                        and node["role"] == role and node["semantic_parent_geometry_id"] == act_parent_id
                    ], key=lambda node: (node["bbox"][0] + node["bbox"][2] / 2, node["geometry_id"]))
                    if not refs or not acts:
                        continue
                    threshold = parameters["matching_acceptance"]["container_control" if role in {"container", "control"} else "leaf"]
                    candidates = []
                    for ref_index, ref_node in enumerate(refs):
                        feasible = []
                        for act_index, act_node in enumerate(acts):
                            if role == "icon" and _mask_shape_iou(ref_node, act_node) < parameters["matching_acceptance"]["icon_mask_iou_min"]:
                                continue
                            cost = _cost(ref_node, act_node, ref_nodes[ref_parent_id], act_nodes[act_parent_id], ref_index, act_index, len(refs), len(acts))
                            if cost <= threshold:
                                feasible.append((cost, ref_node["geometry_id"], act_node["geometry_id"], ref_node, act_node))
                        if len(feasible) > per_entity_limit:
                            raise EntityLimitExceeded(
                                "entity_candidate_gate_exceeded", len(feasible), per_entity_limit,
                                geometry_id=ref_node["geometry_id"],
                            )
                        candidate_k += len(feasible)
                        if candidate_k > total_limit:
                            raise EntityLimitExceeded("candidate_complexity_gate_exceeded", candidate_k, total_limit)
                        candidates.extend(feasible)
                    for cost, _, _, ref_node, act_node in sorted(candidates):
                        if ref_node["geometry_id"] in used_ref or act_node["geometry_id"] in used_act:
                            continue
                        confidence = max(0.0, min(1.0, 1 - cost / threshold)) * min(ref_node["role_confidence"], act_node["role_confidence"])
                        accepted.append((ref_node, act_node, cost, confidence))
                        used_ref.add(ref_node["geometry_id"]); used_act.add(act_node["geometry_id"])
                        ref_to_act[ref_node["geometry_id"]] = act_node["geometry_id"]
                        progress = True

    accepted.sort(key=lambda pair: pair[0]["geometry_id"])
    entity_rows: list[dict[str, Any]] = []
    ref_entity: dict[str, str] = {}
    act_entity: dict[str, str] = {}
    for index, (ref_node, act_node, cost, confidence) in enumerate(accepted):
        entity_id = f"entity:m{index:06d}"
        ref_entity[ref_node["geometry_id"]] = entity_id
        act_entity[act_node["geometry_id"]] = entity_id
        entity_rows.append(_row(entity_id, "matched", ref_node["role"], ref_node, act_node, cost, confidence))
    unmatched_ref = sorted((node for node in reference["nodes"] if node["geometry_id"] not in used_ref), key=lambda node: node["geometry_id"])
    unmatched_act = sorted((node for node in actual["nodes"] if node["geometry_id"] not in used_act), key=lambda node: node["geometry_id"])
    for index, node in enumerate(unmatched_ref):
        entity_id = f"entity:r{index:06d}"; ref_entity[node["geometry_id"]] = entity_id
        entity_rows.append(_row(entity_id, "reference_only", node["role"], node, None, None, node["role_confidence"]))
    for index, node in enumerate(unmatched_act):
        entity_id = f"entity:a{index:06d}"; act_entity[node["geometry_id"]] = entity_id
        entity_rows.append(_row(entity_id, "actual_only", node["role"], None, node, None, node["role_confidence"]))
    for row in entity_rows:
        node = row.pop("_node")
        side_map = ref_entity if row["reference"] is not None else act_entity
        parent_geometry_id = node["semantic_parent_geometry_id"]
        row["parent_entity_id"] = side_map.get(parent_geometry_id) if parent_geometry_id is not None else None
    entity_rows.sort(key=lambda row: row["entity_id"])
    return {
        "entities": entity_rows,
        "matches": [(ref_node, act_node, ref_entity[ref_node["geometry_id"]], cost, confidence) for ref_node, act_node, cost, confidence in accepted],
        "unmatched_reference": unmatched_ref, "unmatched_actual": unmatched_act,
        "candidate_pairs_k": candidate_k,
        "entity_count_e": max(len(reference["nodes"]), len(actual["nodes"])),
        "entity_summary": _summary(entity_rows),
    }


def _box(bbox: tuple[int, int, int, int]) -> dict[str, int | str]:
    return {"space_id": "aligned_px", "x": bbox[0], "y": bbox[1], "width": bbox[2], "height": bbox[3]}


def _side(node: dict[str, Any] | None) -> dict[str, Any] | None:
    if node is None:
        return None
    return {"geometry_id": node["geometry_id"], "bbox": _box(node["bbox"]), "role_confidence": node["role_confidence"], "role_evidence": node["role_evidence"]}


def _row(entity_id: str, status: str, role: str, reference: dict[str, Any] | None, actual: dict[str, Any] | None, cost: float | None, confidence: float) -> dict[str, Any]:
    display_owner = actual or reference
    # Parent lookup below uses the reference geometry map whenever a reference
    # side exists, so retain the reference node for that lookup. The display
    # bbox remains actual-first because reports and overlays target actual.
    parent_owner = reference or actual
    return {
        "entity_id": entity_id, "match_status": status, "role": role,
        "parent_entity_id": None, "bbox": _box(display_owner["bbox"]),
        "reference": _side(reference), "actual": _side(actual),
        "match_cost": cost, "match_confidence": round(confidence, 6), "_node": parent_owner,
    }


def _summary(entities: list[dict[str, Any]]) -> dict[str, Any]:
    reference = [row for row in entities if row["reference"] is not None]
    actual = [row for row in entities if row["actual"] is not None]
    matched = [row for row in entities if row["match_status"] == "matched"]
    return {
        "reference_count": len(reference), "actual_count": len(actual), "matched_count": len(matched),
        "unmatched_reference_count": len(reference) - len(matched), "unmatched_actual_count": len(actual) - len(matched),
        "reference_role_counts": dict(Counter(row["role"] for row in reference)),
        "actual_role_counts": dict(Counter(row["role"] for row in actual)),
        "matched_role_counts": dict(Counter(row["role"] for row in matched)),
    }
