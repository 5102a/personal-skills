#!/usr/bin/env python3
"""A-B-C-D exclusive semantic entity construction."""

from __future__ import annotations

import math
from collections import Counter
from typing import Any

import numpy as np
from skimage.color import deltaE_ciede2000, rgb2lab

from atomic_primitives import KIND_ORDER, bbox_area, contains_anchor, extract_primitives, type7


ROLES = ("canvas", "container", "control", "text_line", "icon", "divider")


class EntityLimitExceeded(ValueError):
    """A v1.1 evidence limit blocked entity construction or matching."""

    def __init__(self, code: str, count: int, limit: int, **context: str):
        super().__init__(code)
        self.details = {"count": count, "limit": limit, **context}


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, value))


def _node_key(item: dict[str, Any]) -> tuple[Any, ...]:
    x, y, width, height = item["bbox"]
    return y, x, width, height, KIND_ORDER[item["kind"]], item["anchor"][1], item["anchor"][0], item["proposal_index"]


def _build_geometry(side: str, primitive_result: dict[str, Any]) -> list[dict[str, Any]]:
    height, width = primitive_result["image_shape"]
    proposals = primitive_result["proposals"]
    root = {
        "geometry_id": f"{side}:g000000", "kind": "canvas", "bbox": (0, 0, width, height),
        "anchor": (width / 2, height / 2), "proposal_index": -1, "parent_geometry_id": None,
        "mask": np.ones((height, width), bool), "evidence": {},
    }
    nodes = [root]
    ordered = sorted(proposals, key=_node_key)
    for index, proposal in enumerate(ordered, start=1):
        node = dict(proposal)
        node["geometry_id"] = f"{side}:g{index:06d}"
        candidates = [
            candidate for candidate in [root, *ordered]
            if candidate is not proposal and bbox_area(candidate["bbox"]) > bbox_area(proposal["bbox"])
            and contains_anchor(candidate["bbox"], proposal["anchor"])
        ]
        parent = min(
            candidates,
            key=lambda item: (bbox_area(item["bbox"]), *_node_key(item)) if item is not root else (bbox_area(item["bbox"]), -1),
        ) if candidates else root
        node["parent_geometry_id"] = parent.get("geometry_id")
        # Proposal parents have frozen IDs according to the same ordered list.
        if parent is not root:
            node["parent_geometry_id"] = f"{side}:g{ordered.index(parent) + 1:06d}"
        nodes.append(node)
    return nodes


def _divider_evidence(node: dict[str, Any]) -> tuple[float, dict[str, float]]:
    mask = node["mask"]
    ys, xs = np.where(mask)
    if not len(xs):
        return 0.0, {}
    width, height = int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1)
    long_side, short_side = (width, height) if width >= height else (height, width)
    occupied = len(np.unique(xs if width >= height else ys))
    aspect = _clamp(((long_side / short_side) - 8) / 8)
    thickness = _clamp((3 - short_side) / 2)
    continuity = _clamp(occupied / long_side)
    return .40 * aspect + .30 * thickness + .30 * continuity, {
        "aspect": aspect, "thickness": thickness, "continuity": continuity,
    }


def _text_evidence(node: dict[str, Any]) -> tuple[float, dict[str, float]]:
    glyphs = sorted(node["evidence"].get("glyph_bboxes", []), key=lambda bbox: bbox[0])
    if len(glyphs) < 2:
        return 0.0, {}
    heights = [bbox[3] for bbox in glyphs]
    median_height = type7(heights, .5) or 0
    if median_height <= 0:
        return 0.0, {}
    bottoms = [bbox[1] + bbox[3] for bbox in glyphs]
    dispersion = (max(bottoms) - min(bottoms)) / median_height
    baseline = _clamp(1 - dispersion / .25)
    overlaps, gaps = [], []
    for first, second in zip(glyphs, glyphs[1:]):
        overlap = max(0, min(first[1] + first[3], second[1] + second[3]) - max(first[1], second[1])) / max(min(first[3], second[3]), 1)
        overlaps.append(overlap)
        gaps.append(max(0, second[0] - (first[0] + first[2])))
    overlap_score = type7(overlaps, .5) or 0
    gap_score = _clamp(1 - max(gaps, default=0) / max(4, 1.5 * median_height))
    projection = _clamp(len(np.unique(np.where(node["mask"])[1])) / node["bbox"][2])
    components = {"baseline": baseline, "overlap": overlap_score, "gap": gap_score, "projection": projection}
    return .40 * baseline + .30 * overlap_score + .20 * gap_score + .10 * projection, components


def _icon_evidence(node: dict[str, Any], parent: dict[str, Any], text_rejected: bool) -> tuple[float, dict[str, float]]:
    width, height = node["bbox"][2:]
    area = int(node["mask"].sum())
    parent_width, parent_height = parent["bbox"][2:]
    if min(width, height, parent_width, parent_height) <= 0:
        return 0.0, {}
    compactness = _clamp((area / (width * height)) / .15)
    closed = 1.0 if node["evidence"].get("closed_coverage", 0) >= .8 else 0.0
    area_bound = float(area / bbox_area(parent["bbox"]) <= .05)
    extent_bound = float(max(width / parent_width, height / parent_height) <= .35)
    nontext = float(text_rejected)
    components = {"compactness": compactness, "closed": closed, "area_bound": area_bound, "extent_bound": extent_bound, "nontext": nontext}
    confidence = .30 * compactness + .25 * closed + .20 * area_bound + .15 * extent_bound + .10 * nontext
    return confidence, components


def _descendants(node: dict[str, Any], nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    x, y, width, height = node["bbox"]
    return [
        other for other in nodes if other is not node
        and x <= other["anchor"][0] < x + width and y <= other["anchor"][1] < y + height
        and bbox_area(other["bbox"]) < bbox_area(node["bbox"])
    ]


def _flat_evidence(image: np.ndarray, node: dict[str, Any]) -> float:
    x, y, width, height = node["bbox"]
    if width <= 4 or height <= 4:
        return 0.0
    crop = image[y + 2:y + height - 2, x + 2:x + width - 2]
    if crop.shape[0] * crop.shape[1] < 16:
        return 0.0
    lab = rgb2lab(crop[..., ::-1].astype(np.float64) / 255).reshape(-1, 3)
    median = np.asarray([type7(lab[:, channel], .5) for channel in range(3)])
    distance = deltaE_ciede2000(lab.reshape(-1, 1, 3), median.reshape(1, 1, 3)).reshape(-1)
    spread = type7(distance, .5)
    return _clamp(1 - float(spread) / 2) if spread is not None else 0.0


def build_entities(side: str, image: np.ndarray, valid: np.ndarray, parameters: dict[str, Any]) -> dict[str, Any]:
    primitives = extract_primitives(image, valid)
    nodes = _build_geometry(side, primitives)
    by_id = {node["geometry_id"]: node for node in nodes}
    root = nodes[0]
    root.update({"role": "canvas", "role_confidence": 1.0, "role_evidence": {"root": 1.0}})
    conflicts: list[dict[str, Any]] = []

    # Phase B: fixed priority divider -> text_line -> icon.
    for node in nodes[1:]:
        parent = by_id[node["parent_geometry_id"]]
        divider_score, divider_components = _divider_evidence(node)
        text_score, text_components = _text_evidence(node)
        icon_score, icon_components = _icon_evidence(node, parent, text_score < .75)
        accepted = []
        if divider_score >= parameters["role_acceptance"]["divider"]:
            accepted.append(("divider", divider_score, divider_components))
        if text_score >= parameters["role_acceptance"]["text_line"]:
            accepted.append(("text_line", text_score, text_components))
        if node["evidence"].get("icon_candidate") and icon_score >= parameters["role_acceptance"]["icon"]:
            accepted.append(("icon", icon_score, icon_components))
        if accepted:
            role, score, components = accepted[0]
            node.update({"role": role, "role_confidence": round(score, 6), "role_evidence": components})
            if len(accepted) > 1:
                conflicts.append({"geometry_id": node["geometry_id"], "code": "role_conflict_resolved", "accepted": role, "rejected": [item[0] for item in accepted[1:]]})

    # Phase C: controls, only semantic descendants count as child evidence.
    for node in nodes[1:]:
        if "role" in node:
            continue
        parent = by_id[node["parent_geometry_id"]]
        width, height = node["bbox"][2:]
        bounded = float(bbox_area(node["bbox"]) / max(bbox_area(parent["bbox"]), 1) <= .25)
        compact = _clamp(1 - abs(math.log(width / height)) / math.log(4)) if width and height else 0
        child = float(any(item.get("role") in {"text_line", "icon"} for item in _descendants(node, nodes)))
        contour = float(node["evidence"].get("closed_coverage", 0))
        confidence = .35 * bounded + .25 * compact + .25 * child + .15 * contour
        if confidence >= parameters["role_acceptance"]["control"] and bounded == child == 1:
            node.update({"role": "control", "role_confidence": round(confidence, 6), "role_evidence": {"bounded": bounded, "compact": compact, "child": child, "contour": contour}})

    # Phase D: remaining containers. A flat proposal without any semantic
    # descendant cannot reach .65 and therefore does not pollute the tree.
    for node in nodes[1:]:
        if "role" in node:
            continue
        contour = float(node["evidence"].get("closed_coverage", 0))
        flat = _flat_evidence(image, node)
        containment = float(any("role" in item for item in _descendants(node, nodes)))
        confidence = .45 * contour + .35 * flat + .20 * containment
        if confidence >= parameters["role_acceptance"]["container"]:
            node.update({"role": "container", "role_confidence": round(confidence, 6), "role_evidence": {"contour": contour, "flat": flat, "containment": containment}})

    semantic = [node for node in nodes if "role" in node]
    semantic_ids = {node["geometry_id"] for node in semantic}
    for node in semantic:
        parent_id = node["parent_geometry_id"]
        while parent_id is not None and parent_id not in semantic_ids:
            parent_id = by_id[parent_id]["parent_geometry_id"]
        node["semantic_parent_geometry_id"] = parent_id
    limit = parameters.get("max_entities_per_side", 1000)
    if len(semantic) > limit:
        raise EntityLimitExceeded("entity_count_gate_exceeded", len(semantic), limit, side=side)
    return {
        "side": side, "nodes": semantic, "all_geometry_nodes": nodes,
        "role_conflicts": conflicts, "raw_edge": primitives["raw_edge"],
        "role_counts": dict(Counter(node["role"] for node in semantic)),
    }
