#!/usr/bin/env python3
"""Verified capture fact merge, mismatch routing, and metadata projection."""

from __future__ import annotations

from typing import Any


CAPTURE_PROPERTIES = ("viewport", "dpr", "fonts", "locale", "theme", "color_profile", "data_animation_state")


def _base_conditions(renderer: str) -> dict[str, Any]:
    return {
        "renderer": "known", "viewport": "not_applicable" if renderer == "figma" else "unknown",
        "dpr": "not_applicable" if renderer == "figma" else "unknown",
        "fonts": "unknown", "locale": "unknown", "theme": "unknown",
        "color_profile": "unknown", "data_animation_state": "unknown",
    }


def route_capture(
    metadata: dict[str, Any], reference_renderer: str, actual_renderer: str,
    scale: dict[str, Any], color_context: Any,
) -> dict[str, Any]:
    conditions = {"reference": _base_conditions(reference_renderer), "actual": _base_conditions(actual_renderer)}
    errors: list[dict[str, Any]] = []
    limitations: list[str] = []
    expected = {"reference": reference_renderer, "actual": actual_renderer}
    for fact in metadata.get("capture_facts", []):
        if fact.get("trust") != "source_validated" or fact["source_confidence"]["level"] != "high":
            continue
        side = fact["side"]
        renderer = fact["renderer"]["kind"]
        if renderer != "unknown" and renderer != expected[side]:
            errors.append({"variant": "error", "code": "metadata_renderer_profile_mismatch", "property": "renderer", "side": side})
        for prop in CAPTURE_PROPERTIES:
            value = fact["capture"][prop]
            if value is not None:
                conditions[side][prop] = value

    for prop in ("fonts", "locale", "theme", "data_animation_state"):
        if any(conditions[side][prop] == "mismatch" for side in conditions):
            errors.append({"variant": "blocked", "code": f"capture_{prop}_mismatch", "property": prop, "side": "shared"})
    for prop in ("viewport", "dpr"):
        mismatch = any(conditions[side][prop] == "mismatch" for side in conditions)
        if mismatch:
            if scale["status"] == "pass" and scale["best_scale"] == 1.0:
                limitations.append(f"{prop}_mismatch_supplemental_projection_unavailable")
            else:
                errors.append({"variant": "blocked", "code": f"capture_{prop}_mismatch", "property": prop, "side": "shared"})
    color_mismatch = any(conditions[side]["color_profile"] == "mismatch" for side in conditions) or color_context.mismatch
    color_metrics_available = True
    if color_context.status == "normalized":
        conditions["reference"]["color_profile"] = "known"
        conditions["actual"]["color_profile"] = "known"
    elif color_mismatch:
        color_metrics_available = False
        limitations.append("verified_color_profile_mismatch_conversion_unavailable")
    return {
        "conditions": conditions, "errors": errors, "limitations": limitations,
        "color_metrics_available": color_metrics_available,
    }


def project_bbox_to_aligned(proposal: dict[str, Any], alignment: dict[str, Any]) -> dict[str, Any] | None:
    bbox = proposal["bbox"]
    side = proposal["side"]
    if bbox["space_id"] == "aligned_px":
        mapped = dict(bbox)
    elif bbox["space_id"] == f"{side}_image_px":
        origin = alignment["reference_bounds"] if side == "reference" else alignment["actual_bounds"]
        mapped = {"space_id": "aligned_px", "x": bbox["x"] - origin[0], "y": bbox["y"] - origin[1], "width": bbox["width"], "height": bbox["height"]}
    else:
        transform = proposal.get("coordinate_system")
        if not transform or transform["verification"]["status"] != "verified" or transform["source_space_id"] != bbox["space_id"]:
            return None
        a, c, e, b, d, f = transform["matrix"]
        corners = [(bbox["x"], bbox["y"]), (bbox["x"] + bbox["width"], bbox["y"]), (bbox["x"], bbox["y"] + bbox["height"]), (bbox["x"] + bbox["width"], bbox["y"] + bbox["height"])]
        xs = [a * x + c * y + e for x, y in corners]
        ys = [b * x + d * y + f for x, y in corners]
        origin = alignment["reference_bounds"] if side == "reference" else alignment["actual_bounds"]
        mapped = {"space_id": "aligned_px", "x": min(xs) - origin[0], "y": min(ys) - origin[1], "width": max(xs) - min(xs), "height": max(ys) - min(ys)}
    return mapped


def project_metadata(metadata: dict[str, Any], alignment: dict[str, Any]) -> dict[str, Any]:
    projected = []
    for proposal in metadata.get("region_proposals", []):
        bbox = project_bbox_to_aligned(proposal, alignment)
        projected.append({**proposal, "aligned_bbox": bbox, "mapping_status": "mapped" if bbox else "unmapped"})
    result = dict(metadata)
    result["region_proposals"] = projected
    return result
