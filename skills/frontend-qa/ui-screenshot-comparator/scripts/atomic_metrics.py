#!/usr/bin/env python3
"""Entity-first atomic analysis orchestrator for ui-atomic-v1.3.1."""

from __future__ import annotations

from typing import Any

import numpy as np

from atomic_entities import build_entities
from atomic_entity_match import match_entities
from atomic_primitives import sobel_magnitude
from atomic_style_metrics import ALGORITHM_VERSION, SUBTYPES, analyze_styles

__all__ = ["ALGORITHM_VERSION", "SUBTYPES", "analyze_atomic", "sobel_magnitude"]


def analyze_atomic(
    reference: np.ndarray,
    actual: np.ndarray,
    valid: np.ndarray,
    *,
    algorithm_parameters: dict[str, Any],
    entity_contract: dict[str, Any],
    color_context: Any | None = None,
    color_metrics_available: bool = True,
) -> dict[str, Any]:
    if reference.shape != actual.shape or reference.shape[:2] != valid.shape:
        raise ValueError("atomic_input_shape_mismatch")
    role_parameters = {
        **algorithm_parameters,
        **entity_contract,
        "matching_acceptance": algorithm_parameters["matching_acceptance"],
        "role_acceptance": algorithm_parameters["role_acceptance"],
    }
    reference_entities = build_entities("reference", reference, valid, role_parameters)
    actual_entities = build_entities("actual", actual, valid, role_parameters)
    matched = match_entities(reference_entities, actual_entities, role_parameters)
    normalized = None
    if color_context is not None and color_context.status == "normalized":
        if color_context.reference_normalized.shape != reference.shape or color_context.actual_normalized.shape != actual.shape:
            raise ValueError("normalized_color_image_shape_mismatch")
        normalized = color_context.reference_normalized, color_context.actual_normalized
    styles = analyze_styles(
        reference, actual, valid, reference_entities, actual_entities, matched,
        algorithm_parameters, normalized_images=normalized,
        color_metrics_available=color_metrics_available, color_context=color_context,
    )
    hard_signals = []
    role_diagnostics = []
    minimum = entity_contract["unmatched_hard_signal_min_role_confidence"]
    for side, nodes, kind in (
        ("reference", matched["unmatched_reference"], "missing_entity"),
        ("actual", matched["unmatched_actual"], "extra_entity"),
    ):
        for node in nodes:
            if node["role"] == "canvas" or node["role_confidence"] < minimum:
                continue
            x, y, width, height = node["bbox"]
            counterpart_edges = actual_entities["raw_edge"] if side == "reference" else reference_entities["raw_edge"]
            counterpart_count = int(counterpart_edges[y:y + height, x:x + width].sum())
            own_edge_count = max(1, int(node["mask"].sum()))
            # A visible counterpart means role classification disagreed; it is
            # diagnostic evidence, never a semantic missing/extra hard signal.
            if counterpart_count >= max(2, int(.25 * own_edge_count)):
                role_diagnostics.append({
                    "kind": "renderer_or_role_uncertain", "severity": "warn",
                    "side": side, "role": node["role"], "bbox": {
                        "space_id": "aligned_px", "x": x, "y": y, "width": width, "height": height,
                    },
                    "geometry_id": node["geometry_id"],
                    "counterpart_edge_ratio": round(counterpart_count / own_edge_count, 6),
                    "affects_atomic_verdict": False,
                })
                continue
            hard_signals.append({
                "kind": kind, "side": side, "role": node["role"], "bbox": node["bbox"],
                "geometry_id": node["geometry_id"], "role_confidence": node["role_confidence"],
                "raw_evidence": True,
            })
    return {
        **styles, "hard_signals": hard_signals,
        "role_diagnostics": role_diagnostics,
        "entities": matched["entities"], "entity_summary": matched["entity_summary"],
        "role_conflicts": reference_entities["role_conflicts"] + actual_entities["role_conflicts"],
        "parameters": {
            "algorithm_version": ALGORITHM_VERSION,
            "algorithm_parameters": algorithm_parameters,
            "entity_contract": entity_contract,
        },
    }
