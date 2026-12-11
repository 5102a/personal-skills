#!/usr/bin/env python3
"""Optional metadata loader; invalid metadata never replaces pixel evidence."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any


ROOT_KEYS = {"schema_version", "sources", "extensions"}
SOURCE_KEYS = {
    "source_namespace", "side", "status", "errors", "renderer", "capture",
    "coordinate_system", "regions", "provenance", "source_confidence", "extensions",
}
RENDERER_KEYS = {"kind", "name", "version"}
CAPTURE_KEYS = {"viewport", "dpr", "fonts", "locale", "theme", "color_profile", "data_animation_state"}
PROVENANCE_KEYS = {"source_type", "source_uri", "captured_at", "tool"}
CONFIDENCE_KEYS = {"score", "level", "basis"}
ERROR_KEYS = {"code", "message", "field"}
REGION_KEYS = {"region_id", "stable_key", "source_id", "label", "bbox", "atoms", "source_confidence", "extensions"}
ATOM_KEYS = {"atom_id", "stable_key", "category", "style_hints", "observations", "source_confidence", "extensions"}
OBSERVATION_KEYS = {"observation_id", "source_namespace", "source_id", "stable_key", "side", "property", "value", "source_confidence", "observation_confidence", "mapping_confidence", "mapping", "conflict"}
VALUE_KEYS = {"type", "value", "unit"}
MAPPING_KEYS = {"identity_status", "identity_method", "target_atom_id", "value_comparability", "coordinate_transform_id"}
CONFLICT_KEYS = {"status", "with_observation_ids", "reason"}
TRANSFORM_KEYS = {"source_space_id", "source_unit", "target_space_id", "kind", "matrix_order", "matrix", "verification"}
VERIFICATION_KEYS = {"status", "method", "max_residual_image_px"}
CATEGORIES = {"geometry", "typography", "surface/background", "border/radius", "shadow/effect", "icon"}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _level(score: float) -> str:
    return "high" if score >= .8 else "medium" if score >= .5 else "low"


def _error(code: str, message: str, field: str) -> dict[str, str]:
    return {"code": code, "message": message, "field": field}


def _keys(value: Any, expected: set[str], field: str, errors: list[dict[str, str]]) -> bool:
    if not isinstance(value, dict):
        errors.append(_error("metadata_type_error", "expected object", field))
        return False
    missing, unknown = expected - set(value), set(value) - expected
    if missing:
        errors.append(_error("metadata_missing_fields", str(sorted(missing)), field))
    if unknown:
        errors.append(_error("metadata_unknown_fields", str(sorted(unknown)), field))
    return not missing and not unknown


def _validate_confidence(value: Any, field: str, errors: list[dict[str, str]], *, basis: bool = True) -> None:
    expected = CONFIDENCE_KEYS if basis else {"score", "level"}
    if not _keys(value, expected, field, errors):
        return
    score = value["score"]
    if not isinstance(score, (int, float)) or isinstance(score, bool) or not 0 <= score <= 1:
        errors.append(_error("metadata_confidence_invalid", "score must be in [0,1]", field + ".score"))
    elif value["level"] != _level(float(score)):
        errors.append(_error("metadata_confidence_level_mismatch", "level does not match score", field + ".level"))
    if basis and (not isinstance(value["basis"], list) or not all(isinstance(x, str) for x in value["basis"])):
        errors.append(_error("metadata_basis_invalid", "basis must be string array", field + ".basis"))


def _validate_bbox(value: Any, field: str, errors: list[dict[str, str]]) -> None:
    if not _keys(value, {"space_id", "x", "y", "width", "height"}, field, errors):
        return
    if not isinstance(value["space_id"], str):
        errors.append(_error("metadata_bbox_invalid", "space_id must be string", field))
    for key in ("x", "y", "width", "height"):
        if not isinstance(value[key], (int, float)) or isinstance(value[key], bool):
            errors.append(_error("metadata_bbox_invalid", f"{key} must be numeric", field))
    if isinstance(value.get("width"), (int, float)) and value["width"] <= 0:
        errors.append(_error("metadata_bbox_invalid", "width must be positive", field))
    if isinstance(value.get("height"), (int, float)) and value["height"] <= 0:
        errors.append(_error("metadata_bbox_invalid", "height must be positive", field))


def _validate_observation(value: Any, field: str, errors: list[dict[str, str]]) -> None:
    if not _keys(value, OBSERVATION_KEYS, field, errors):
        return
    for key in ("observation_id", "source_namespace", "stable_key", "property"):
        if not isinstance(value[key], str) or not value[key]:
            errors.append(_error("metadata_observation_invalid", f"{key} must be non-empty string", field + "." + key))
    if value["side"] not in {"reference", "actual"}:
        errors.append(_error("metadata_observation_invalid", "invalid side", field + ".side"))
    _validate_confidence(value["source_confidence"], field + ".source_confidence", errors, basis=False)
    _validate_confidence(value["observation_confidence"], field + ".observation_confidence", errors, basis=False)
    _validate_confidence(value["mapping_confidence"], field + ".mapping_confidence", errors, basis=False)
    if _keys(value["value"], VALUE_KEYS, field + ".value", errors):
        if not isinstance(value["value"]["type"], str) or value["value"]["unit"] is not None and not isinstance(value["value"]["unit"], str):
            errors.append(_error("metadata_value_invalid", "typed value/unit invalid", field + ".value"))
    if _keys(value["mapping"], MAPPING_KEYS, field + ".mapping", errors):
        mapping = value["mapping"]
        if mapping["identity_status"] not in {"mapped", "unmapped", "invalid"}:
            errors.append(_error("metadata_mapping_invalid", "invalid identity status", field + ".mapping.identity_status"))
        if mapping["value_comparability"] not in {"verified", "unverified", "incompatible"}:
            errors.append(_error("metadata_mapping_invalid", "invalid comparability", field + ".mapping.value_comparability"))
        if mapping["identity_status"] == "mapped" and not isinstance(mapping["target_atom_id"], str):
            errors.append(_error("metadata_mapping_invalid", "mapped observation requires target atom id", field + ".mapping.target_atom_id"))
    if _keys(value["conflict"], CONFLICT_KEYS, field + ".conflict", errors):
        conflict = value["conflict"]
        if conflict["status"] not in {"none", "conflict", "unverified"}:
            errors.append(_error("metadata_conflict_invalid", "invalid conflict status", field + ".conflict.status"))
        if not isinstance(conflict["with_observation_ids"], list) or not all(isinstance(item, str) for item in conflict["with_observation_ids"]):
            errors.append(_error("metadata_conflict_invalid", "observation ids must be string array", field + ".conflict.with_observation_ids"))


def _validate_transform(value: Any, side: str, field: str, errors: list[dict[str, str]]) -> None:
    if value is None:
        return
    if not _keys(value, TRANSFORM_KEYS, field, errors):
        return
    if value["kind"] != "affine_2d" or value["matrix_order"] != "row_major_2x3":
        errors.append(_error("metadata_transform_invalid", "only row-major affine_2d is supported", field))
    matrix = value["matrix"]
    if not isinstance(matrix, list) or len(matrix) != 6 or any(not isinstance(item, (int, float)) or isinstance(item, bool) for item in matrix):
        errors.append(_error("metadata_transform_invalid", "matrix must contain six numbers", field + ".matrix"))
    if value["target_space_id"] != f"{side}_image_px":
        errors.append(_error("metadata_transform_invalid", "target must be side image_px", field + ".target_space_id"))
    if _keys(value["verification"], VERIFICATION_KEYS, field + ".verification", errors):
        verification = value["verification"]
        if verification["status"] != "verified" or not isinstance(verification["method"], str):
            errors.append(_error("metadata_transform_unverified", "transform proof is not verified", field + ".verification"))
        residual = verification["max_residual_image_px"]
        if not isinstance(residual, (int, float)) or isinstance(residual, bool) or residual < 0:
            errors.append(_error("metadata_transform_invalid", "residual must be non-negative", field + ".verification.max_residual_image_px"))


def _validate_source(source: Any, index: int, expected_side: str | None, extent: tuple[int, int] | None) -> tuple[dict[str, Any] | None, list[dict[str, str]]]:
    errors: list[dict[str, str]] = []
    field = f"sources[{index}]"
    if not _keys(source, SOURCE_KEYS, field, errors):
        return source if isinstance(source, dict) else None, errors
    if not isinstance(source["source_namespace"], str) or ":" not in source["source_namespace"]:
        errors.append(_error("metadata_namespace_invalid", "namespace must be namespaced", field + ".source_namespace"))
    if source["side"] not in {"reference", "actual"}:
        errors.append(_error("metadata_side_invalid", "side must be reference or actual", field + ".side"))
    elif expected_side and source["side"] != expected_side:
        errors.append(_error("metadata_side_mismatch", f"expected {expected_side}", field + ".side"))
    if source["status"] not in {"valid", "partial", "invalid"}:
        errors.append(_error("metadata_status_invalid", "unknown source status", field + ".status"))
    if not isinstance(source["errors"], list):
        errors.append(_error("metadata_errors_invalid", "errors must be array", field + ".errors"))
    else:
        for error_index, item in enumerate(source["errors"]):
            _keys(item, ERROR_KEYS, f"{field}.errors[{error_index}]", errors)
        if source["status"] == "valid" and source["errors"]:
            errors.append(_error("metadata_status_errors_mismatch", "valid source must have empty errors", field + ".errors"))
        if source["status"] == "invalid" and not source["errors"]:
            errors.append(_error("metadata_status_errors_mismatch", "invalid source requires an error", field + ".errors"))
    if _keys(source["renderer"], RENDERER_KEYS, field + ".renderer", errors):
        if source["renderer"]["kind"] not in {"web", "figma", "unknown"}:
            errors.append(_error("metadata_renderer_invalid", "unknown renderer", field + ".renderer.kind"))
    if _keys(source["capture"], CAPTURE_KEYS, field + ".capture", errors):
        for key in ("fonts", "locale", "theme", "color_profile", "data_animation_state"):
            if source["capture"][key] not in {"known", "unknown", "not_applicable", "mismatch"}:
                errors.append(_error("metadata_capture_condition_invalid", "unknown capture condition", field + ".capture." + key))
        viewport, dpr = source["capture"]["viewport"], source["capture"]["dpr"]
        viewport_status = isinstance(viewport, str) and viewport in {"known", "unknown", "not_applicable", "mismatch"}
        if viewport is not None and not viewport_status and not (
            isinstance(viewport, dict) and set(viewport) == {"width", "height", "unit"}
            and all(isinstance(viewport[key], (int, float)) and not isinstance(viewport[key], bool) and viewport[key] > 0 for key in ("width", "height"))
            and viewport["unit"] in {"image_px", "css_px", "design_px"}
        ):
            errors.append(_error("metadata_viewport_invalid", "invalid viewport fact", field + ".capture.viewport"))
        dpr_status = isinstance(dpr, str) and dpr in {"known", "unknown", "not_applicable", "mismatch"}
        if dpr is not None and not dpr_status and not (
            isinstance(dpr, (int, float)) and not isinstance(dpr, bool) and dpr > 0
        ):
            errors.append(_error("metadata_dpr_invalid", "invalid dpr fact", field + ".capture.dpr"))
    _keys(source["provenance"], PROVENANCE_KEYS, field + ".provenance", errors)
    _validate_confidence(source["source_confidence"], field + ".source_confidence", errors)
    _validate_transform(source["coordinate_system"], source["side"], field + ".coordinate_system", errors)
    if not isinstance(source["regions"], list):
        errors.append(_error("metadata_regions_invalid", "regions must be array", field + ".regions"))
    else:
        seen: set[str] = set()
        for region_index, region in enumerate(source["regions"]):
            region_field = f"{field}.regions[{region_index}]"
            if not _keys(region, REGION_KEYS, region_field, errors):
                continue
            stable_key = region["stable_key"]
            if not isinstance(stable_key, str) or not stable_key or stable_key in seen:
                errors.append(_error("metadata_stable_key_invalid", "stable_key must be unique", region_field + ".stable_key"))
            seen.add(stable_key)
            _validate_bbox(region["bbox"], region_field + ".bbox", errors)
            if extent and region["bbox"].get("space_id") == f"{source['side']}_image_px":
                bbox = region["bbox"]
                if bbox["x"] < 0 or bbox["y"] < 0 or bbox["x"] + bbox["width"] > extent[0] or bbox["y"] + bbox["height"] > extent[1]:
                    errors.append(_error("metadata_bbox_out_of_bounds", "bbox exceeds screenshot extent", region_field + ".bbox"))
            _validate_confidence(region["source_confidence"], region_field + ".source_confidence", errors)
            if not isinstance(region["atoms"], list):
                errors.append(_error("metadata_atoms_invalid", "atoms must be array", region_field + ".atoms"))
                continue
            for atom_index, atom in enumerate(region["atoms"]):
                atom_field = f"{region_field}.atoms[{atom_index}]"
                if not _keys(atom, ATOM_KEYS, atom_field, errors):
                    continue
                if atom["category"] not in CATEGORIES:
                    errors.append(_error("metadata_category_invalid", "unknown category", atom_field + ".category"))
                _validate_confidence(atom["source_confidence"], atom_field + ".source_confidence", errors)
                if not isinstance(atom["observations"], list):
                    errors.append(_error("metadata_observations_invalid", "observations must be array", atom_field + ".observations"))
                else:
                    for observation_index, observation in enumerate(atom["observations"]):
                        _validate_observation(observation, f"{atom_field}.observations[{observation_index}]", errors)
    return source, errors


def _load_one(path: Path, expected_side: str, extent: tuple[int, int] | None) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    resolved = path.expanduser().resolve()
    try:
        payload = json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        return [{
            "source_namespace": f"invalid:{expected_side}", "side": expected_side,
            "path": str(resolved), "schema_version": "unknown", "sha256": _sha256(resolved) if resolved.is_file() else "",
            "status": "invalid", "errors": [_error("metadata_read_failed", str(error), "$")],
            "source_confidence": {"score": 0.0, "level": "low"},
        }], [], [], []
    root_errors: list[dict[str, str]] = []
    _keys(payload, ROOT_KEYS, "$", root_errors)
    if isinstance(payload, dict) and payload.get("schema_version") != "1.0":
        root_errors.append(_error("metadata_schema_unsupported", "schema_version must be 1.0", "schema_version"))
    sources = payload.get("sources", []) if isinstance(payload, dict) else []
    if not isinstance(sources, list):
        root_errors.append(_error("metadata_sources_invalid", "sources must be array", "sources"))
        sources = []
    summaries: list[dict[str, Any]] = []
    observations: list[dict[str, Any]] = []
    capture_facts: list[dict[str, Any]] = []
    proposals: list[dict[str, Any]] = []
    if root_errors and not sources:
        sources = [{"source_namespace": f"invalid:{expected_side}", "side": expected_side}]
    for index, source in enumerate(sources):
        source, errors = _validate_source(source, index, expected_side, extent)
        errors = root_errors + errors
        namespace = source.get("source_namespace", f"invalid:{expected_side}:{index}") if source else f"invalid:{expected_side}:{index}"
        confidence = source.get("source_confidence", {"score": 0.0, "level": "low"}) if source else {"score": 0.0, "level": "low"}
        declared_errors = source.get("errors", []) if source and isinstance(source.get("errors"), list) else []
        summary = {
            "source_namespace": namespace,
            "side": source.get("side", expected_side) if source else expected_side,
            "path": str(resolved),
            "schema_version": payload.get("schema_version", "unknown") if isinstance(payload, dict) else "unknown",
            "sha256": _sha256(resolved),
            "status": "invalid" if errors else source["status"],
            "errors": [*declared_errors, *errors],
            "source_confidence": {"score": confidence.get("score", 0.0), "level": confidence.get("level", "low")},
        }
        summaries.append(summary)
        if errors or not source or source["status"] != "valid":
            continue
        capture_facts.append({
            "source_namespace": namespace, "side": source["side"],
            "renderer": source["renderer"], "capture": source["capture"],
            "source_confidence": source["source_confidence"],
            "trust": "source_validated",
        })
        for region in source["regions"]:
            proposals.append({
                "source_namespace": namespace, "side": source["side"],
                "stable_key": region["stable_key"], "bbox": region["bbox"],
                "coordinate_system": source["coordinate_system"],
                "atoms": region["atoms"], "source_confidence": region["source_confidence"],
            })
            for atom in region["atoms"]:
                for observation in atom["observations"]:
                    if isinstance(observation, dict):
                        projected = dict(observation)
                        projected.setdefault("source_namespace", namespace)
                        projected.setdefault("side", source["side"])
                        projected["_proposal_region_key"] = region["stable_key"]
                        projected["_proposal_atom_key"] = atom["stable_key"]
                        observations.append(projected)
    return summaries, observations, capture_facts, proposals


def load_optional_metadata(figma_path: Path | None, dom_path: Path | None, *, reference_extent: tuple[int, int] | None = None, actual_extent: tuple[int, int] | None = None) -> dict[str, Any]:
    if figma_path is None and dom_path is None:
        return {"status": "not_provided", "sources": [], "observations": [], "conflicts": [], "capture_facts": [], "region_proposals": []}
    summaries: list[dict[str, Any]] = []
    observations: list[dict[str, Any]] = []
    capture_facts: list[dict[str, Any]] = []
    proposals: list[dict[str, Any]] = []
    for path, side, extent in ((figma_path, "reference", reference_extent), (dom_path, "actual", actual_extent)):
        if path is None:
            continue
        loaded, projected, facts, regions = _load_one(path, side, extent)
        summaries.extend(loaded)
        observations.extend(projected)
        capture_facts.extend(facts)
        proposals.extend(regions)
    statuses = {source["status"] for source in summaries}
    status = "invalid" if statuses == {"invalid"} else "partial" if "invalid" in statuses or "partial" in statuses else "valid"
    comparable_groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for observation in observations:
        mapping = observation.get("mapping", {})
        target = mapping.get("target_atom_id")
        if mapping.get("value_comparability") == "verified" and mapping.get("identity_status") == "mapped" and isinstance(target, str) and target:
            comparable_groups.setdefault((target, str(observation.get("stable_key")), str(observation.get("property"))), []).append(observation)
    for group in comparable_groups.values():
        values = {json.dumps(item.get("value"), sort_keys=True) for item in group}
        namespaces = {item.get("source_namespace") for item in group}
        if len(values) > 1 and len(namespaces) > 1:
            ids = [item.get("observation_id") for item in group]
            for item in group:
                item["conflict"] = {"status": "conflict", "with_observation_ids": [value for value in ids if value != item.get("observation_id")], "reason": "verified_comparable_values_differ"}
    conflicts = []
    for observation in observations:
        conflict = observation.get("conflict", {})
        mapping = observation.get("mapping", {})
        if conflict.get("status") == "conflict" and mapping.get("value_comparability") == "verified":
            conflicts.append({
                "status": "conflict", "target_atom_id": mapping.get("target_atom_id"),
                "stable_key": observation.get("stable_key"),
                "observation_ids": [observation.get("observation_id"), *conflict.get("with_observation_ids", [])],
            })
    return {"status": status, "sources": summaries, "observations": observations, "conflicts": conflicts, "capture_facts": capture_facts, "region_proposals": proposals}
