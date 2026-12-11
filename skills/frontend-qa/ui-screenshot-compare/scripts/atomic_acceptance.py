#!/usr/bin/env python3
"""Threshold, confidence, report, and blocking-rule layer for atomic metrics."""

from __future__ import annotations

from collections import Counter
from typing import Any

import numpy as np

from atomic_metrics import ALGORITHM_VERSION, SUBTYPES, analyze_atomic


SEVERITY = {"pass": 0, "not_evaluated": 1, "warn": 2, "fail": 3}
CATEGORIES = ["geometry", "typography", "surface/background", "border/radius", "shadow/effect", "icon"]


def _level(score: float) -> str:
    return "high" if score >= .8 else "medium" if score >= .5 else "low"


def _metric_verdict(value: float, thresholds: dict[str, Any]) -> str:
    if value <= thresholds["pass_max"]:
        return "pass"
    if value <= thresholds["warn_max"]:
        return "warn"
    return "fail"


def _format_metric(
    name: str,
    measured: dict[str, Any],
    threshold: dict[str, Any],
    bbox: tuple[int, int, int, int],
    reference_renderer: str,
) -> dict[str, Any]:
    scope = {"space_id": "aligned_px", "bbox": {"x": bbox[0], "y": bbox[1], "width": bbox[2], "height": bbox[3]}}
    thresholds = {"pass_max": threshold["pass_max"], "warn_max": threshold["warn_max"]}
    value = measured["value"]
    if value is None or not np.isfinite(value):
        return {
            "name": name, "status": "not_evaluated", "value_domain": threshold["value_domain"],
            "scope": scope, "thresholds": thresholds,
            "not_evaluated_reason": measured["reason"] or "metric_value_unavailable",
            "verdict": "not_evaluated",
        }
    diagnostics: list[dict[str, Any]] = []
    if reference_renderer == "figma" and name in {"glyph_edge_distance_aligned_px", "border_edge_distance_aligned_px", "radius_edge_distance_aligned_px", "icon_edge_distance_aligned_px"}:
        diagnostics.append({
            "normalization_id": "figma_edge_band_diagnostic_v1",
            "value": max(float(value) - 1, 0),
            "value_domain": {"unit": "aligned_px", "minimum": 0},
            "affects_atomic_verdict": False,
        })
    if reference_renderer == "figma" and name in {"shadow_extent_delta_aligned_px", "shadow_opacity_profile_rmse"}:
        profile = measured.get("shadow_profile", {})
        diagnostic_value = float(value)
        if name == "shadow_extent_delta_aligned_px" and profile:
            reference_extents = np.asarray(profile["reference_extents"], dtype=float)
            actual_extents = np.asarray(profile["actual_extents"], dtype=float)
            diagnostic_value = float(np.max([min(abs(ref - (act + shift)) for shift in (-1, 0, 1)) for ref, act in zip(reference_extents, actual_extents)]))
        elif name == "shadow_opacity_profile_rmse" and profile:
            reference_samples = np.asarray(profile["reference_samples"], dtype=float)
            actual_samples = np.asarray(profile["actual_samples"], dtype=float)
            direction_errors = []
            for reference_row, actual_row in zip(reference_samples, actual_samples):
                candidates = [actual_row, np.r_[actual_row[0], actual_row[:-1]], np.r_[actual_row[1:], actual_row[-1]]]
                direction_errors.append(min(float(np.mean((reference_row - candidate) ** 2)) for candidate in candidates))
            diagnostic_value = float(np.sqrt(np.mean(direction_errors)))
        diagnostics.append({
            "normalization_id": "figma_shadow_sampling_diagnostic_v1",
            "value": diagnostic_value,
            "value_domain": threshold["value_domain"],
            "affects_atomic_verdict": False,
        })
    raw_parameters = dict(measured["parameters"])
    raw_parameters.setdefault("algorithm_version", ALGORITHM_VERSION)
    normalization = measured.get("normalization", {})
    normalized_value = float(measured.get("normalized_value", value))
    normalization_ids = normalization.get("ids", [])
    normalized_parameters = {
        "normalization_ids": normalization_ids,
        "input_mask_id": raw_parameters["input_mask_id"],
    }
    if normalization_ids:
        normalized_parameters.update({
            "reference_icc_sha256": normalization["reference_icc_sha256"],
            "actual_icc_sha256": normalization["actual_icc_sha256"],
        })
        correction = abs(float(value) - normalized_value)
        if correction > 5.0 + 1e-12:
            raise ValueError("icc_normalization_exceeds_max_correction")
        diagnostics.append({
            "normalization_id": "icc_to_srgb_v1", "absolute_raw_normalized_delta": correction,
            "value_domain": {"unit": "delta_e00", "minimum": 0}, "affects_atomic_verdict": True,
        })
    numeric = float(value)
    return {
        "name": name, "status": "evaluated", "value_domain": threshold["value_domain"],
        "scope": scope,
        "raw": {"value": numeric, "parameters": raw_parameters},
        "normalized": {"value": normalized_value, "parameters": normalized_parameters, "diagnostics": diagnostics},
        "thresholds": thresholds, "verdict": _metric_verdict(normalized_value, threshold),
    }


def _applied_penalties(
    category: str,
    metric_names: list[str],
    confidence_policy: dict[str, Any],
    capture_conditions: dict[str, dict[str, str]],
    metadata_conflict: bool,
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    unknown_by_rule = {
        "unknown_fonts": "fonts", "unknown_locale": "locale", "unknown_theme": "theme",
        "unknown_color_profile": "color_profile", "unknown_renderer": "renderer",
    }
    for rule in confidence_policy["penalty_rules"]:
        if not rule["affects_atomic_verdict"]:
            continue
        matched_metrics = sorted(set(metric_names) & set(rule["applies_to_metrics"]))
        matched_category = category if category in rule["applies_to_categories"] else None
        if not matched_metrics and matched_category is None:
            continue
        sides: list[str] = []
        if rule["id"] == "metadata_pixel_conflict":
            if metadata_conflict:
                sides = ["reference", "actual"]
        elif rule["id"] == "normalization_at_max_correction":
            sides = []
        else:
            field = unknown_by_rule.get(rule["id"])
            if field == "renderer":
                sides = [side for side, conditions in capture_conditions.items() if conditions.get("renderer", "known") == "unknown"]
            elif field:
                sides = [side for side, conditions in capture_conditions.items() if conditions.get(field, "unknown") == "unknown"]
        if not sides:
            continue
        results.append({
            "id": rule["id"], "value": rule["value"], "matched_metrics": matched_metrics,
            "matched_category": matched_category, "triggered_sides": sides,
            "side_aggregation": rule["side_aggregation"],
        })
    return results


def _confidence(
    category: str,
    metric_names: list[str],
    alignment_score: float,
    valid_coverage: float,
    policy: dict[str, Any],
    capture_conditions: dict[str, dict[str, str]],
    metadata_conflict: bool,
) -> dict[str, Any]:
    components = {
        "alignment": round(max(0.0, min(1.0, alignment_score)), 4),
        "region_localization": 1.0,
        "valid_pixel_coverage": round(max(0.0, min(1.0, valid_coverage)), 4),
        "renderer_certainty": 1.0,
    }
    penalties = _applied_penalties(category, metric_names, policy, capture_conditions, metadata_conflict)
    score = round(max(0.0, min(1.0, .30 * components["alignment"] + .30 + .25 * components["valid_pixel_coverage"] + .15 - sum(item["value"] for item in penalties))), 4)
    return {"score": score, "level": _level(score), "components": components, "applied_penalties": penalties}


def _candidate_verdict(metrics: list[dict[str, Any]]) -> str:
    evaluated = [metric["verdict"] for metric in metrics if metric["status"] == "evaluated"]
    missing = any(metric["status"] == "not_evaluated" for metric in metrics)
    if "fail" in evaluated:
        return "fail"
    if "warn" in evaluated:
        return "warn"
    if missing:
        return "not_evaluated"
    return max(evaluated, key=SEVERITY.get) if evaluated else "not_evaluated"


def _final_atom_verdict(candidate: str, confidence: dict[str, Any], policy: dict[str, Any]) -> str:
    if confidence["level"] == "low":
        return policy["low_confidence_pass_action"] if candidate == "pass" else policy["low_confidence_nonpass_action"]
    if candidate == "fail" and confidence["score"] < policy["minimum_fail_confidence"]:
        return "warn"
    return candidate


def evaluate_atomic(
    reference: np.ndarray,
    actual: np.ndarray,
    valid: np.ndarray,
    profile: Any,
    *,
    alignment_score: float,
    capture_conditions: dict[str, dict[str, str]] | None = None,
    metadata: dict[str, Any] | None = None,
    color_context: Any | None = None,
    color_metrics_available: bool = True,
) -> dict[str, Any]:
    analyzed = analyze_atomic(
        reference, actual, valid,
        algorithm_parameters=profile.atomic_acceptance["algorithm_parameters"],
        entity_contract=profile.atomic_acceptance["entity_contract"],
        color_context=color_context, color_metrics_available=color_metrics_available,
    )
    pair = profile.payload["renderer_pair"]
    conditions = capture_conditions or {
        "reference": {"renderer": "known", "fonts": "unknown", "locale": "unknown", "theme": "unknown", "color_profile": "unknown"},
        "actual": {"renderer": "known", "fonts": "unknown", "locale": "unknown", "theme": "unknown", "color_profile": "unknown"},
    }
    acceptance = profile.atomic_acceptance
    valid_coverage = float(valid.mean())
    atoms: list[dict[str, Any]] = []
    observations = (metadata or {}).get("observations", [])
    conflicts = (metadata or {}).get("conflicts", [])

    for index, candidate in enumerate(analyzed["atom_candidates"]):
        subtype = candidate["subtype"]
        category, required = SUBTYPES[subtype]
        if set(candidate["metric_values"]) != set(required):
            raise ValueError(f"required_metric_union_mismatch:{subtype}")
        thresholds = acceptance["category_thresholds"][category]
        metrics = [_format_metric(name, candidate["metric_values"][name], thresholds[name], candidate["bbox"], pair["reference"]) for name in required]
        atom_id = f"{candidate['entity_id']}::{subtype.replace('.', '-')}"
        atom_observations = [
            {key: value for key, value in observation.items() if not key.startswith("_")}
            for observation in observations
            if isinstance(observation, dict) and observation.get("mapping", {}).get("target_atom_id") == atom_id
        ]
        atom_observations.extend(_mapped_observations(metadata or {}, candidate["bbox"], category, atom_id))
        metadata_conflict = any(conflict.get("target_atom_id") == atom_id and conflict.get("status") == "conflict" for conflict in conflicts if isinstance(conflict, dict)) or any(
            observation.get("mapping", {}).get("value_comparability") == "verified" and observation.get("conflict", {}).get("status") == "conflict"
            for observation in atom_observations
        )
        confidence = _confidence(category, required, alignment_score, valid_coverage, acceptance["confidence_policy"], conditions, metadata_conflict)
        confidence["components"]["region_localization"] = round(candidate["match_confidence"], 4)
        confidence["score"] = round(max(0.0, min(1.0, confidence["score"] - .30 + .30 * candidate["match_confidence"])), 4)
        confidence["level"] = _level(confidence["score"])
        metric_candidate = _candidate_verdict(metrics)
        verdict = _final_atom_verdict(metric_candidate, confidence, acceptance["confidence_policy"])
        hard_signals = []
        unverified = [
            {"property": metric["name"], "reason": metric["not_evaluated_reason"], "source_observation_ids": []}
            for metric in metrics if metric["status"] == "not_evaluated"
        ]
        evidence = {
            "raw": [{"kind": "comparison_region", "path": "comparison.png", "region": {"space_id": "aligned_px", "bbox": {"x": candidate["bbox"][0], "y": candidate["bbox"][1], "width": candidate["bbox"][2], "height": candidate["bbox"][3]}}}],
            "normalized": [{"kind": "metric_set", "normalization_ids": [], "region": {"space_id": "aligned_px", "bbox": {"x": candidate["bbox"][0], "y": candidate["bbox"][1], "width": candidate["bbox"][2], "height": candidate["bbox"][3]}}}],
        }
        if "style_alignment" in candidate:
            evidence["local_alignment"] = candidate["style_alignment"]
        atoms.append({
            "atom_id": atom_id, "entity_id": candidate["entity_id"], "subtype": subtype,
            "category": category,
            "bbox": {"space_id": "aligned_px", "x": candidate["bbox"][0], "y": candidate["bbox"][1], "width": candidate["bbox"][2], "height": candidate["bbox"][3]},
            "required_metric_names": required, "metrics": metrics,
            "metric_candidate_verdict": metric_candidate,
            "completeness": {
                "required": len(required),
                "evaluated": sum(metric["status"] == "evaluated" for metric in metrics),
                "not_evaluated": sum(metric["status"] == "not_evaluated" for metric in metrics),
                "ratio": round(sum(metric["status"] == "evaluated" for metric in metrics) / len(required), 6),
            },
            "issue_types": sorted(f"{metric['name']}:{metric['verdict']}" for metric in metrics if metric["status"] == "evaluated" and metric["verdict"] in {"warn", "fail"}), "hard_signals": hard_signals,
            "evidence": evidence,
            "metadata_observations": atom_observations,
            "confidence": confidence, "verdict": verdict, "unverified": unverified,
        })
    global_signals = [
        _format_signal(signal, f"ui::global-signal-{index}", {
            "score": round(min(signal["role_confidence"], .3 * min(max(alignment_score, 0), 1) + .3 * signal["role_confidence"] + .25 * valid_coverage + .15), 4),
            "level": _level(min(signal["role_confidence"], .3 * min(max(alignment_score, 0), 1) + .3 * signal["role_confidence"] + .25 * valid_coverage + .15)),
        }) for index, signal in enumerate(analyzed["hard_signals"])
    ]
    overall, rule = aggregate_verdict("complete", [], atoms, global_signals, profile.payload)
    top_issues, actionability_diagnostics = _top_issues(atoms, analyzed["entities"])
    return {
        "atoms": atoms, "hard_signals": global_signals,
        "category_summary": category_summary(atoms), "overall_verdict": overall,
        "matched_rule": rule, "analysis_parameters": analyzed["parameters"],
        "entities": analyzed["entities"], "entity_summary": analyzed["entity_summary"],
        "performance": analyzed["performance"], "top_issues": top_issues,
        "role_conflicts": analyzed["role_conflicts"],
        "diagnostics": [*analyzed["role_diagnostics"], *actionability_diagnostics],
    }


def _format_signal(signal: dict[str, Any], signal_id: str, confidence: dict[str, Any]) -> dict[str, Any]:
    x, y, width, height = signal["bbox"]
    return {
        "signal_id": signal_id, "kind": signal["kind"], "detected": True,
        "scope": {"space_id": "aligned_px", "bbox": {"x": x, "y": y, "width": width, "height": height}},
        "role": signal.get("role"), "parameters": {key: value for key, value in signal.items() if key not in {"bbox", "kind", "raw_evidence"}},
        "raw_evidence_refs": ["comparison.png"],
        "confidence": {"score": confidence["score"], "level": confidence["level"]},
    }


def _bbox_iou(first: tuple[int, int, int, int], second: dict[str, Any]) -> float:
    ax, ay, aw, ah = first
    bx, by, bw, bh = second["x"], second["y"], second["width"], second["height"]
    intersection = max(0, min(ax + aw, bx + bw) - max(ax, bx)) * max(0, min(ay + ah, by + bh) - max(ay, by))
    return intersection / (aw * ah + bw * bh - intersection) if intersection else 0.0


def _mapped_observations(metadata: dict[str, Any], bbox: tuple[int, int, int, int], category: str, atom_id: str) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for proposal in metadata.get("region_proposals", []):
        aligned = proposal.get("aligned_bbox")
        if proposal.get("mapping_status") != "mapped" or not aligned:
            continue
        iou = _bbox_iou(bbox, aligned)
        if iou < .30:
            continue
        for atom in proposal["atoms"]:
            if atom["category"] != category:
                continue
            for observation in atom["observations"]:
                projected = {key: value for key, value in observation.items() if not key.startswith("_")}
                projected["mapping"] = dict(projected["mapping"])
                projected["mapping"].update({
                    "identity_status": "mapped", "identity_method": "verified_bbox_pixel_evidence",
                    "target_atom_id": atom_id,
                })
                score = round(min(proposal["source_confidence"]["score"], iou), 4)
                projected["mapping_confidence"] = {"score": score, "level": _level(score)}
                results.append(projected)
    return results


def category_summary(atoms: list[dict[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for category in CATEGORIES:
        relevant = [atom for atom in atoms if atom["category"] == category]
        counts = Counter(atom["verdict"] for atom in relevant)
        verdict = max((atom["verdict"] for atom in relevant), key=SEVERITY.get) if relevant else "not_evaluated"
        result[category] = {
            "atom_count": len(relevant),
            "pass": counts["pass"], "warn": counts["warn"], "fail": counts["fail"],
            "not_evaluated": counts["not_evaluated"],
            "unverified_properties": sum(len(atom["unverified"]) for atom in relevant),
            "verdict": verdict,
        }
    return result


CSS_FAMILIES = {
    "geometry": ["position", "width", "height", "gap", "margin", "padding"],
    "typography": ["font-size", "font-weight", "line-height", "letter-spacing", "color"],
    "surface/background": ["background-color", "background-image", "opacity"],
    "border/radius": ["border-width", "border-style", "border-color", "border-radius"],
    "shadow/effect": ["box-shadow", "filter"],
    "icon": ["width", "height", "color", "fill", "stroke"],
}

CSS_FAMILIES_BY_METRIC = {
    "text_visual_height_delta_aligned_px": ["font-size"],
    "glyph_ink_coverage_ratio_delta": ["font-weight"],
    "glyph_stroke_width_delta_aligned_px": ["font-weight"],
}


def _top_issues(atoms: list[dict[str, Any]], entities: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    entity_map = {entity["entity_id"]: entity for entity in entities}
    candidates = []
    diagnostics = []
    for atom in atoms:
        font_size_blocks_weight = any(
            metric["name"] in {"glyph_ink_coverage_ratio_delta", "glyph_stroke_width_delta_aligned_px"}
            and metric["status"] == "not_evaluated"
            and metric["not_evaluated_reason"] == "font_size_not_equivalent"
            for metric in atom["metrics"]
        )
        for metric in atom["metrics"]:
            if metric["status"] != "evaluated" or metric["verdict"] not in {"warn", "fail"}:
                continue
            match_confidence = atom["confidence"]["components"]["region_localization"]
            if match_confidence < .5:
                diagnostics.append({
                    "kind": "low_match_confidence_issue_suppressed", "severity": "warn",
                    "entity_id": atom["entity_id"], "metric_name": metric["name"],
                    "match_confidence": match_confidence, "affects_atomic_verdict": False,
                })
                continue
            effective_verdict = "warn" if atom["verdict"] == "warn" else metric["verdict"]
            value = metric["normalized"]["value"]
            divisor = metric["thresholds"]["warn_max" if effective_verdict == "fail" else "pass_max"]
            exceedance = float("inf") if divisor == 0 and value > 0 else value / divisor if divisor else 0
            prerequisite_priority = int(font_size_blocks_weight and metric["name"] == "text_visual_height_delta_aligned_px")
            candidates.append({"atom": atom, "metric": metric, "effective_verdict": effective_verdict, "exceedance": exceedance, "prerequisite_priority": prerequisite_priority})
    primary: dict[tuple[str, str], dict[str, Any]] = {}
    for candidate in candidates:
        atom, metric = candidate["atom"], candidate["metric"]
        key = atom["entity_id"]
        rank = (-candidate["prerequisite_priority"], -candidate["exceedance"], -atom["confidence"]["score"], metric["name"])
        if key not in primary or rank < primary[key]["rank"]:
            primary[key] = {**candidate, "rank": rank}
    ordered = sorted(primary.values(), key=lambda item: (-SEVERITY[item["effective_verdict"]], -item["exceedance"], -item["atom"]["confidence"]["score"], item["atom"]["entity_id"], item["metric"]["name"]))
    result = []
    for index, item in enumerate(ordered, start=1):
        atom, metric = item["atom"], item["metric"]
        issue_id = f"UI-{index:03d}"
        result.append({
            "issue_id": issue_id, "overlay_label": issue_id,
            "entity_id": atom["entity_id"], "role": entity_map[atom["entity_id"]]["role"],
            "bbox": atom["bbox"], "category": atom["category"], "metric_name": metric["name"],
            "raw_value": metric["raw"]["value"], "normalized_value": metric["normalized"]["value"],
            "thresholds": metric["thresholds"], "verdict": item["effective_verdict"],
            "exceedance_ratio": item["exceedance"], "confidence": atom["confidence"],
            "css_families": CSS_FAMILIES_BY_METRIC.get(metric["name"], CSS_FAMILIES[atom["category"]]), "artifact_paths": ["comparison.png"],
        })
    diagnostics.extend({
        "kind": "additional_actionable_issue", "severity": issue["verdict"],
        "issue": issue, "affects_atomic_verdict": False,
    } for issue in result[10:])
    return result[:10], diagnostics


def aggregate_verdict(
    execution_status: str,
    gates: list[dict[str, Any]],
    atoms: list[dict[str, Any]],
    hard_signals: list[dict[str, Any]],
    profile_payload: dict[str, Any],
) -> tuple[str, str]:
    effective = []
    for atom in atoms:
        verdict = atom.get("verdict", "not_evaluated")
        confidence = atom.get("confidence", {"score": 0, "level": "low"})
        if confidence["level"] == "low":
            verdict = "not_evaluated" if verdict == "pass" else "warn"
        if any(metric.get("status") == "not_evaluated" for metric in atom.get("metrics", [])) and verdict == "pass":
            verdict = "not_evaluated"
        effective.append((verdict, confidence["score"]))
    rules = sorted(profile_payload["atomic_acceptance"]["blocking_rules"], key=lambda rule: rule["priority"])
    for rule in rules:
        kind, params = rule["condition"]["kind"], rule["condition"]["params"]
        matched = False
        if kind == "execution_status_in":
            matched = execution_status in params["values"]
        elif kind == "any_gate_status_in":
            matched = any(gate["status"] in params["values"] for gate in gates)
        elif kind == "any_hard_signal":
            matched = any(signal.get("detected") and signal.get("raw_evidence_refs") and signal.get("confidence", {}).get("score", 0) >= params["min_confidence"] for signal in hard_signals)
        elif kind == "any_atom_verdict":
            matched = any(verdict in params["values"] and score >= params.get("min_confidence", 0) for verdict, score in effective)
        elif kind == "all_atom_verdict":
            matched = len(effective) >= params["min_atom_count"] and all(verdict == params["value"] for verdict, _ in effective)
        elif kind == "atom_count_equals":
            matched = len(effective) == params["value"]
        elif kind == "always":
            matched = True
        if matched:
            return rule["action"]["set_overall_verdict"], rule["id"]
    return "error", "missing_fallback_rule"


def build_failure_report(variant: str, gate: str, code: str, message: str, details: dict[str, Any]) -> dict[str, Any]:
    if variant not in {"blocked", "error"}:
        raise ValueError("failure_report_variant_invalid")
    return {
        "schema_version": "1.1", "report_variant": variant,
        "execution": {
            "status": variant, "mode": "atomic",
            "gates": [{"id": gate, "status": variant, "details": [code]}],
            "errors": [{"code": code, "gate": gate, "message": message, "details": details}],
        },
        "limitations": [], "extensions": {},
    }
